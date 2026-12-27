import asyncio
import ipaddress
import json
import socket
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from ..bridge.guards import (
    GUARD_NAMES, GUARDS, PRESETS, TOTAL, legacy_config, preset_config, validate_params,
)
from ..bridge.guards import BLOCK, GuardSet, Shared, decode_ctx
from ..bridge.history import outages
from ..bridge.rules import Decision
from ..bridge.secret import seal, unseal
from ..security import CurrentUser, audit, require_admin, require_operator, require_viewer, require_perm

router = APIRouter(prefix="/v1/bridges", tags=["bridges"])


class RuleIn(BaseModel):
    kind: str = Field(pattern=r"^(allow|deny)$")
    topic_pattern: str = Field(min_length=1, max_length=256)
    payload_type: str | None = None
    priority: int = 100
    reason: str | None = None


class BridgeIn(BaseModel):
    name: str = Field(min_length=2, max_length=64, pattern=r"^[a-zA-Z0-9_.-]+$")
    direction: str = Field(default="outbound", pattern=r"^(inbound|outbound|bidirectional)$")
    remote_host: str = Field(min_length=1, max_length=253)
    remote_username: str | None = Field(default=None, max_length=128)
    remote_password: str | None = Field(default=None, max_length=128)
    remote_port: int = Field(ge=1, le=65535, default=1883)
    tls_mode: str = Field(default="plain", pattern=r"^(plain|verify|insecure)$")
    owner: str | None = Field(default=None, pattern=r"^(mine|friend|unknown|public)$")   # „Чий е?“
    allow_internal: bool = False
    topic_map: list[dict] = Field(default_factory=list)
    rate_limit_per_min: int = Field(ge=1, le=100000, default=60)
    rules: list[RuleIn]
    # Ф2: роля, регионален филтър и пресет на защитите (без пресет = днешното
    # поведение: ехо/дубликати/лимит enforce, новите защити monitor)
    role: str | None = Field(default=None, pattern=r"^(public_feed|peer|downlink|lab)$")
    region_filter: str | None = Field(default=None, max_length=200)
    guards_preset: str | None = Field(default=None, pattern=r"^(public_feed_safe|peer|lab)$")


# Документационни диапазони (RFC 5737/3849) — недостижими по дизайн; позволяваме
# ги, за да могат тестовете да симулират недостиж external broker.
TEST_NETS = [
    ipaddress.ip_network("192.0.2.0/24"),
    ipaddress.ip_network("198.51.100.0/24"),
    ipaddress.ip_network("203.0.113.0/24"),
    ipaddress.ip_network("2001:db8::/32"),
]


def validate_remote_host(host: str, allow_internal: bool, resolver=socket.getaddrinfo) -> None:
    """SSRF защита: резолвваме и блокираме частни/loopback/link-local адреси,
    освен при изричен allow_internal (вътрешни тестови цели)."""
    if host.lower() in ("localhost", "localhost.localdomain") and not allow_internal:
        raise HTTPException(status_code=422, detail="ssrf_blocked: localhost")
    try:
        infos = resolver(host, None)
    except socket.gaierror:
        raise HTTPException(status_code=422, detail=f"ssrf_blocked: несъществуващ хост {host}")
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        # Python брои TEST-NET диапазоните за "private" — ние ги допускаме
        in_test_net = any(ip in net for net in TEST_NETS)
        blocked = not in_test_net and (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_unspecified
            or ip.is_reserved
        )
        if blocked and not allow_internal:
            raise HTTPException(
                status_code=422,
                detail=f"ssrf_blocked: {host} се резолвва до вътрешен адрес {ip}",
            )


async def _bridge_out(pool, bridge_id: str) -> dict:
    r = await pool.fetchrow("SELECT * FROM bridge_configs WHERE id = $1", bridge_id)
    if not r:
        raise HTTPException(status_code=404, detail="not_found")
    rules = await pool.fetch(
        "SELECT kind, topic_pattern, payload_type, priority, reason FROM bridge_rules"
        " WHERE bridge_id = $1 ORDER BY priority",
        bridge_id,
    )
    return {
        "id": str(r["id"]),
        "name": r["name"],
        "enabled": r["enabled"],
        "direction": r["direction"],
        "remote_host": r["remote_host"],
        "remote_port": r["remote_port"],
        "remote_username": r["remote_username"],
        "has_password": r["remote_password"] is not None,
        "allow_internal": r["allow_internal"],
        "owner": r["owner"],
        "tls_mode": r["tls_mode"],
        "topic_map": json.loads(r["topic_map"]),
        "rate_limit_per_min": r["rate_limit_per_min"],
        "health": r["health"],
        "last_error": r["last_error"],
        "role": r["role"],
        "region_filter": r["region_filter"],
        "rules": [
            {
                "kind": x["kind"],
                "topic_pattern": x["topic_pattern"],
                "payload_type": x["payload_type"],
                "priority": x["priority"],
                "reason": x["reason"],
            }
            for x in rules
        ],
    }


@router.get("/guard-presets")
async def guard_presets(user: CurrentUser = Depends(require_perm("bridges", "view"))):
    """Пресетите при създаване на мост (guards_preset) със съдържанието им."""
    out = [{"name": "default", "role": "public_feed",
            "description": "Днешното поведение: ехо, дубликати и лимитът на моста са enforce; "
                           "всички нови защити са monitor (само броят „щеше да спре“).",
            "guards": legacy_config()}]
    for name, p in PRESETS.items():
        out.append({"name": name, "role": p["role"], "description": p["description"],
                    "guards": preset_config(name)})
    return {"data": out}


@router.get("/compare")
async def compare_bridges(request: Request, a: str, b: str, hours: int = 24,
                          user: CurrentUser = Depends(require_perm("bridges", "view"))):
    """Сравнение на два моста (id, име или „direct“): Jaccard на множествата
    гейтове и пакети, само-A/само-B/и-двата, кой е по-бърз (p50 на first_ts)."""
    pool = request.app.state.pool
    keys = []
    for ref in (a, b):
        if ref == "direct":
            keys.append("direct")
            continue
        try:
            uuid.UUID(ref)
            row = await pool.fetchval("SELECT id::text FROM bridge_configs WHERE id = $1::uuid", ref)
        except ValueError:
            row = await pool.fetchval("SELECT id::text FROM bridge_configs WHERE name = $1", ref)
        if not row:
            raise HTTPException(404, f"непознат мост: {ref}")
        keys.append(row)
    if keys[0] == keys[1]:
        raise HTTPException(400, "a и b трябва да са различни")
    from .. import gw_analytics
    return {"data": await gw_analytics.compare(pool, keys[0], keys[1], hours)}


@router.get("")
async def list_bridges(request: Request, user: CurrentUser = Depends(require_perm("bridges", "view"))):
    pool = request.app.state.pool
    rows = await pool.fetch("SELECT id FROM bridge_configs ORDER BY created_at")
    engine_state = {b["id"]: b for b in request.app.state.bridge.summary()}
    out = []
    for r in rows:
        b = await _bridge_out(pool, str(r["id"]))
        b["counters"] = engine_state.get(b["id"], {}).get("counters")
        if b["id"] in engine_state:
            b["health"] = engine_state[b["id"]]["health"]
        out.append(b)
    return {"data": out}


class BridgeProbeIn(BaseModel):
    remote_host: str = Field(min_length=1, max_length=253)
    remote_port: int = Field(ge=1, le=65535, default=1883)
    remote_username: str | None = Field(default=None, max_length=128)
    remote_password: str | None = Field(default=None, max_length=128)
    tls_mode: str = Field(default="plain", pattern=r"^(plain|verify|insecure)$")
    bridge_id: str | None = None      # проба на записан мост без нова парола: взема се неговата
    allow_internal: bool = False
    topic: str | None = Field(default=None, max_length=256)      # какво ще слушаме; None = само връзката


@router.post("/probe")
async def probe_bridge(body: BridgeProbeIn, request: Request,
                       user: CurrentUser = Depends(require_perm("bridges", "configure"))):
    """Проба преди създаване: истинска връзка към външния брокер, истински абонамент и няколко секунди
    слушане. Нищо не се записва и нищо не влиза в Гейта."""
    from ..bridge.probe import probe
    await asyncio.to_thread(validate_remote_host, body.remote_host, body.allow_internal)
    password = body.remote_password
    if password is None and body.bridge_id:
        saved = await request.app.state.pool.fetchrow(
            "SELECT remote_host, remote_password FROM bridge_configs WHERE id::text = $1", body.bridge_id)
        # записаната парола отива само към записания адрес — иначе „проба“ към друг хост би я изнесла
        if saved and saved["remote_host"] == body.remote_host:
            password = unseal(saved["remote_password"])
    res = await probe(body.remote_host, body.remote_port, body.remote_username, password, body.topic,
                      tls_mode=body.tls_mode)
    await audit(request.app.state.pool, user, "bridge.probe", "bridge", f"{body.remote_host}:{body.remote_port}",
                {"ok": res["ok"], "stage": res["stage"]})
    return {"data": res}


def same_topics(topic_map: list[dict] | None) -> None:
    """Мостът пренася темата, каквато е: канал или корен не се сменят по пътя."""
    for m in topic_map or []:
        if (m.get("from_prefix") or "").strip("/") != (m.get("to_prefix") or "").strip("/"):
            raise HTTPException(422, "topic_map: мостът не сменя темата; двете теми трябва да са еднакви")


@router.post("", status_code=201)
async def create_bridge(body: BridgeIn, request: Request, user: CurrentUser = Depends(require_perm("bridges", "configure"))):
    same_topics(body.topic_map)
    # DNS резолвът е блокиращ — извън event loop-а (QA-B12)
    await asyncio.to_thread(validate_remote_host, body.remote_host, body.allow_internal)
    pool = request.app.state.pool
    exists = await pool.fetchval("SELECT 1 FROM bridge_configs WHERE name=$1", body.name)
    if exists:
        raise HTTPException(status_code=409, detail="conflict: име заето")
    async with pool.acquire() as conn:
        async with conn.transaction():
            bid = await conn.fetchval(
                "INSERT INTO bridge_configs (name, direction, remote_host, remote_port,"
                " remote_username, remote_password, allow_internal, topic_map, rate_limit_per_min,"
                " role, region_filter, tls_mode, owner)"
                " VALUES ($1,$2,$3,$4,$5,$6,$7,$8::jsonb,$9,$10,$11,$12,$13) RETURNING id",
                body.name,
                body.direction,
                body.remote_host,
                body.remote_port,
                body.remote_username,
                seal(body.remote_password),
                body.allow_internal,
                json.dumps(body.topic_map),
                body.rate_limit_per_min,
                body.role or (PRESETS[body.guards_preset]["role"] if body.guards_preset
                              else "public_feed"),
                body.region_filter or None,
                body.tls_mode,
                body.owner,
            )
            cfg = preset_config(body.guards_preset, body.rate_limit_per_min)
            await conn.executemany(
                "INSERT INTO bridge_guards (bridge_id, guard, enabled, mode, params)"
                " VALUES ($1,$2,$3,$4,$5::jsonb)",
                [(bid, g, c["enabled"], c["mode"], json.dumps(c["params"])) for g, c in cfg.items()],
            )
            for rule in body.rules:
                await conn.execute(
                    "INSERT INTO bridge_rules (bridge_id, kind, topic_pattern,"
                    " payload_type, priority, reason) VALUES ($1,$2,$3,$4,$5,$6)",
                    bid,
                    rule.kind,
                    rule.topic_pattern,
                    rule.payload_type,
                    rule.priority,
                    rule.reason,
                )
    await audit(
        pool,
        user,
        "bridge.create",
        "bridge",
        body.name,
        {"remote": f"{body.remote_host}:{body.remote_port}", "rules": len(body.rules),
         "guards_preset": body.guards_preset},
    )
    # изходящ мост при профил, който спира изходящите, стои „неизвестно“ — екранът го казва веднага
    return {"data": {**await _bridge_out(pool, str(bid)), "outbound_enabled": request.app.state.bridge.outbound_enabled}}


class BridgePatch(BaseModel):
    """Редакция на съществуващ мост. Липсващо поле не се пипа; празна парола я маха."""
    name: str | None = Field(default=None, min_length=2, max_length=64, pattern=r"^[a-zA-Z0-9_.-]+$")
    direction: str | None = Field(default=None, pattern=r"^(inbound|outbound|bidirectional)$")
    remote_host: str | None = Field(default=None, min_length=1, max_length=253)
    remote_port: int | None = Field(default=None, ge=1, le=65535)
    remote_username: str | None = Field(default=None, max_length=128)
    remote_password: str | None = Field(default=None, max_length=128)
    tls_mode: str | None = Field(default=None, pattern=r"^(plain|verify|insecure)$")
    owner: str | None = Field(default=None, pattern=r"^(mine|friend|unknown|public)$")
    allow_internal: bool | None = None
    topic_map: list[dict] | None = None
    rate_limit_per_min: int | None = Field(default=None, ge=1, le=100000)
    role: str | None = Field(default=None, pattern=r"^(public_feed|peer|downlink|lab)$")
    region_filter: str | None = Field(default=None, max_length=200)
    rules: list[RuleIn] | None = None
    confirm_risky: bool = False


@router.patch("/{bridge_id}")
async def patch_bridge(bridge_id: str, body: BridgePatch, request: Request,
                       user: CurrentUser = Depends(require_perm("bridges", "configure"))):
    pool = request.app.state.pool
    bridge_id = _uuid_or_404(bridge_id)
    old = await _bridge_out(pool, bridge_id)
    f = body.model_dump(exclude_unset=True, exclude={"rules", "confirm_risky"})
    for k in ("name", "direction", "remote_host", "remote_port", "tls_mode", "allow_internal", "rate_limit_per_min", "role", "topic_map"):
        if k in f and f[k] is None:
            f.pop(k)
    if not f and body.rules is None:
        raise HTTPException(422, "нищо за промяна")
    if f.get("direction") in ("inbound", "bidirectional") and old["direction"] == "outbound" and old["enabled"] and not body.confirm_risky:
        raise HTTPException(409, "confirm_required: мостът ще започне да внася чужди данни (confirm_risky=true)")
    host, internal = f.get("remote_host", old["remote_host"]), f.get("allow_internal", old["allow_internal"])
    if host != old["remote_host"] or internal != old["allow_internal"]:
        await asyncio.to_thread(validate_remote_host, host, internal)
        # друг адрес: старата парола не тръгва към него, освен ако не е въведена пак
        if host != old["remote_host"] and old["has_password"] and "remote_password" not in f:
            raise HTTPException(422, "password_again: адресът е друг — въведи паролата пак (или я остави празна)")
    if "name" in f and f["name"] != old["name"] and await pool.fetchval("SELECT 1 FROM bridge_configs WHERE name = $1", f["name"]):
        raise HTTPException(409, "conflict: име заето")
    if "remote_password" in f:
        f["remote_password"] = seal(f["remote_password"] or None)
    if "topic_map" in f:
        same_topics(f["topic_map"])
        f["topic_map"] = json.dumps(f["topic_map"])
    for k in ("remote_username", "region_filter"):
        if k in f:
            f[k] = (f[k] or "").strip() or None
    async with pool.acquire() as conn:
        async with conn.transaction():
            if f:
                cols = list(f)
                await conn.execute(
                    "UPDATE bridge_configs SET " + ", ".join(f"{c} = ${i + 2}" + ("::jsonb" if c == "topic_map" else "")
                                                               for i, c in enumerate(cols)) + " WHERE id = $1::uuid",
                    bridge_id, *[f[c] for c in cols])
            if body.rules is not None:
                await conn.execute("DELETE FROM bridge_rules WHERE bridge_id = $1::uuid", bridge_id)
                for r in body.rules:
                    await conn.execute(
                        "INSERT INTO bridge_rules (bridge_id, kind, topic_pattern, payload_type, priority, reason)"
                        " VALUES ($1::uuid,$2,$3,$4,$5,$6)", bridge_id, r.kind, r.topic_pattern, r.payload_type, r.priority, r.reason)
    await request.app.state.bridge.reload()
    new = await _bridge_out(pool, bridge_id)
    keys = [k for k in new if k not in ("health", "last_error", "id") and new[k] != old[k]]
    await audit(pool, user, "bridge.update", "bridge", new["name"],
                {"before": {k: old[k] for k in keys}, "after": {k: new[k] for k in keys},
                 "password_changed": "remote_password" in f})
    return {"data": new}


@router.get("/{bridge_id}/uptime")
async def bridge_uptime(bridge_id: str, request: Request, days: int = 7,
                        user: CurrentUser = Depends(require_perm("bridges", "view"))):
    """История на прекъсванията: от кога до кога е бил долу и защо."""
    pool = request.app.state.pool
    bridge_id = _uuid_or_404(bridge_id)
    days = min(max(days, 1), 30)
    rows = await pool.fetch(
        "SELECT ts, reason FROM bridge_events WHERE bridge_id = $1::uuid AND decision = 'state'"
        " AND ts > now() - make_interval(days => $2) ORDER BY ts LIMIT 2000", bridge_id, days)
    return {"data": {"days": days, "outages": outages([(r["ts"], r["reason"] or "") for r in rows])}}


@router.delete("/{bridge_id}")
async def delete_bridge(
    bridge_id: str, request: Request, user: CurrentUser = Depends(require_perm("bridges", "configure"))
):
    pool = request.app.state.pool
    name = await pool.fetchval(
        "DELETE FROM bridge_configs WHERE id=$1 RETURNING name", bridge_id
    )
    if not name:
        raise HTTPException(status_code=404, detail="not_found")
    await request.app.state.bridge.reload()
    await audit(pool, user, "bridge.delete", "bridge", name)
    return {"data": {"ok": True}}


@router.post("/{bridge_id}/enable")
async def enable_bridge(
    bridge_id: str,
    request: Request,
    body: dict | None = None,
    user: CurrentUser = Depends(require_perm("bridges", "configure")),
):
    pool = request.app.state.pool
    bridge = await _bridge_out(pool, bridge_id)
    if bridge["direction"] in ("bidirectional", "inbound") and not (body or {}).get("confirm_risky"):
        raise HTTPException(
            status_code=409,
            detail="confirm_required: този вид мост изисква confirm_risky=true "
            "(внася външни данни — оцени rates/дедупликация)",
        )
    await pool.execute("UPDATE bridge_configs SET enabled=true WHERE id=$1", bridge_id)
    await request.app.state.bridge.reload()
    await audit(pool, user, "bridge.enable", "bridge", bridge["name"])
    return {"data": await _bridge_out(pool, bridge_id)}


@router.post("/{bridge_id}/disable")
async def disable_bridge(
    bridge_id: str, request: Request, user: CurrentUser = Depends(require_perm("bridges", "configure"))
):
    pool = request.app.state.pool
    name = await pool.fetchval(
        "UPDATE bridge_configs SET enabled=false, health='unknown' WHERE id=$1 RETURNING name", bridge_id
    )
    if not name:
        raise HTTPException(status_code=404, detail="not_found")
    await request.app.state.bridge.reload()
    await audit(pool, user, "bridge.disable", "bridge", name)
    return {"data": {"ok": True}}


class BridgeTestIn(BaseModel):
    topic: str
    payload: str


@router.post("/{bridge_id}/test")
async def test_bridge(
    bridge_id: str, body: BridgeTestIn, request: Request, user: CurrentUser = Depends(require_perm("bridges", "configure"))
):
    """Dry-run: решението и причината, без реално препращане."""
    pool = request.app.state.pool
    info = await _bridge_out(pool, bridge_id)
    from ..bridge.rules import BridgePolicy, Rule

    policy = BridgePolicy(
        rules=[
            Rule(
                kind=r["kind"],
                topic_pattern=r["topic_pattern"],
                payload_type=r["payload_type"],
                priority=r["priority"],
                reason=r["reason"] or "",
            )
            for r in info["rules"]
        ],
        rate_limit_per_min=info["rate_limit_per_min"],
    )
    engine = request.app.state.bridge
    inbound = info["direction"] in ("inbound", "bidirectional")
    checks: list[dict] = []
    action, reason = "forward", ""
    if info["direction"] in ("outbound", "bidirectional"):
        d = policy.decide(body.topic, body.payload.encode(), "text", "local")
        action, reason = d.action, d.reason
        if not engine.outbound_enabled:
            checks.append({"guard": "outbound_off", "verdict": "block", "mode": "enforce", "reason": "изнасянето е изключено за всички мостове"})
            action, reason = "reject", "изнасянето е изключено за всички мостове"
    if inbound:
        # същите защити, с отделно състояние: пробата не брои и не пречи на истинския трафик
        cfgs = await _guard_rows(pool, bridge_id)
        for g in GUARD_NAMES:
            cfgs.setdefault(g, legacy_config()[g])
        gs = GuardSet(bridge_id, Shared(own_nodes=set(engine.shared.own_nodes)), cfgs)
        ctx = decode_ctx(body.topic, body.payload.encode(), bridge_id, None, None, engine.psk_map_fn(), info["region_filter"],
                         key_bag=engine.key_bag_fn())
        res = gs.evaluate(ctx, commit=False)
        for h in res.hits:
            checks.append({"guard": h.guard, "verdict": h.verdict,
                           "mode": "enforce" if h.verdict == BLOCK else "monitor", "reason": h.reason})
        if res.blocked:
            action, reason = "reject", res.reason
        elif info["direction"] == "inbound":
            action, reason = "forward", ""
    return {"data": {"action": action, "reason": reason, "checks": checks, "inbound": inbound}}


@router.get("/{bridge_id}/events")
async def bridge_events(
    bridge_id: str,
    request: Request,
    decision: str | None = None,
    limit: int = 50,
    user: CurrentUser = Depends(require_perm("bridges", "view")),
):
    limit = min(limit, 200)
    pool = request.app.state.pool
    if decision:
        rows = await pool.fetch(
            "SELECT ts, decision, topic, reason FROM bridge_events"
            " WHERE bridge_id=$1 AND decision=$2 ORDER BY ts DESC LIMIT $3",
            bridge_id,
            decision,
            limit,
        )
    else:
        rows = await pool.fetch(
            "SELECT ts, decision, topic, reason FROM bridge_events"
            " WHERE bridge_id=$1 ORDER BY ts DESC LIMIT $2",
            bridge_id,
            limit,
        )
    return {
        "data": [
            {
                "ts": r["ts"].isoformat(),
                "decision": r["decision"],
                "topic": r["topic"],
                "reason": r["reason"],
            }
            for r in rows
        ]
    }


# --- Ф2: защити на моста ----------------------------------------------------

WINDOWS = ("m1", "m15", "h24")


def _uuid_or_404(bridge_id: str) -> str:
    try:
        return str(uuid.UUID(bridge_id))
    except ValueError:
        raise HTTPException(status_code=404, detail="not_found")


async def _guard_rows(pool, bridge_id: str) -> dict[str, dict]:
    _uuid_or_404(bridge_id)
    if not await pool.fetchval("SELECT 1 FROM bridge_configs WHERE id=$1", bridge_id):
        raise HTTPException(status_code=404, detail="not_found")
    out = {}
    for r in await pool.fetch(
        "SELECT guard, enabled, mode, params FROM bridge_guards WHERE bridge_id=$1", bridge_id
    ):
        p = r["params"]
        out[r["guard"]] = {"enabled": r["enabled"], "mode": r["mode"],
                           "params": json.loads(p) if isinstance(p, str) else dict(p)}
    return out


def _guard_view(name: str, cfg: dict, snap: dict, stats) -> dict:
    return {
        "guard": name,
        "order": GUARD_NAMES.index(name),
        "enabled": cfg["enabled"],
        "mode": cfg["mode"],
        "params": cfg["params"],
        "defaults": GUARDS[name].defaults,
        "counters": snap["guards"][name],
        "last_hit_ts": stats.last_hit_iso(name),
        "samples": stats.sample_list(name),
    }


@router.get("/{bridge_id}/guards")
async def get_guards(
    bridge_id: str, request: Request, user: CurrentUser = Depends(require_perm("bridges", "view"))
):
    """Настройки на защитите + броячи m1/m15/h24 {pass,block,would_block},
    последно съвпадение, последни 5 примера и общо received/passed/blocked."""
    pool = request.app.state.pool
    engine = request.app.state.bridge
    cfgs = await _guard_rows(pool, bridge_id)
    for g in GUARD_NAMES:  # защити, които още нямат ред (нов мост без пресет)
        cfgs.setdefault(g, legacy_config()[g])
    stats = await engine.ensure_stats(bridge_id)
    import time as _t

    snap = stats.snapshot(GUARD_NAMES, _t.time())
    meta = await pool.fetchrow(
        "SELECT role, region_filter, enabled, direction FROM bridge_configs WHERE id=$1", bridge_id)
    return {"data": {
        "bridge_id": bridge_id,
        "role": meta["role"],
        "region_filter": meta["region_filter"],
        "active": bridge_id in engine.bridges,
        "direction": meta["direction"],
        "guards": [_guard_view(g, cfgs[g], snap, stats) for g in GUARD_NAMES],
        "totals": snap["totals"],
        "since_start": snap["since_start"],
    }}


class GuardPatch(BaseModel):
    enabled: bool | None = None
    mode: str | None = Field(default=None, pattern=r"^(enforce|monitor)$")
    params: dict | None = None


@router.patch("/{bridge_id}/guards/{guard}")
async def patch_guard(
    bridge_id: str,
    guard: str,
    body: GuardPatch,
    request: Request,
    user: CurrentUser = Depends(require_perm("bridges", "operate")),
):
    """Променя защита и я прилага веднага (в процеса, без рестарт)."""
    if guard not in GUARDS:
        raise HTTPException(status_code=404, detail="not_found: непозната защита")
    if body.enabled is None and body.mode is None and body.params is None:
        raise HTTPException(status_code=422, detail="нищо за промяна")
    pool = request.app.state.pool
    engine = request.app.state.bridge
    cfgs = await _guard_rows(pool, bridge_id)
    old = cfgs.get(guard) or legacy_config()[guard]
    new = {
        "enabled": old["enabled"] if body.enabled is None else body.enabled,
        "mode": old["mode"] if body.mode is None else body.mode,
        "params": {**old["params"], **(body.params or {})},
    }
    err = validate_params(guard, new["params"])
    if err:
        raise HTTPException(status_code=422, detail=err)
    await pool.execute(
        "INSERT INTO bridge_guards (bridge_id, guard, enabled, mode, params)"
        " VALUES ($1,$2,$3,$4,$5::jsonb) ON CONFLICT (bridge_id, guard)"
        " DO UPDATE SET enabled=EXCLUDED.enabled, mode=EXCLUDED.mode, params=EXCLUDED.params",
        bridge_id, guard, new["enabled"], new["mode"], json.dumps(new["params"]),
    )
    engine.apply_guard(bridge_id, guard, new)
    name = await pool.fetchval("SELECT name FROM bridge_configs WHERE id=$1", bridge_id)
    detail = {"guard": guard, "from": old, "to": new}
    await engine._record(
        bridge_id,
        Decision("guard_config", f"{guard}: {old['mode'] if old['enabled'] else 'off'} -> "
                                 f"{new['mode'] if new['enabled'] else 'off'}"),
        "", {"guard": guard, "by": user.username, "to": new},
    )
    await audit(pool, user, "bridge.guard.update", "bridge", name, detail)
    return {"data": {"guard": guard, **new}}


@router.get("/{bridge_id}/counters")
async def get_counters(
    bridge_id: str,
    request: Request,
    hours: int = 1,
    guard: str | None = None,
    user: CurrentUser = Depends(require_perm("bridges", "view")),
):
    """Минутни броячи от bridge_counters_1m (последните `hours` часа)."""
    if not 1 <= hours <= 24 * 30:
        raise HTTPException(status_code=422, detail="hours: 1..720")
    if guard and guard not in GUARDS and guard != TOTAL:
        raise HTTPException(status_code=422, detail="непозната защита")
    pool = request.app.state.pool
    _uuid_or_404(bridge_id)
    if not await pool.fetchval("SELECT 1 FROM bridge_configs WHERE id=$1", bridge_id):
        raise HTTPException(status_code=404, detail="not_found")
    await request.app.state.bridge.flush_counters()  # включи и последните секунди
    rows = await pool.fetch(
        "SELECT minute, guard, verdict, n FROM bridge_counters_1m WHERE bridge_id=$1"
        " AND minute > now() - make_interval(hours => $2)"
        " AND ($3::text IS NULL OR guard = $3) ORDER BY minute, guard",
        bridge_id, hours, guard,
    )
    series: dict[tuple, dict] = {}
    for r in rows:
        k = (r["minute"], r["guard"])
        e = series.setdefault(k, {"minute": r["minute"].isoformat(), "guard": r["guard"],
                                  "pass": 0, "block": 0, "would_block": 0})
        e[r["verdict"]] = int(r["n"])
    return {"data": {"hours": hours, "guard": guard, "series": list(series.values())}}
