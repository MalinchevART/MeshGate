"""Двигател за известия: мачване на теми → канали → изпращане + журнал."""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import smtplib
import time
from email.message import EmailMessage

import asyncpg
import httpx

from ..bridge.rules import mqtt_match  # същото MQTT съвпадане като навсякъде
from ..config import settings
from ..channels import adapters as _adapters
from ..channels.secrets import SecretError, merge_config
from ..security import raise_for_status_safe  # noqa: F401 (обратна съвместимост)
from ..testnet.catalog import is_test_name

log = logging.getLogger("meshgate.notify")

QUEUE_MAX = 500
SEND_TIMEOUT_S = 10.0
DEDUPE_TTL_S = 60.0

# нива на важност: съобщение под нивото на канала се пропуска
SEVERITY_RANK = {"info": 0, "important": 1, "critical": 2}

# Сутрешен бриф (docs/15 Вълна 1): веднъж на ден, в зададения час на канал
# с config.digest_hour — ЕДНО обобщено съобщение спрямо последните 24 ч.
DIGEST_TICK_S = 60.0
# трайно повреден канал не бива да трупа failed запис всеки минут до края
# на часа — след толкова неуспешни опита за деня спира до утре
MAX_DIGEST_TRIES = 3


def week_norm_note(yesterday_snr: float | None, weekday_norm: float | None) -> str | None:
    """Т29: „спрямо седмичната норма" — вчера срещу медианата на същия
    ден от седмицата (предходни ~4 седмици). Чиста функция; None навсякъде
    = няма данни (брифът мълчи вместо да измисля)."""
    if yesterday_snr is None or weekday_norm is None:
        return None
    diff = yesterday_snr - weekday_norm
    arrow = "над" if diff >= 0 else "под"
    return (f"ефирът вчера беше {diff:+.1f} dB {arrow} седмичната норма "
            f"({weekday_norm:+.1f} dB)")


async def build_digest(pool, names=None, period: str = "daily") -> str:
    """Съдържанието на брифа — от самите данни на платформата (посл. 24 ч):
    трафик, активни/нови възли, тихи фаворити, слаби батерии, мъртви букви,
    топ канали. Никакви прогнози — измерено. period="weekly" → прозорец 7 дни
    (седмичен бриф, Ф11/4); имената винаги през NameResolver."""
    hours = 168 if period == "weekly" else 24
    async def one(q: str, *a) -> object:
        return await pool.fetchval(q, *a)

    total = await one(
        "SELECT count(*) FROM packets WHERE ts > now() - interval '" + str(hours) + " hours'")
    mesh_nodes = await one(
        "SELECT count(DISTINCT lower(coalesce(from_node, (regexp_match(topic, '(![0-9a-fA-F]+)$'))[1])))"
        " FROM packets WHERE topic LIKE 'msh/%' AND ts > now() - interval '" + str(hours) + " hours'")
    new_nodes = await one(
        "SELECT count(*) FROM devices"
        " WHERE first_seen_at > now() - interval '" + str(hours) + " hours'"
        "   AND external_id LIKE '!%'")
    dead = await one(
        "SELECT count(*) FROM packets WHERE topic LIKE 'deadletter/%'"
        " AND ts > now() - interval '" + str(hours) + " hours'")
    sent_notifs = await one(
        "SELECT count(*) FROM notification_log WHERE status = 'sent'"
        " AND ts > now() - interval '" + str(hours) + " hours'")
    low_bat = await pool.fetch(
        "SELECT (e.payload->'decoded'->>'node') AS node,"
        " max((e.payload->'decoded'->>'battery')::numeric) AS bat,"
        " count(*) OVER() AS total"
        " FROM events e"
        " WHERE e.ts > now() - interval '" + str(hours) + " hours'"
        "   AND (e.payload->'decoded'->>'battery') ~ '^[0-9]+(\\.[0-9]+)?$'"
        " GROUP BY 1 HAVING max((e.payload->'decoded'->>'battery')::numeric) < 25"
        " ORDER BY 2 LIMIT 5")
    top_ch = await pool.fetch(
        "SELECT (regexp_match(topic, 'msh/[^/]+/2/(?:e|c|json)/([^/]+)/'))[1] AS ch,"
        " count(*) AS n FROM packets"
        " WHERE topic LIKE 'msh/%' AND ts > now() - interval '" + str(hours) + " hours'"
        "   AND regexp_match(topic, 'msh/[^/]+/2/(?:e|c|json)/([^/]+)/') IS NOT NULL"
        " GROUP BY 1 ORDER BY 2 DESC LIMIT 3")
    quiet = await pool.fetch(
        "SELECT external_id FROM devices"
        " WHERE external_id LIKE '!%'"
        "   AND last_seen_at < now() - interval '12 hours'"
        "   AND last_seen_at > now() - interval '48 hours'"
        " ORDER BY last_seen_at LIMIT 3")

    # Т29: ефирът вчера спрямо седмичната норма (медиани от events SNR)
    y_snr = await one(
        "SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY"
        " (payload->'decoded'->>'snr')::numeric)"
        " FROM events"
        " WHERE ts >= date_trunc('day', now()) - interval '" + str(hours) + " hours'"
        "   AND ts < date_trunc('day', now())"
        "   AND payload->'decoded'->>'snr' IS NOT NULL")
    w_norm = await one(
        "SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY"
        " (payload->'decoded'->>'snr')::numeric)"
        " FROM events"
        " WHERE ts >= date_trunc('day', now()) - interval '28 days'"
        "   AND ts < date_trunc('day', now()) - interval '" + str(hours) + " hours'"
        "   AND extract(isodow from ts) = extract(isodow from now())"
        "   AND payload->'decoded'->>'snr' IS NOT NULL")
    norm_line = week_norm_note(float(y_snr) if y_snr is not None else None,
                               float(w_norm) if w_norm is not None else None)

    async def nm(node) -> str:
        # истинско име вместо !id (NameResolver); без резолвер -> ID-то
        if names is None or not node:
            return str(node)
        try:
            i = await names.info(node)
        except Exception:
            return str(node)
        return i["title"] if i["title"] == i["id"] else f"{i['title']} ({i['id']})"

    import datetime as _dt
    span = "посл. 7 дни" if period == "weekly" else "посл. 24 ч"
    title = "седмичен бриф" if period == "weekly" else "бриф"
    lines = [f"☕ MeshGate {title} · {_dt.date.today():%d.%m.%Y} ({span})"]
    lines.append(f"пакети: {total or 0} · възли: {mesh_nodes or 0} активни,"
                 f" {new_nodes or 0} нови")
    if top_ch:
        lines.append("канали: " + ", ".join(
            f"{r['ch']} ({r['n']})" for r in top_ch if r['ch']))
    if quiet:
        lines.append("👀 тихи фаворити (активни вчера, мълчат >12 ч): "
                     + ", ".join([await nm(r["external_id"]) for r in quiet]))
    if low_bat:
        items = [f"{await nm(r['node'])} {float(r['bat']):.0f}%" for r in low_bat[:3]]
        total_low = int(low_bat[0]["total"]) if low_bat else 0
        if total_low > 3:
            items.append(f"+{total_low - 3} още")
        lines.append("🔋 слаби батерии: " + " ".join(items))
    if dead:
        lines.append(f"🚫 мъртви букви: {dead}"
                     " (търси „deadletter/“ в Packet Explorer)")
    if sent_notifs:
        lines.append(f"известия изпратени: {sent_notifs}")
    if norm_line and period != "weekly":
        lines.append(f"📡 {norm_line}")
    if not low_bat and not dead:
        lines.append("всичко е спокойно — нито слаби батерии, нито мъртви букви.")
    return "\n".join(lines)


def _parse_hhmm(s: str) -> tuple[int, int] | None:
    try:
        h, m = str(s).strip().split(":")
        hh, mm = int(h), int(m)
        if 0 <= hh < 24 and 0 <= mm < 60:
            return hh, mm
    except (ValueError, AttributeError):
        pass
    return None


def in_quiet_hours(cfg: dict, now=None) -> bool:
    """Тихи часове per канал: {"quiet_hours": {"start": "23:00", "end": "07:00"}}.
    Обхождат полунощ; при невалиден формат — не са активни (безчувствено)."""
    qh = (cfg or {}).get("quiet_hours") or {}
    start, end = _parse_hhmm(qh.get("start", "")), _parse_hhmm(qh.get("end", ""))
    if not start or not end:
        return False
    t = now or time.localtime()
    minutes = t.tm_hour * 60 + t.tm_min
    s, e = start[0] * 60 + start[1], end[0] * 60 + end[1]
    if s <= e:
        return s <= minutes < e
    return minutes >= s or minutes < e  # през полунощ


def render_message(topic: str, decoded: dict | None, origin: str,
                   template: str | None = None, names: dict | None = None) -> str:
    """Човешко съобщение от пакет: тема + най-смисленото от декодирания блок.

    Със собствен шаблон (per канал) се заместват {topic} {channel}
    {severity} {node} {name} {long_name} {short_name} {text} {battery} {snr} {rssi} {lat} {lng} {origin};
    неизвестните placeholders остават като текст, липсващите стойности
    са „—“.

    `names` (Ф0b) = резултатът на NameResolver.info за подателя:
    {name}/{long_name}/{short_name} дават истинските имена; без регистър
    {name} пада на ID-то, {long_name}/{short_name} на „—“."""
    d = decoded or {}
    nm = names or {}
    if template:
        vals = {
            "topic": topic,
            "channel": d.get("channel") or "—",
            "severity": d.get("severity") or "info",
            "node": d.get("node") or "—",
            "name": nm.get("title") or d.get("node") or "—",
            "long_name": nm.get("long_name") or "—",
            "short_name": nm.get("short_name") or "—",
            "text": d.get("text") or "—",
            "battery": (f"{round(d['battery'])}%"
                        if isinstance(d.get("battery"), (int, float)) else "—"),
            "snr": (f"{round(d['snr'], 1)} dB"
                    if isinstance(d.get("snr"), (int, float)) else "—"),
            "rssi": (str(d["rssi"])
                     if isinstance(d.get("rssi"), (int, float)) else "—"),
            "lat": (f"{d['lat']:.5f}" if isinstance(d.get("lat"), (int, float)) else "—"),
            "lng": (f"{d['lng']:.5f}" if isinstance(d.get("lng"), (int, float)) else "—"),
            "origin": origin,
        }
        out = str(template)
        for key, val in vals.items():
            out = out.replace("{" + key + "}", str(val))
        return out
    lines = [f"MeshGate · {topic}"]
    if d.get("text"):
        lines.append(str(d["text"]))
    parts = []
    if d.get("node"):
        who = nm.get("title")
        parts.append(f"възел {who} ({d['node']})" if who and who != d["node"]
                     else f"възел {d['node']}")
    if d.get("channel"):
        parts.append(f"канал {d['channel']}")
    if isinstance(d.get("battery"), (int, float)):
        parts.append(f"батерия {round(d['battery'])}%")
    if isinstance(d.get("lat"), (int, float)) and isinstance(d.get("lng"), (int, float)):
        parts.append(f"позиция {d['lat']}, {d['lng']}")
    if isinstance(d.get("snr"), (int, float)):
        parts.append(f"SNR {round(d['snr'], 1)}")
    if parts:
        lines.append(" · ".join(str(p) for p in parts))
    if origin.startswith("bridge:"):
        lines.append(f"via {origin}")
    return "\n".join(lines)


class NotificationEngine:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool
        self.channels: dict[str, dict] = {}
        self.muted: dict[str, float] = {}      # канал → epoch до когато мълчи (/mute в Telegram)
        self.names = None  # NameResolver (main.py) — имена в шаблоните и брифа
        self._queue: asyncio.Queue[tuple[str, dict | None, str, bool]] = asyncio.Queue(QUEUE_MAX)
        self._busy = False                     # работникът обработва съобщение в момента
        self._stop = asyncio.Event()
        self._worker: asyncio.Task | None = None
        # канал → последно изпращане (анти-спам) и дедуп ключове
        self._last_sent: dict[str, float] = {}
        self._seen: dict[str, float] = {}
        self._client = httpx.AsyncClient(timeout=SEND_TIMEOUT_S)
        # Ф11/6: parity_mode = "new" изключва старото изпращане по тема и стария
        # бриф — автоматизацията ги поема (зарежда се от AutomationService)
        self.legacy_enabled = True

    # --- жизнен цикъл -------------------------------------------------------

    async def load(self) -> None:
        rows = await self.pool.fetch(
            "SELECT id, name, kind, topic_pattern, config, secret_enc, template,"
            " severity, min_interval_s, enabled, muted_until"
            " FROM notification_channels WHERE enabled"
        )
        channels: dict[str, dict] = {}
        self.muted = {str(r["id"]): r["muted_until"].timestamp() for r in rows if r["muted_until"]}
        for r in rows:
            ch = dict(r)
            try:  # публичен config + дешифрирани тайни (Ф11/5)
                ch["config"] = merge_config(ch["kind"], ch["config"], ch.pop("secret_enc", None))
            except SecretError as exc:
                ch["config"] = {}
                ch["config_error"] = str(exc)
            channels[str(ch["id"])] = ch
        self.channels = channels
        self.has_test = any(is_test_name(c.get("name")) for c in channels.values())   # тестовата мрежа: има ли къде
        log.info("известия: заредени %d активни канала", len(self.channels))

    def start(self) -> None:
        self._worker = asyncio.create_task(self._run(), name="notify")
        self._digest_task = asyncio.create_task(self._digest_loop(), name="notify-digest")

    async def stop(self) -> None:
        self._stop.set()
        for t in (self._worker, getattr(self, "_digest_task", None)):
            if t:
                t.cancel()
                try:
                    await t
                except (asyncio.CancelledError, Exception):
                    pass
        await self._client.aclose()

    # --- сутрешен бриф (docs/15 Вълна 1) ------------------------------------

    async def _digest_tick(self, now) -> None:
        """Едно минутно измерване на бриф цикъла (тестируемо без event loop):
        за всеки канал с config.digest_hour == текущия час — ЕДНО съобщение
        на ден; рестартът е предпазен чрез журнала; боклучивият час на един
        канал не спира другите; денят се маркира САМО след успешен send;
        повреден канал има максимум MAX_DIGEST_TRIES опита за деня."""
        if not self.legacy_enabled:
            return
        last_sent_day = self._digest_sent
        tries = self._digest_tries
        today = time.strftime("%Y-%m-%d", now)
        due: list[dict] = []
        for ch in list(self.channels.values()):
            cid = str(ch["id"])
            if is_test_name(ch.get("name")):
                continue                                 # каналите на тестовата мрежа не получават бриф
            try:
                hour = int((ch.get("config") or {}).get("digest_hour"))
            except (TypeError, ValueError):
                continue  # боклучив config на ЕДИН канал не спира другите
            if not 0 <= hour <= 23 or hour != now.tm_hour:
                continue
            if last_sent_day.get(cid) == today:
                continue
            if tries.get(cid, (0, ""))[1] == today and tries[cid][0] >= MAX_DIGEST_TRIES:
                continue  # изчерпа опитите за днес — без spam
            # рестарт в час X не праща втори бриф: журналът е истина
            already = await self.pool.fetchval(
                "SELECT count(*) FROM notification_log"
                " WHERE channel_id=$1 AND topic='meshgate/digest'"
                "   AND status='sent' AND ts::date = current_date",
                ch["id"],
            )
            if already:
                last_sent_day[cid] = today
                continue
            due.append(ch)
        if not due:
            return
        text = await build_digest(self.pool, self.names)  # веднъж за всички канали
        for ch in due:
            cid = str(ch["id"])
            try:
                await self._send(ch, "meshgate/digest", text)
            except Exception as exc:
                reason = str(exc)[:300] or type(exc).__name__  # timeout-ите дават празен str
                n_today = (tries.get(cid, (0, today))[0] + 1
                           if tries.get(cid, (0, ""))[1] == today else 1)
                tries[cid] = (n_today, today)
                await self._log(ch, "meshgate/digest", text, "failed", reason)
                continue  # денят НЕ се маркира — следващият tick опитва
            last_sent_day[cid] = today
            await self._log(ch, "meshgate/digest", text, "sent", None)

    async def _digest_loop(self) -> None:
        self._digest_sent: dict[str, str] = getattr(self, "_digest_sent", {})
        self._digest_tries: dict[str, tuple[int, str]] = getattr(
            self, "_digest_tries", {})
        while not self._stop.is_set():
            try:
                await self._digest_tick(time.localtime())
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("известия: грешка в бриф цикъла")
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=DIGEST_TICK_S)
            except asyncio.TimeoutError:
                pass

    # --- входна точка (викана от ingest, неблокиращо) -----------------------

    def handle_local(self, topic: str, decoded: dict | None, origin: str, test: bool = False) -> None:
        """test=True: пакет от тестовата мрежа (msh/TEST/…) — стига само до каналите „TST-…“;
        живият (test=False) — само до останалите."""
        if not self.channels or not self.legacy_enabled:
            return
        if test and not getattr(self, "has_test", False):
            return                                   # няма канал „TST-…“ — тестовият пакет не заема място в опашката
        try:
            self._queue.put_nowait((topic, decoded, origin, test))
        except asyncio.QueueFull:
            log.warning("известия: опашката е пълна — съобщение за %r се пропуска", topic)

    async def _run(self) -> None:
        while not self._stop.is_set():
            try:
                topic, decoded, origin, test = await self._queue.get()
                self._busy = True
                try:
                    await self._dispatch(topic, decoded, origin, test)
                finally:
                    self._busy = False
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("известия: грешка в работника")

    def idle(self) -> bool:
        """Нищо не чака и нищо не се изпраща (тестовата мрежа чака това, преди да брои „0 пратени“)."""
        return self._queue.empty() and not self._busy

    # --- вътрешности ---------------------------------------------------------

    async def _dispatch(self, topic: str, decoded: dict | None, origin: str, test: bool = False) -> None:
        for ch in list(self.channels.values()):
            if is_test_name(ch.get("name")) != test:      # тестовата мрежа ↔ само каналите „TST-…“
                continue
            if not mqtt_match(ch["topic_pattern"], topic):
                continue
            nm = None
            if self.names is not None and isinstance((decoded or {}).get("node"), str):
                try:
                    nm = await self.names.info(decoded["node"])
                except Exception:
                    log.exception("известия: NameResolver пропадна (не спира известието)")
            if str(ch["id"]) not in self.channels:
                continue                     # изтрит/изключен, докато предишният канал или името се е чакало
            message = render_message(topic, decoded, origin, ch.get("template"), nm)
            # ниво на важност: съобщението носи severity (от decoded payload —
            # правилата могат да го сложат с transform set_fields); каналът
            # има праг. Под прага → пропуск; в тихите часове → само critical.
            d = decoded or {}
            sev = str(d.get("severity") or "info")
            if SEVERITY_RANK.get(sev, 0) < SEVERITY_RANK.get(ch.get("severity") or "info", 0):
                await self._log(ch, topic, message, "skipped",
                                f"под нивото на канала ({sev} < {ch.get('severity')})")
                continue
            if sev != "critical" and self.is_muted(ch):
                await self._log(ch, topic, message, "skipped", "заглушен (/mute)")
                continue
            if sev != "critical" and in_quiet_hours(ch["config"] or {}):
                await self._log(ch, topic, message, "skipped", "тихи часове")
                continue
            key = f"{ch['id']}|{topic}|{message}"
            now = time.monotonic()
            self._evict(now)
            if self._seen.get(key, 0) > now:
                await self._log(ch, topic, message, "skipped", "дубликат в рамките на минута")
                continue
            last = self._last_sent.get(ch["id"], 0)
            if now - last < ch["min_interval_s"]:
                await self._log(ch, topic, message, "skipped",
                                f"анти-спам: мин. интервал {ch['min_interval_s']}s")
                continue
            self._seen[key] = now + DEDUPE_TTL_S
            self._last_sent[ch["id"]] = now
            t0 = time.monotonic()
            why = f"тема {topic}"
            try:
                await self._send(ch, topic, message)
                await self._log(ch, topic, message, "sent", None, latency_ms=int((time.monotonic() - t0) * 1000),
                                event_ref=topic, reason=why)
            except Exception as exc:  # провален канал не спира останалите
                # неуспешното не е „пратено“: ключът за дубликати не бива да заглушава повторния опит
                # (анти-спамът по min_interval_s остава — каналът не се бомбардира)
                self._seen.pop(key, None)
                reason = str(exc)[:300] or type(exc).__name__  # timeout-ите дават празен str
                await self._log(ch, topic, message, "failed", reason,
                                latency_ms=int((time.monotonic() - t0) * 1000), event_ref=topic, reason=why)

    def _evict(self, now: float) -> None:
        if len(self._seen) < 4096:
            return
        for k in [k for k, exp in self._seen.items() if exp <= now]:
            del self._seen[k]

    async def _send(self, ch: dict, topic: str, message: str) -> None:
        if ch.get("config_error"):
            raise ValueError(ch["config_error"])
        await _adapters.deliver(
            self._client, ch["kind"], ch["config"] or {},
            _adapters.Outgoing(message=message, topic=topic,
                               severity=str(ch.get("severity") or "info")))

    async def _log(self, ch: dict, topic: str, message: str, status: str,
                   error: str | None, source: str = "legacy", rule_id=None, *,
                   latency_ms: int | None = None, event_ref: str | None = None,
                   reason: str | None = None) -> None:
        from .center import recipient_of
        try:
            # каналът може да е изтрит, докато съобщението е чакало — тогава журналът му вече го няма (CASCADE)
            await self.pool.execute(
                "INSERT INTO notification_log (channel_id, topic, message, status, error,"
                " source, rule_id, recipient, latency_ms, event_ref, reason)"
                " SELECT c.id, $2::text, $3::text, $4::text, $5::text, $6::text,"
                " (SELECT r.id FROM automation_rules r WHERE r.id = $7::uuid FOR KEY SHARE),"
                " $8::text, $9::int, $10::text, $11::text"
                " FROM notification_channels c WHERE c.id = $1::uuid FOR KEY SHARE OF c",
                ch["id"], topic, message[:2000], status, error, source, rule_id,
                recipient_of(ch.get("kind"), ch.get("config") or {}), latency_ms,
                (event_ref or None) and event_ref[:200], (reason or None) and reason[:200],
            )
            # канал: последен успех / последна грешка (за таблото „Известия“)
            if status == "sent":
                await self.pool.execute(
                    "UPDATE notification_channels SET last_ok_at=now(), last_ok_ms=$2,"
                    " last_error=NULL, last_error_at=NULL WHERE id=$1", ch["id"], latency_ms)
            elif status == "failed":
                await self.pool.execute(
                    "UPDATE notification_channels SET last_error=$2, last_error_at=now() WHERE id=$1",
                    ch["id"], (error or "")[:300])
        except Exception:
            log.exception("известия: не се записа в журнала")

    def is_muted(self, ch: dict) -> bool:
        return self.muted.get(str(ch["id"]), 0) > time.time()

    async def send_test(self, ch: dict) -> None:
        """Бутон „Тест“ в UI — директно изпращане без мачване/лимити."""
        await self._send(ch, "meshgate/test", "Тестово известие от MeshGate ✓")

    def counters(self) -> dict:
        return {
            "channels": len(self.channels),
            "queued": self._queue.qsize(),
        }


def fingerprint(topic: str, message: str) -> str:
    return hashlib.sha256(f"{topic}|{message}".encode()).hexdigest()[:16]


def config_public(cfg: dict) -> dict:
    """Конфиг за API отговори — скрива тайните (bot_token/apikey)."""
    from ..channels.secrets import SECRET_FIELDS
    out = dict(cfg or {})
    for fields in SECRET_FIELDS.values():
        for f in fields:
            if out.get(f):
                out[f] = "***"
    return out


def config_valid(kind: str, cfg: dict) -> tuple[bool, str]:
    """Валидацията живее в самостоятелния модул `channels/` (един източник на истина)."""
    from ..channels.registry import validate_config
    return validate_config(kind, cfg)
