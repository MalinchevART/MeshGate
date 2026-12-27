"""№32 Telegram: входящ канал с роли. Всеки telegram канал с inbound_enabled се
чете с getUpdates (long poll). Чатът трябва да е в `telegram_chats` (или да е
собственият chat_id на канала → viewer); роля = какво може всеки в този чат.

Команди: /help /gw /bridge (viewer) · /ack [ключ] /mute 1h /unmute (operator).
Бутони под критично известие: „Потвърди“ (ack) и „Тишина 1 ч“ — callback_query."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from datetime import datetime, timedelta, timezone

import httpx

from .channels.secrets import SecretError, merge_config
from .security import CurrentUser, audit

log = logging.getLogger("meshgate.tgbot")

ROLE_ORDER = {"viewer": 0, "operator": 1, "admin": 2}
COMMAND_ROLE = {"help": "viewer", "start": "viewer", "gw": "viewer", "bridge": "viewer",
                "ack": "operator", "mute": "operator", "unmute": "operator"}
POLL_S = 20


def parse_duration(s: str | None, default_h: float = 1.0) -> float | None:
    """„30m“, „1h“, „2ч“, „90“ (минути) → часове; None при глупост."""
    if not s:
        return default_h
    m = re.fullmatch(r"(\d+(?:[.,]\d+)?)\s*([mMhHчЧмМdD]?)", s.strip())
    if not m:
        return None
    n = float(m.group(1).replace(",", "."))
    u = m.group(2).lower()
    h = n / 60 if u in ("m", "м", "") else n * 24 if u == "d" else n
    return h if 0 < h <= 24 * 7 else None


def parse_command(text: str) -> tuple[str, str] | None:
    """„/mute@MeshGateBot 1h“ → ("mute", "1h")."""
    t = (text or "").strip()
    if not t.startswith("/"):
        return None
    head, _, rest = t[1:].partition(" ")
    return head.split("@", 1)[0].lower(), rest.strip()


def allowed(role: str, command: str) -> bool:
    need = COMMAND_ROLE.get(command)
    return need is not None and ROLE_ORDER.get(role, -1) >= ROLE_ORDER[need]


def _ago(ts) -> str:
    if ts is None:
        return "никога"
    s = max(0, int((datetime.now(timezone.utc) - ts).total_seconds()))
    return f"{s} с" if s < 90 else f"{s // 60} мин" if s < 5400 else f"{s // 3600} ч"


class TelegramInbound:
    def __init__(self, app) -> None:
        self.app = app
        self._tasks: dict[str, asyncio.Task] = {}
        self._stop = asyncio.Event()
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(POLL_S + 15, connect=10))
        self.stats = {"updates": 0, "commands": 0, "denied": 0, "errors": 0}

    # ---------------------------------------------------------------- жизнен цикъл

    async def run(self) -> None:
        pool = self.app.state.pool
        while not self._stop.is_set():
            try:
                rows = await pool.fetch(
                    "SELECT id FROM notification_channels WHERE kind='telegram' AND enabled AND inbound_enabled")
                want = {str(r["id"]) for r in rows}
                for cid in list(self._tasks):
                    if cid not in want or self._tasks[cid].done():
                        self._tasks.pop(cid).cancel()
                for cid in want - set(self._tasks):
                    self._tasks[cid] = asyncio.create_task(self._poll(cid), name=f"tg-{cid[:8]}")
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("tgbot: reconcile")
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=10)
            except asyncio.TimeoutError:
                pass

    async def stop(self) -> None:
        self._stop.set()
        for t in self._tasks.values():
            t.cancel()
        await self._client.aclose()

    async def _channel(self, cid: str) -> dict | None:
        row = await self.app.state.pool.fetchrow(
            "SELECT id, name, kind, config, secret_enc, enabled, inbound_enabled FROM notification_channels"
            " WHERE id=$1::uuid", cid)
        if row is None or not row["enabled"] or not row["inbound_enabled"]:
            return None
        ch = dict(row)
        try:
            ch["config"] = merge_config("telegram", ch["config"], ch.pop("secret_enc", None))
        except SecretError:
            return None
        return ch

    async def _poll(self, cid: str) -> None:
        pool = self.app.state.pool
        backoff = 2.0
        while True:
            try:
                ch = await self._channel(cid)
                if ch is None:
                    return
                cfg = ch["config"]
                base = str(cfg.get("api_base") or "https://api.telegram.org").rstrip("/")
                off = await pool.fetchval("SELECT next_offset FROM telegram_offsets WHERE channel_id=$1::uuid", cid) or 0
                r = await self._client.post(f"{base}/bot{cfg.get('bot_token')}/getUpdates",
                                            json={"offset": off, "timeout": POLL_S, "allowed_updates": ["message", "callback_query"]})
                r.raise_for_status()
                updates = (r.json() or {}).get("result") or []
                for u in updates:
                    # мястото се помни ПРЕДИ изпълнението: рестарт по средата не праща същата команда втори път
                    off = max(off, int(u["update_id"]) + 1)
                    await pool.execute(
                        "INSERT INTO telegram_offsets (channel_id, next_offset)"      # изтрит канал → нищо
                        " SELECT c.id, $2::bigint FROM notification_channels c WHERE c.id = $1::uuid FOR KEY SHARE"
                        " ON CONFLICT (channel_id) DO UPDATE SET next_offset=$2", cid, off)
                    await self.handle_update(ch, u)
                backoff = 2.0
                if not updates:
                    await asyncio.sleep(0.2)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.stats["errors"] += 1
                log.warning("tgbot: %s: %s", cid[:8], str(exc)[:160] or type(exc).__name__)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 60)

    # ---------------------------------------------------------------- роли

    async def role_of(self, ch: dict, chat_id: str) -> tuple[str | None, str]:
        row = await self.app.state.pool.fetchrow(
            "SELECT role, label FROM telegram_chats WHERE channel_id=$1 AND chat_id=$2", ch["id"], chat_id)
        if row:
            return row["role"], row["label"] or chat_id
        if str((ch["config"] or {}).get("chat_id") or "") == chat_id:
            return "viewer", "собствен чат на канала"
        return None, chat_id

    # ---------------------------------------------------------------- обработка

    async def handle_update(self, ch: dict, u: dict) -> None:
        self.stats["updates"] += 1
        if "callback_query" in u:
            cq = u["callback_query"]
            chat_id = str(((cq.get("message") or {}).get("chat") or {}).get("id") or "")
            role, label = await self.role_of(ch, chat_id)
            who = (cq.get("from") or {}).get("username") or (cq.get("from") or {}).get("first_name") or ""
            reply = await self.on_button(ch, role, f"{label}/{who}", str(cq.get("data") or ""))
            await self._api(ch, "answerCallbackQuery", {"callback_query_id": cq.get("id"), "text": reply[:190]})
            return
        msg = u.get("message") or {}
        text = msg.get("text") or ""
        cmd = parse_command(text)
        if cmd is None:
            return
        chat_id = str((msg.get("chat") or {}).get("id") or "")
        role, label = await self.role_of(ch, chat_id)
        who = (msg.get("from") or {}).get("username") or (msg.get("from") or {}).get("first_name") or ""
        reply = await self.execute(ch, role, f"{label}/{who}", cmd[0], cmd[1])
        await self._api(ch, "sendMessage", {"chat_id": chat_id, "text": reply[:4096]})

    async def _api(self, ch: dict, method: str, body: dict) -> None:
        cfg = ch["config"]
        base = str(cfg.get("api_base") or "https://api.telegram.org").rstrip("/")
        try:
            r = await self._client.post(f"{base}/bot{cfg.get('bot_token')}/{method}", json=body)
            r.raise_for_status()
        except Exception as exc:
            log.warning("tgbot: %s: %s", method, str(exc)[:120])

    def _actor(self, role: str, label: str) -> CurrentUser:
        return CurrentUser(id=None, username=f"telegram:{label}"[:60], role=role, role_id=role)

    async def execute(self, ch: dict, role: str | None, label: str, command: str, arg: str) -> str:
        """Чиста команда → текст на отговора (тествана и на живо)."""
        if role is None:
            self.stats["denied"] += 1
            return "⛔ Този чат няма роля в MeshGate. Администратор го добавя от Известия → Telegram → „Кой чат какво може“."
        if command not in COMMAND_ROLE:
            return "Непозната команда. /help показва какво може този чат."
        if not allowed(role, command):
            self.stats["denied"] += 1
            return f"⛔ Ролята „{role}“ не може /{command} (нужно: {COMMAND_ROLE[command]})."
        self.stats["commands"] += 1
        pool = self.app.state.pool
        actor = self._actor(role, label)
        try:
            if command in ("help", "start"):
                cmds = [c for c in COMMAND_ROLE if allowed(role, c) and c != "start"]
                return ("MeshGate — роля: " + role + "\nКоманди: " + " ".join("/" + c for c in cmds)
                        + "\n/ack [ключ] · /mute 1h")
            if command == "gw":
                rows = await pool.fetch(
                    "SELECT g.gateway_id, g.last_heard, s.score FROM gateways g"
                    " LEFT JOIN gw_scores s ON s.subject_type='gateway' AND s.subject=g.gateway_id"
                    " ORDER BY g.last_heard DESC LIMIT 12")
                if not rows:
                    return "Още няма гейтове."
                names = getattr(self.app.state, "names", None)
                out = []
                for r in rows:
                    nm = r["gateway_id"]
                    try:
                        info = await names.info(nm) if names is not None else None
                        nm = (info or {}).get("title") or nm
                    except Exception:
                        pass
                    out.append(f"{'🟢' if (datetime.now(timezone.utc) - r['last_heard']).total_seconds() < 900 else '🔴'} "
                               f"{nm} · чут преди {_ago(r['last_heard'])}" + (f" · оценка {r['score']}" if r["score"] is not None else ""))
                return "Гейтове:\n" + "\n".join(out)
            if command == "bridge":
                rows = await pool.fetch("SELECT name, enabled, health, last_error FROM bridge_configs ORDER BY created_at LIMIT 15")
                if not rows:
                    return "Няма мостове."
                return "Мостове:\n" + "\n".join(
                    f"{'🟢' if r['enabled'] and r['health'] in ('ok', 'healthy', 'connected') else '⚪' if not r['enabled'] else '🔴'} "
                    f"{r['name']} · {'изключен' if not r['enabled'] else r['health']}"
                    + (f" · {str(r['last_error'])[:60]}" if r["last_error"] and r["enabled"] else "") for r in rows)
            if command == "ack":
                key = arg or await pool.fetchval(
                    "SELECT event_key FROM critical_events WHERE status='open' ORDER BY last_seen_at DESC LIMIT 1")
                if not key:
                    return "Няма отворено критично събитие."
                n = await pool.execute(
                    "UPDATE critical_events SET status='acked', acked_by=$2, acked_at=now(), silenced_until=NULL,"
                    " updated_at=now() WHERE event_key=$1 AND status IN ('open','silenced')", key, actor.username)
                if n == "UPDATE 0":
                    return f"Няма такова отворено събитие: {key}"
                await audit(pool, actor, "critical.ack", "critical_event", key, {"via": "telegram"})
                return f"✅ Потвърдено: {key} (от {label})"
            if command == "mute":
                h = parse_duration(arg)
                if h is None:
                    return "Употреба: /mute 30m | 1h | 2h (до 7 дни). Критичното минава и при заглушаване."
                until = datetime.now(timezone.utc) + timedelta(hours=h)
                await pool.execute("UPDATE notification_channels SET muted_until=$2 WHERE id=$1", ch["id"], until)
                self.app.state.notify.muted[str(ch["id"])] = until.timestamp()
                await audit(pool, actor, "notify.mute", "channel", str(ch["id"]), {"hours": h, "via": "telegram"})
                return f"🔕 Каналът „{ch['name']}“ мълчи {h:g} ч (критичното минава)."
            if command == "unmute":
                await pool.execute("UPDATE notification_channels SET muted_until=NULL WHERE id=$1", ch["id"])
                self.app.state.notify.muted.pop(str(ch["id"]), None)
                return "🔔 Заглушаването е махнато."
        except Exception as exc:
            log.exception("tgbot: команда /%s", command)
            return f"⚠ Командата се провали: {str(exc)[:120]}"
        return "?"

    async def on_button(self, ch: dict, role: str | None, label: str, data: str) -> str:
        kind, _, rest = data.partition(":")
        if kind == "ack":
            return (await self.execute(ch, role, label, "ack", rest))[:190]
        if kind == "mute":
            if role is None or not allowed(role, "ack"):
                return "⛔ Нямаш право."
            key, _, hrs = rest.rpartition(":")
            pool = self.app.state.pool
            until = datetime.now(timezone.utc) + timedelta(hours=float(hrs or 1))
            n = await pool.execute(
                "UPDATE critical_events SET status='silenced', silenced_until=$2, acked_by=$3, acked_at=now(),"
                " updated_at=now() WHERE event_key=$1 AND status IN ('open','silenced','acked')",
                key, until, self._actor(role, label).username)
            return "🔕 Заглушено за " + (hrs or "1") + " ч" if n != "UPDATE 0" else "Няма такова събитие."
        return "?"
