"""Канали за известия (Фаза 5) → регистър на каналите (Ф11/A5).

Един набор обработчици, два префикса: `/v1/channels` (новото име) и
`/v1/notifications` (псевдоним за обратна съвместимост). Тайните се пазят
криптирани (secret_enc) и НИКОГА не се връщат от API (маска `***` + списък
`secrets_set`)."""
import asyncio
import json
import time
import uuid

from ..testnet.catalog import is_test_id, reserved_name_problem
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from ..channels import adapters
from ..channels.catalog import describe, example_config
from ..channels.registry import capabilities, url_hosts, validate_config
from ..channels.secrets import MASK, SecretError, encrypt, mask_config, merge_config, split_config
from ..notify import center
from ..security import CurrentUser, audit, require_admin, require_viewer

KIND_RE = r"^(" + "|".join(adapters.KINDS) + r")$"


class ChannelIn(BaseModel):
    name: str = Field(min_length=2, max_length=64, pattern=r"^[a-zA-Z0-9_.-]+$")
    kind: str = Field(pattern=KIND_RE)
    topic_pattern: str = Field(min_length=1, max_length=256)
    config: dict = Field(default_factory=dict)
    # собствен формат на съобщението: {topic} {channel} {severity} {node}
    # {text} {battery} {snr} {rssi} {lat} {lng} {origin}; NULL → стандартният
    template: str | None = Field(default=None, max_length=500)
    # праг на важност: съобщения под нивото се пропускат (severity в payload)
    severity: str = Field(default="info", pattern=r"^(info|important|critical)$")
    min_interval_s: int = Field(ge=0, le=86400, default=30)
    enabled: bool = True
    # SSRF защита като при мостовете: вътрешни (loopback) цели се допускат
    # само изрично — за тестове и вътрешни интеграции
    allow_internal: bool = False
    inbound_enabled: bool = False


def _validate_urls(kind: str, cfg: dict, allow_internal: bool) -> None:
    from .bridges import validate_remote_host

    hosts = url_hosts(kind, cfg)
    for h in hosts:
        if not h:
            raise HTTPException(status_code=422, detail="url без хост")
        validate_remote_host(h, allow_internal)


class ChatRole(BaseModel):
    chat_id: str = Field(min_length=1, max_length=40, pattern=r"^-?\d+$")
    role: str = Field(default="viewer", pattern=r"^(viewer|operator|admin)$")
    label: str = Field(default="", max_length=60)


class ChatsIn(BaseModel):
    inbound_enabled: bool = True
    chats: list[ChatRole] = Field(default_factory=list, max_length=20)


class SimpleIn(BaseModel):
    enabled: bool = False
    channel_ids: list[str] = Field(default_factory=list, max_length=8)
    quiet_start: str | None = Field(default=None, max_length=5)
    quiet_end: str | None = Field(default=None, max_length=5)
    device_ids: list[str] = Field(default_factory=list, max_length=300)     # празно = всички


def _plain_list(v) -> list:
    try:
        x = json.loads(v) if isinstance(v, str) else v
        return list(x or [])
    except Exception:
        return []


async def apply_simple(app, key: str, enabled: bool, ids: list[str], qs: str | None, qe: str | None,
                       devices: list[str] | None = None) -> None:
    """Записва превключвателя и пресъздава правилото на автоматизацията (origin='simple')."""
    from ..automation.model import RuleDefinition
    pool = app.state.pool
    rule = center.build_rule(key, ids, qs, qe, devices)
    rid = None
    if ids:
        defn = RuleDefinition.model_validate({**rule, "enabled": enabled})
        t = json.dumps(defn.trigger.model_dump(), ensure_ascii=False)
        c = json.dumps([x.model_dump() for x in defn.conditions], ensure_ascii=False)
        a = json.dumps([x.model_dump() for x in defn.actions], ensure_ascii=False)
        lim = json.dumps(defn.limits.model_dump())
        rid = await pool.fetchval(
            "INSERT INTO automation_rules (name, description, enabled, origin, trigger, conditions, actions,"
            " limits, created_by) VALUES ($1,$2,$3,'simple',$4::jsonb,$5::jsonb,$6::jsonb,$7::jsonb,'simple')"
            " ON CONFLICT (name) DO UPDATE SET enabled=$3, trigger=$4::jsonb, conditions=$5::jsonb,"
            " actions=$6::jsonb, limits=$7::jsonb, updated_at=now() RETURNING id",
            rule["name"], rule["description"], enabled, t, c, a, lim)
    else:
        await pool.execute("UPDATE automation_rules SET enabled=false, updated_at=now() WHERE name=$1 AND origin='simple'",
                           rule["name"])
        rid = await pool.fetchval("SELECT id FROM automation_rules WHERE name=$1 AND origin='simple'", rule["name"])
    await pool.execute(
        "INSERT INTO simple_alerts (key, enabled, channel_ids, quiet_start, quiet_end, rule_id, device_ids)"
        " VALUES ($1,$2,$3::jsonb,$4,$5,$6,$7::jsonb) ON CONFLICT (key) DO UPDATE SET enabled=$2, channel_ids=$3::jsonb,"
        " quiet_start=$4, quiet_end=$5, rule_id=$6, device_ids=$7::jsonb, updated_at=now()",
        key, bool(enabled and ids), json.dumps(ids), qs, qe, rid, json.dumps(devices or []))
    auto = getattr(app.state, "automation", None)
    if auto is not None:
        auto.states.pop(str(rid), None)
        await auto.reload()


async def prune_simple(app, channel_id: str) -> None:
    """Канал е изтрит → маха се от превключвателите (празен списък ги изключва)."""
    pool = app.state.pool
    for r in await pool.fetch("SELECT * FROM simple_alerts"):
        ids = _plain_list(r["channel_ids"])
        if channel_id in ids:
            ids = [i for i in ids if i != channel_id]
            await apply_simple(app, r["key"], bool(r["enabled"]) and bool(ids), ids, r["quiet_start"], r["quiet_end"],
                               _plain_list(r["device_ids"]))


def _row(r) -> dict:
    kind = r["kind"]
    cfg, secrets_set = mask_config(kind, r["config"], r["secret_enc"])
    return {
        "id": str(r["id"]),
        "name": r["name"],
        "kind": kind,
        "topic_pattern": r["topic_pattern"],
        "config": cfg,
        "secrets_set": secrets_set,
        "capabilities": (json.loads(r["capabilities"]) if isinstance(r["capabilities"], str)
                         else r["capabilities"]) or capabilities(kind),
        "inbound_enabled": r["inbound_enabled"],
        "template": r["template"],
        "severity": r["severity"],
        "min_interval_s": r["min_interval_s"],
        "enabled": r["enabled"],
        "created_at": r["created_at"].isoformat(),
        "recipient": center.recipient_of(kind, _plain(r["config"])),
        "last_ok_at": _iso(r.get("last_ok_at")), "last_ok_ms": r.get("last_ok_ms"),
        "last_error": r.get("last_error"), "last_error_at": _iso(r.get("last_error_at")),
        "last_test_at": _iso(r.get("last_test_at")), "last_test_ok": r.get("last_test_ok"),
    }


def _iso(v):
    return v.isoformat() if v is not None else None


def _plain(c) -> dict:
    try:
        return json.loads(c) if isinstance(c, str) else dict(c or {})
    except Exception:
        return {}


def _full(row) -> dict:
    """Ред → dict с ПЪЛЕН config (тайните слети) за изпращане."""
    ch = dict(row)
    try:
        ch["config"] = merge_config(ch["kind"], ch["config"], ch.get("secret_enc"))
    except SecretError as exc:
        ch["config"] = {}
        ch["config_error"] = str(exc)
    return ch


async def _after_change(request: Request) -> None:
    await request.app.state.notify.load()
    auto = getattr(request.app.state, "automation", None)
    if auto is not None:
        await auto.sync_parity()


def make_router(prefix: str, tag: str) -> APIRouter:
    router = APIRouter(prefix=prefix, tags=[tag])

    @router.get("/kinds")
    async def kinds(user: CurrentUser = Depends(require_viewer)):
        return {"data": [{**describe(k), "capabilities": capabilities(k), "example": example_config(k)}
                         for k in adapters.KINDS]}

    @router.get("")
    async def list_channels(request: Request, user: CurrentUser = Depends(require_viewer)):
        rows = await request.app.state.pool.fetch(
            "SELECT * FROM notification_channels ORDER BY created_at"
        )
        return {"data": [_row(r) for r in rows]}

    @router.post("", status_code=201)
    async def create_channel(body: ChannelIn, request: Request,
                             user: CurrentUser = Depends(require_admin)):
        bad_name = reserved_name_problem(body.name, user.username)
        if bad_name:
            raise HTTPException(status_code=422, detail=bad_name)
        ok, why = validate_config(body.kind, body.config)
        if not ok:
            raise HTTPException(status_code=422, detail=why)
        await asyncio.to_thread(_validate_urls, body.kind, body.config, body.allow_internal)
        pool = request.app.state.pool
        pub, sec = split_config(body.kind, body.config)
        try:
            r = await pool.fetchrow(
                "INSERT INTO notification_channels (name, kind, topic_pattern, config,"
                " secret_enc, capabilities, inbound_enabled, template, severity,"
                " min_interval_s, enabled)"
                " VALUES ($1,$2,$3,$4::jsonb,$5,$6::jsonb,$7,$8,$9,$10,$11)"
                " RETURNING *",
                body.name, body.kind, body.topic_pattern, json.dumps(pub), encrypt(sec),
                json.dumps(capabilities(body.kind)), body.inbound_enabled, body.template,
                body.severity, body.min_interval_s, body.enabled,
            )
        except Exception:
            raise HTTPException(status_code=409, detail="канал с такова име вече съществува")
        await _after_change(request)
        await audit(pool, user, "notify.channel.create",
                    f"{body.kind} {body.name} → {body.topic_pattern}")
        return {"data": _row(r)}

    @router.put("/{channel_id}")
    async def update_channel(channel_id: str, body: ChannelIn, request: Request,
                             user: CurrentUser = Depends(require_admin)):
        """Обновяване; тайна със стойност `***` (или липсваща) се запазва."""
        bad_name = reserved_name_problem(body.name, user.username)
        if bad_name:
            raise HTTPException(status_code=422, detail=bad_name)
        pool = request.app.state.pool
        old = await pool.fetchrow(
            "SELECT * FROM notification_channels WHERE id = $1::uuid", channel_id)
        if old is None:
            raise HTTPException(status_code=404, detail="няма такъв канал")
        if old["kind"] != body.kind:
            raise HTTPException(status_code=422, detail="видът на канала не се сменя — създай нов")
        try:
            kept = merge_config(old["kind"], old["config"], old["secret_enc"])
        except SecretError:
            kept = json.loads(old["config"]) if isinstance(old["config"], str) else dict(old["config"])
        full = {**kept, **{k: v for k, v in body.config.items() if v not in (MASK, None)}}
        for k in list(full):  # изрично изчистване: "" изтрива полето
            if body.config.get(k) == "":
                full.pop(k)
        ok, why = validate_config(body.kind, full)
        if not ok:
            raise HTTPException(status_code=422, detail=why)
        await asyncio.to_thread(_validate_urls, body.kind, full, body.allow_internal)
        pub, sec = split_config(body.kind, full)
        try:
            r = await pool.fetchrow(
                "UPDATE notification_channels SET name=$2, topic_pattern=$3, config=$4::jsonb,"
                " secret_enc=$5, inbound_enabled=$6, template=$7, severity=$8,"
                " min_interval_s=$9, enabled=$10 WHERE id=$1::uuid RETURNING *",
                channel_id, body.name, body.topic_pattern, json.dumps(pub), encrypt(sec),
                body.inbound_enabled, body.template, body.severity, body.min_interval_s,
                body.enabled)
        except Exception:
            raise HTTPException(status_code=409, detail="канал с такова име вече съществува")
        await _after_change(request)
        await audit(pool, user, "notify.channel.update", f"{body.kind} {body.name}")
        return {"data": _row(r)}

    @router.delete("/{channel_id}")
    async def delete_channel(channel_id: str, request: Request,
                             user: CurrentUser = Depends(require_admin)):
        pool = request.app.state.pool
        n = await pool.execute(
            "DELETE FROM notification_channels WHERE id = $1::uuid", channel_id
        )
        if n == "DELETE 0":
            raise HTTPException(status_code=404, detail="няма такъв канал")
        await _after_change(request)
        await prune_simple(request.app, channel_id)
        await audit(pool, user, "notify.channel.delete", channel_id)
        return {"data": {"deleted": channel_id}}

    @router.post("/{channel_id}/enable")
    async def enable_channel(channel_id: str, request: Request,
                             user: CurrentUser = Depends(require_admin)):
        await request.app.state.pool.execute(
            "UPDATE notification_channels SET enabled = true WHERE id = $1::uuid", channel_id
        )
        await _after_change(request)
        return {"data": {"enabled": channel_id}}

    @router.post("/{channel_id}/disable")
    async def disable_channel(channel_id: str, request: Request,
                              user: CurrentUser = Depends(require_admin)):
        await request.app.state.pool.execute(
            "UPDATE notification_channels SET enabled = false WHERE id = $1::uuid", channel_id
        )
        await _after_change(request)
        return {"data": {"disabled": channel_id}}

    @router.post("/{channel_id}/test")
    async def test_channel(channel_id: str, request: Request,
                           user: CurrentUser = Depends(require_admin)):
        """„Проба“: истинско съобщение до получателя; резултатът (успех/ms или
        човешка грешка) се връща веднага и се записва в журнала и в канала."""
        notify = request.app.state.notify
        pool = request.app.state.pool
        row = await pool.fetchrow("SELECT * FROM notification_channels WHERE id = $1::uuid", channel_id)
        if row is None:
            raise HTTPException(status_code=404, detail="няма такъв канал")
        ch = _full(row)
        text = f"Тестово известие от MeshGate ✓ ({time.strftime('%H:%M:%S')})"
        t0 = time.monotonic()
        try:
            await asyncio.wait_for(notify._send(ch, "meshgate/test", text), timeout=20)
        except Exception as exc:
            ms = int((time.monotonic() - t0) * 1000)
            raw = str(exc)[:300] or type(exc).__name__
            await notify._log(ch, "meshgate/test", text, "failed", raw, latency_ms=ms,
                              event_ref="проба", reason="ръчна проба")
            await pool.execute("UPDATE notification_channels SET last_test_at=now(), last_test_ok=false"
                               " WHERE id=$1::uuid", channel_id)
            raise HTTPException(status_code=502, detail=center.humanize_error(raw))
        ms = int((time.monotonic() - t0) * 1000)
        await notify._log(ch, "meshgate/test", text, "sent", None, latency_ms=ms,
                          event_ref="проба", reason="ръчна проба")
        await pool.execute("UPDATE notification_channels SET last_test_at=now(), last_test_ok=true"
                           " WHERE id=$1::uuid", channel_id)
        return {"data": {"sent": True, "ms": ms, "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                         "recipient": center.recipient_of(ch["kind"], ch.get("config") or {}),
                         "message": text}}

    @router.get("/digest")
    async def digest_preview(request: Request, period: str = "daily",
                             user: CurrentUser = Depends(require_viewer)):
        """Преглед на брифа (дневен/седмичен) — какво би отишло в канала."""
        from ..notify.engine import build_digest

        if period not in ("daily", "weekly"):
            raise HTTPException(status_code=422, detail="period: daily|weekly")
        return {"data": {"text": await build_digest(
            request.app.state.pool, getattr(request.app.state, "names", None), period)}}

    @router.get("/weekly-report")
    async def weekly_report(request: Request, format: str = "json",
                            user: CurrentUser = Depends(require_viewer)):
        """Преглед на седмичния отчет (№33): format=json|html|text."""
        from fastapi.responses import HTMLResponse, PlainTextResponse
        from ..notify import report
        d = await report.collect(request.app.state.pool, getattr(request.app.state, "names", None))
        if format == "html":
            return HTMLResponse(report.render_html(d))
        if format == "text":
            return PlainTextResponse(report.render_text(d))
        return {"data": {**d, "text": report.render_text(d)}}

    @router.get("/log")
    async def notification_log(request: Request, limit: int = 50, offset: int = 0,
                               channel: str | None = None, status: str | None = None,
                               source: str | None = None,
                               user: CurrentUser = Depends(require_viewer)):
        """Журнал на доставките; филтри: канал (име), резултат (sent|failed|skipped), източник."""
        limit = min(max(limit, 1), 500)
        offset = max(offset, 0)
        if status not in (None, "", "sent", "failed", "skipped"):
            raise HTTPException(status_code=422, detail="status: sent|failed|skipped")
        rows = await request.app.state.pool.fetch(
            "SELECT l.id, l.topic, l.message, l.status, l.error, l.ts, l.source, l.recipient, l.latency_ms,"
            " l.event_ref, l.reason, c.name AS channel, c.kind AS kind, r.name AS rule"
            " FROM notification_log l LEFT JOIN notification_channels c ON c.id = l.channel_id"
            " LEFT JOIN automation_rules r ON r.id = l.rule_id"
            " WHERE ($2::text IS NULL OR c.name = $2) AND ($3::text IS NULL OR l.status = $3)"
            " AND ($4::text IS NULL OR l.source = $4)"
            " ORDER BY l.id DESC LIMIT $1 OFFSET $5",
            limit, channel or None, status or None, source or None, offset,
        )
        return {
            "data": [
                {
                    "id": r["id"], "channel": r["channel"], "kind": r["kind"], "topic": r["topic"],
                    "message": r["message"], "status": r["status"], "source": r["source"],
                    "error": r["error"], "ts": r["ts"].isoformat(), "recipient": r["recipient"],
                    "latency_ms": r["latency_ms"], "event_ref": r["event_ref"], "reason": r["reason"],
                    "rule": r["rule"],
                    "error_human": center.humanize_error(r["error"]) if r["status"] == "failed" else None,
                }
                for r in rows
            ]
        }

    @router.get("/health")
    async def notify_health(request: Request, user: CurrentUser = Depends(require_viewer)):
        """Състояние на системата за известия: изпратени/провалени за 24 ч, канали без проверка, двигатели."""
        return {"data": await center.health(request.app.state.pool,
                                            getattr(request.app.state, "automation", None),
                                            request.app.state.notify)}

    # ---------------------------------------------------------- Telegram: кой чат какво може (№32)

    @router.get("/{channel_id}/chats")
    async def chats_get(channel_id: str, request: Request, user: CurrentUser = Depends(require_admin)):
        pool = request.app.state.pool
        ch = await pool.fetchrow("SELECT kind, inbound_enabled, muted_until FROM notification_channels"
                                 " WHERE id=$1::uuid", channel_id)
        if ch is None or ch["kind"] != "telegram":
            raise HTTPException(status_code=404, detail="няма такъв Telegram канал")
        rows = await pool.fetch("SELECT chat_id, role, label FROM telegram_chats WHERE channel_id=$1::uuid ORDER BY id",
                                channel_id)
        return {"data": {"inbound_enabled": ch["inbound_enabled"], "muted_until": _iso(ch["muted_until"]),
                         "chats": [dict(r) for r in rows],
                         "commands": "/help /gw /bridge (viewer) · /ack /mute /unmute /send (operator)"}}

    @router.put("/{channel_id}/chats")
    async def chats_put(channel_id: str, body: ChatsIn, request: Request,
                        user: CurrentUser = Depends(require_admin)):
        pool = request.app.state.pool
        ch = await pool.fetchrow("SELECT kind FROM notification_channels WHERE id=$1::uuid", channel_id)
        if ch is None or ch["kind"] != "telegram":
            raise HTTPException(status_code=404, detail="няма такъв Telegram канал")
        async with pool.acquire() as c, c.transaction():
            await c.execute("DELETE FROM telegram_chats WHERE channel_id=$1::uuid", channel_id)
            for x in body.chats:
                await c.execute("INSERT INTO telegram_chats (channel_id, chat_id, role, label)"
                                " VALUES ($1::uuid,$2,$3,$4) ON CONFLICT DO NOTHING",
                                channel_id, x.chat_id.strip(), x.role, x.label.strip())
            await c.execute("UPDATE notification_channels SET inbound_enabled=$2 WHERE id=$1::uuid",
                            channel_id, body.inbound_enabled)
        await audit(pool, user, "notify.telegram.chats", channel_id,
                    details={"chats": [(x.chat_id, x.role) for x in body.chats], "inbound": body.inbound_enabled})
        return await chats_get(channel_id, request, user)

    # ---------------------------------------------------------- „Кажи ми, когато…“

    @router.get("/devices")
    async def alert_devices(request: Request, user: CurrentUser = Depends(require_viewer)):
        """Устройствата, за които може да се иска известие: моите гейтове, после обществените; мостовете."""
        pool = request.app.state.pool
        gws = await pool.fetch(
            "SELECT g.gateway_id AS id, COALESCE(r.long_name, r.short_name) AS name, g.trust = 'trusted' AS mine FROM gateways g"
            " LEFT JOIN node_registry r ON r.node_id = lower(g.gateway_id) WHERE g.last_heard > now() - interval '30 days'"
            " ORDER BY (g.trust = 'trusted') DESC, g.last_heard DESC LIMIT 300")
        brs = await pool.fetch("SELECT id::text AS id, name FROM bridge_configs ORDER BY name")
        return {"data": {"gateway": [{"id": g["id"], "name": g["name"] or g["id"], "mine": bool(g["mine"])} for g in gws if g["id"].startswith("!") and not is_test_id(g["id"])],
                         "bridge": [{"id": b["id"], "name": b["name"], "mine": True} for b in brs]}}

    @router.get("/simple")
    async def simple_list(request: Request, user: CurrentUser = Depends(require_viewer)):
        pool = request.app.state.pool
        st = {r["key"]: r for r in await pool.fetch("SELECT * FROM simple_alerts")}
        agg = {str(r["rule_id"]): r for r in await pool.fetch(
            "SELECT rule_id, count(*) FILTER (WHERE status='sent') AS sent,"
            " count(*) FILTER (WHERE status='failed') AS failed, max(ts) AS last"
            " FROM notification_log WHERE source='simple' AND ts > now() - interval '24 hours'"
            " AND rule_id IS NOT NULL GROUP BY rule_id")}
        out = []
        for key, a in center.SIMPLE_ALERTS.items():
            r = st.get(key)
            ag = agg.get(str(r["rule_id"])) if r and r["rule_id"] else None
            chans = _plain_list(r["channel_ids"]) if r else []
            out.append({"key": key, "title": a["title"], "hint": a["hint"], "severity": a["severity"],
                        "trigger": a["trigger"]["kind"],
                        "device_kind": center.DEVICE_KIND.get(key), "device_ids": _plain_list(r["device_ids"]) if r else [],
                        "enabled": bool(r and r["enabled"]), "channel_ids": chans,
                        "quiet_start": r["quiet_start"] if r else None, "quiet_end": r["quiet_end"] if r else None,
                        "sent_24h": int(ag["sent"]) if ag else 0, "failed_24h": int(ag["failed"]) if ag else 0,
                        "last_at": _iso(ag["last"]) if ag else None})
        return {"data": out}

    @router.put("/simple/{key}")
    async def simple_put(key: str, body: SimpleIn, request: Request,
                         user: CurrentUser = Depends(require_admin)):
        if key not in center.SIMPLE_ALERTS:
            raise HTTPException(status_code=404, detail="няма такова известие")
        if not (center.valid_hhmm(body.quiet_start) and center.valid_hhmm(body.quiet_end)):
            raise HTTPException(status_code=422, detail="тихите часове са във вид ЧЧ:ММ")
        if bool(body.quiet_start) != bool(body.quiet_end):
            raise HTTPException(status_code=422, detail="тихите часове искат и начало, и край")
        pool = request.app.state.pool
        ids = list(dict.fromkeys(body.channel_ids))
        if ids:
            try:
                have = {str(r["id"]) for r in await pool.fetch(
                    "SELECT id FROM notification_channels WHERE id = ANY($1::uuid[])", ids)}
            except Exception:
                raise HTTPException(status_code=422, detail="невалиден канал")
            if set(ids) - have:
                raise HTTPException(status_code=422, detail="някой от каналите не съществува")
        if body.enabled and not ids:
            raise HTTPException(status_code=422, detail="избери поне един канал, за да включиш известието")
        await apply_simple(request.app, key, body.enabled, ids, body.quiet_start or None, body.quiet_end or None,
                           list(dict.fromkeys(d[:80] for d in body.device_ids)) if key in center.DEVICE_KIND else [])
        await audit(pool, user, "notify.simple", f"{key} {'вкл' if body.enabled else 'изкл'} {len(ids)} канала")
        return await simple_list(request, user)

    @router.post("/simple/{key}/simulate")
    async def simple_simulate(key: str, request: Request,
                              user: CurrentUser = Depends(require_admin)):
        """„Пробвай“: пуска изкуствено събитие САМО през това правило — известието тръгва истински."""
        from ..automation.events import AutoEvent
        if key not in center.SIMPLE_ALERTS:
            raise HTTPException(status_code=404, detail="няма такова известие")
        pool = request.app.state.pool
        r = await pool.fetchrow("SELECT s.enabled, s.rule_id, s.device_ids FROM simple_alerts s WHERE key=$1", key)
        if not r or not r["enabled"] or r["rule_id"] is None:
            raise HTTPException(status_code=409, detail="първо включи известието и избери канал")
        auto = request.app.state.automation
        a = center.SIMPLE_ALERTS[key]
        auto.bus.publish(AutoEvent(a["trigger"]["kind"], time.time(), None, center.synthetic_event_vars(key, _plain_list(r["device_ids"])),
                                   source="simulate", target_rule=str(r["rule_id"])))
        return {"data": {"queued": True, "note": "изкуствено събитие е пуснато; резултатът ще се види в журнала до секунди"}}

    return router


router = make_router("/v1/notifications", "notifications")
channels_router = make_router("/v1/channels", "channels")
