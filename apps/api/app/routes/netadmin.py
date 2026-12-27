"""„Мрежа и трафик“: акаунтите на едно място („Чий е?“), точките наведнъж, предложенията за филтри, пробвай пакет.

GET  /v1/net/accounts                     акаунт + връзка в един ред, служебните отделно
POST /v1/net/accounts                     нов акаунт за гейт: {owner, label, gateway_id?}
POST /v1/net/accounts/{id}/password       нова парола (старата връзка се прекъсва)
PATCH /v1/net/accounts/{id}               {owner?, label?, topics?}
GET  /v1/net/denied                       отказани опити за вход
GET/POST /v1/net/test-message             пробно съобщение в канал, през пазения изход
POST /v1/net/points/level                 ниво на няколко точки наведнъж
GET/POST /v1/net/points/cleanup           „гейтове“, които са имена на теми
POST /v1/net/channels                     няколко канала в списък 1 или 2 наведнъж
GET  /v1/net/levels/{level}/impact        какво ще стане, ако нивото започне да спира
GET  /v1/net/zone-impact                  колко съобщения засяга правило между две области
GET/POST /v1/net/noise                    кой шуми; „Спри“, „Остави“, „Не ме питай повече“
POST /v1/net/try-packet                   кой филтър спира такъв пакет и защо
"""
from __future__ import annotations

import json
import re
import secrets
import time
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from ..broker.accounts import GATEWAY_LEVEL, OWNERS, apply_account, resync_accounts
from ..broker.adapter import BrokerUnavailable
from ..config import settings
from ..endpoints.sync import apply_factory, sync_endpoints
from ..policy.match import PolicyCtx
from ..security import CurrentUser, audit, may_set, require_admin, require_perm
from .broker import credential_error

router = APIRouter(prefix="/v1/net", tags=["net"])
GW_RE = re.compile(r"^![0-9a-f]{8}$")
_rate: dict[str, tuple[float, int, float]] = {}      # client_id → (кога, брояч, пакети/мин)


def _norm_gw(v: str | None) -> str | None:
    g = (v or "").strip().lower()
    if not g:
        return None
    g = g if g.startswith("!") else "!" + g
    if not GW_RE.match(g):
        raise HTTPException(422, "ID на гейта е ! и 8 знака, напр. !a1b2c3d4")
    return g


def _per_min(cid: str, total: int, now: float) -> float | None:
    """Пакети в минута от брояча на EMQX (разлика между две четения, поне 5 s)."""
    prev = _rate.get(cid)
    if prev is None or total < prev[1]:
        _rate[cid] = (now, total, -1.0)
        return None
    if now - prev[0] < 5:
        return prev[2] if prev[2] >= 0 else None
    v = (total - prev[1]) * 60 / (now - prev[0])
    _rate[cid] = (now, total, v)
    return v


async def reload_all(request: Request) -> None:
    pool = request.app.state.pool
    await sync_endpoints(pool)
    zr = getattr(request.app.state, "zones", None)
    if zr is not None:
        await zr.reload()
    await request.app.state.policy.reload()


@router.get("/accounts")
async def accounts(request: Request, user: CurrentUser = Depends(require_perm("broker", "view"))):
    pool = request.app.state.pool
    creds = await pool.fetch(
        "SELECT c.id::text AS id, c.username, c.kind, c.product, c.instance, c.owner, c.label, c.created_at, c.allowed_topics,"
        " g.gateway_id AS bound FROM mqtt_credentials c LEFT JOIN gateways g ON g.credential_id = c.id ORDER BY c.created_at")
    users: dict[str, list[str]] = {}
    for r in await pool.fetch("SELECT g.gateway_id, g.last_user FROM gateways g LEFT JOIN mqtt_credentials c ON c.username = g.last_user"
                              " WHERE g.last_user IS NOT NULL AND g.last_user_at > now() - interval '7 days'"
                              " AND (c.id IS NULL OR g.last_user_at >= c.created_at)"):     # изтрит и нов акаунт със същото име не наследява старите гейтове
        users.setdefault(r["last_user"], []).append(r["gateway_id"])
    err, clients = None, []
    try:
        clients = await request.app.state.adapter.clients(limit=1000)
    except Exception as exc:      # noqa: BLE001 — списъкът на акаунтите се вижда и при паднал брокер
        err = str(exc)[:160] or "брокерът не отговаря"
    now = time.time()
    by_user: dict[str, list[dict]] = {}
    for c in clients:
        v = _per_min(str(c.get("clientid")), int(c.get("recv_msg") or 0), now)
        by_user.setdefault(c.get("username") or "", []).append({
            "client_id": c.get("clientid"), "ip": c.get("ip_address"), "since": c.get("connected_at"),
            "up": c.get("connected") is not False, "per_min": None if v is None else round(v, 1), "subs": c.get("subscriptions_cnt") or 0})
    for k in [k for k in _rate if k not in {str(c.get("clientid")) for c in clients}]:
        _rate.pop(k, None)
    lv = {r["ref_id"]: (r["id"], r["trust_level"]) for r in await pool.fetch("SELECT id::text AS id, ref_id, trust_level FROM endpoints")}
    ids = {g for v in users.values() for g in v} | {r["bound"] for r in creds if r["bound"]}
    nm = await request.app.state.names.many(sorted(ids)) if ids else {}
    rows, seen = [], set()
    for r in creds:
        seen.add(r["username"])
        conns = by_user.get(r["username"], [])
        gws = [r["bound"]] if r["bound"] else users.get(r["username"], [])[:20]
        point = lv.get(r["id"]) if r["kind"] == "suite" else lv.get(gws[0]) if gws else None
        topics = r["allowed_topics"]
        rows.append({
            "id": r["id"], "username": r["username"], "label": r["label"], "owner": r["owner"], "kind": r["kind"],
            "product": r["product"], "instance": r["instance"], "created_at": r["created_at"].isoformat(),
            "topics": json.loads(topics) if isinstance(topics, str) else (topics or []),
            "up": any(c["up"] for c in conns), "conns": conns,
            "per_min": round(sum(c["per_min"] or 0 for c in conns), 1) if any(c["per_min"] is not None for c in conns) else None,
            "since": min((c["since"] for c in conns if c["since"]), default=None),
            "gateways": [{"id": g, "name": (nm.get(g) or {}).get("title") or g} for g in gws],
            "point": point[0] if point else None, "level": point[1] if point else GATEWAY_LEVEL.get(r["owner"] or ""),
            "bound": r["bound"]})
    service = settings().emqx_ingest_user
    other = []
    for u, conns in by_user.items():
        if u in seen:
            continue
        for c in conns:
            other.append({**c, "username": u or None, "service": u == service or str(c["client_id"]).startswith(("meshgate-", "mg-"))})
    up = sum(1 for r in rows if r["up"])
    return {"data": {"rows": rows, "other": other, "error": err, "limit_hit": len(clients) >= 1000,
                     "summary": {"saved": len(rows), "up": up, "down": len(rows) - up}}}


class AccountIn(BaseModel):
    owner: str
    label: str = Field(min_length=1, max_length=60)
    gateway_id: str | None = None
    username: str | None = None


def _slug(label: str) -> str:
    tr = dict(zip("абвгдезийклмнопрстуфхъьюя", ["a", "b", "v", "g", "d", "e", "z", "i", "y", "k", "l", "m", "n", "o", "p", "r", "s", "t", "u", "f", "h", "a", "y", "yu", "ya"]))
    tr.update({"ж": "zh", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sht"})
    s = "".join(tr.get(ch, ch) for ch in label.lower())
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")[:30] or "gw"


@router.post("/accounts", status_code=201)
async def create_account(body: AccountIn, request: Request, user: CurrentUser = Depends(require_admin)):
    if body.owner not in OWNERS:
        raise HTTPException(422, "Чий е? — мой, на приятел, непознат или обществен")
    pool, adapter = request.app.state.pool, request.app.state.adapter
    gw = _norm_gw(body.gateway_id)
    if gw and await pool.fetchval("SELECT 1 FROM gateways WHERE gateway_id = $1 AND credential_id IS NOT NULL", gw):
        raise HTTPException(409, f"гейтът {gw} вече има акаунт")
    name = (body.username or "").strip() or f"{'pub' if body.owner == 'public' else 'gw'}-{_slug(body.label)}"
    base = name
    for i in range(2, 100):
        if not await pool.fetchval("SELECT 1 FROM mqtt_credentials WHERE lower(username) = lower($1)", name):
            break
        if body.username:
            raise HTTPException(409, "има акаунт с това име")
        name = f"{base}-{i}"
    err = credential_error(name, ["msh/#"], settings().emqx_ingest_user)
    if err:
        raise HTTPException(422, err)
    password = secrets.token_urlsafe(12)
    cid = await pool.fetchval("INSERT INTO mqtt_credentials (username, allowed_topics, kind, owner, label) VALUES ($1, '[]'::jsonb, 'client', $2, $3)"
                              " RETURNING id::text", name, body.owner, body.label.strip())
    try:
        await adapter.create_mqtt_user(name, password)
        left = await apply_account(pool, adapter, name, body.owner)
    except BrokerUnavailable as exc:
        await pool.execute("DELETE FROM mqtt_credentials WHERE id = $1::uuid", cid)
        try:
            await adapter.delete_mqtt_user(name)
        except BrokerUnavailable:
            pass
        raise HTTPException(503, f"broker_unavailable: {exc}")
    if gw:
        if body.owner == "mine":
            from .gateways import TrustIn, set_trust
            await set_trust(gw, TrustIn(mode="own", credential_id=cid), request, user)
        else:
            await pool.execute("INSERT INTO gateways (gateway_id, kind, trust, last_user, last_user_at, node_num)"
                               " VALUES ($1, 'mqtt', 'observed', $2, now(), ('x' || substr($1, 2))::bit(32)::bigint)"
                               " ON CONFLICT (gateway_id) DO UPDATE SET last_user = $2, last_user_at = now()", gw, name)
    await audit(pool, user, "net.account.create", "mqtt_user", name, {"owner": body.owner, "gateway": gw})
    await reload_all(request)
    return {"data": {"id": cid, "username": name, "password": password, "owner": body.owner, "gateway_id": gw,
                     "level": GATEWAY_LEVEL[body.owner], "left_out": left}}


async def _cred(pool, cid: str):
    try:
        uuid.UUID(cid)
    except ValueError:
        raise HTTPException(404, "няма такъв акаунт")
    r = await pool.fetchrow("SELECT id::text AS id, username, kind, owner, label, instance FROM mqtt_credentials WHERE id = $1::uuid", cid)
    if r is None:
        raise HTTPException(404, "няма такъв акаунт")
    return r


async def kick_user(adapter, username: str) -> int:
    n = 0
    for c in await adapter.clients(limit=1000):
        if c.get("username") == username and c.get("clientid"):
            await adapter.kick_client(c["clientid"])
            n += 1
    return n


@router.post("/accounts/{cid}/password")
async def new_password(cid: str, request: Request, user: CurrentUser = Depends(require_admin)):
    pool, adapter = request.app.state.pool, request.app.state.adapter
    r = await _cred(pool, cid)
    password = secrets.token_urlsafe(12)
    try:
        await adapter.set_mqtt_password(r["username"], password)
        kicked = await kick_user(adapter, r["username"])
    except BrokerUnavailable as exc:
        raise HTTPException(503, f"broker_unavailable: {exc}")
    await pool.execute("UPDATE mqtt_credentials SET password_set_at = now() WHERE id = $1::uuid", cid)
    await audit(pool, user, "net.account.password", "mqtt_user", r["username"], {"kicked": kicked})
    return {"data": {"username": r["username"], "password": password, "kicked": kicked}}


class AccountPatch(BaseModel):
    owner: str | None = None
    label: str | None = Field(default=None, max_length=60)
    topics: list[str] | None = None


@router.patch("/accounts/{cid}")
async def patch_account(cid: str, body: AccountPatch, request: Request, user: CurrentUser = Depends(require_admin)):
    pool, adapter = request.app.state.pool, request.app.state.adapter
    r = await _cred(pool, cid)
    if body.owner is not None and body.owner not in OWNERS:
        raise HTTPException(422, "Чий е? — мой, на приятел, непознат или обществен")
    if body.topics is not None and r["kind"] == "suite":
        raise HTTPException(422, "каналите на програмата се избират в нейната точка")
    left: list[str] = []
    try:
        if body.topics is not None:
            topics = [t.strip() for t in body.topics if t.strip()]
            err = credential_error("ok-name", topics, settings().emqx_ingest_user)
            if err:
                raise HTTPException(422, err)
            await adapter.set_acl_rules(r["username"], topics, action="all")
            await pool.execute("UPDATE mqtt_credentials SET allowed_topics = $2::jsonb WHERE id = $1::uuid", cid, json.dumps(topics))
        elif body.owner is not None and r["kind"] == "client":
            left = await apply_account(pool, adapter, r["username"], body.owner)
        if body.topics is not None or (body.owner is not None and r["kind"] == "client"):
            await kick_user(adapter, r["username"])      # EMQX проверява правата при абонамент: старият остава до ново закачане
    except BrokerUnavailable as exc:
        raise HTTPException(503, f"broker_unavailable: {exc}")
    if body.owner is not None:
        await pool.execute("UPDATE mqtt_credentials SET owner = $2 WHERE id = $1::uuid", cid, body.owner)
    if body.label is not None:
        await pool.execute("UPDATE mqtt_credentials SET label = $2 WHERE id = $1::uuid", cid, body.label.strip() or None)
    await audit(pool, user, "net.account.update", "mqtt_user", r["username"],
                {"before": {"owner": r["owner"], "label": r["label"]}, "after": body.model_dump(exclude_none=True)})
    await reload_all(request)
    return {"data": {"id": cid, "left_out": left}}


@router.get("/denied")
async def denied(request: Request, hours: int = 24, user: CurrentUser = Depends(require_perm("broker", "view"))):
    rows = await request.app.state.pool.fetch(
        "SELECT username, ip, reason, count(*)::int AS n, max(ts) AS last FROM mqtt_denied WHERE ts > now() - make_interval(hours => $1)"
        " GROUP BY 1, 2, 3 ORDER BY last DESC LIMIT 100", min(max(hours, 1), 720))
    return {"data": [{**dict(r), "last": r["last"].isoformat()} for r in rows]}


class BulkLevel(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=1000)
    level: int | None = None          # None → по предложение на системата


@router.post("/points/level")
async def bulk_level(body: BulkLevel, request: Request, user: CurrentUser = Depends(require_perm("zones", "configure"))):
    if body.level is not None and not 1 <= body.level <= 7:
        raise HTTPException(422, "нивото е от 1 до 7")
    try:
        ids = [str(uuid.UUID(x)) for x in body.ids]
    except ValueError:
        raise HTTPException(422, "непозната точка")
    pool = request.app.state.pool
    if body.level is None:
        n = await pool.execute("UPDATE endpoints SET trust_level = trust_default, trust_set_by = NULL, trust_set_at = NULL, updated_at = now()"
                               " WHERE id = ANY($1::uuid[])", ids)
    else:
        n = await pool.execute("UPDATE endpoints SET trust_level = $2, trust_set_by = $3, trust_set_at = now(), updated_at = now()"
                               " WHERE id = ANY($1::uuid[])", ids, body.level, user.username)
    await audit(pool, user, "endpoint.bulk_level", "endpoint", None, {"level": body.level, "ids": ids})
    await apply_factory(pool)
    await request.app.state.policy.reload()
    return {"data": {"changed": int(n.split()[-1])}}


CLEAN_SQL = "FROM gateways g WHERE g.kind = 'mqtt' AND g.gateway_id !~* '^![0-9a-f]{8}$' AND g.credential_id IS NULL"


@router.get("/points/cleanup")
async def cleanup_list(request: Request, user: CurrentUser = Depends(require_perm("zones", "view"))):
    rows = await request.app.state.pool.fetch(f"SELECT g.gateway_id, g.last_heard {CLEAN_SQL} ORDER BY g.last_heard DESC")
    return {"data": [{"id": r["gateway_id"], "last": r["last_heard"].isoformat()} for r in rows]}


class CleanIn(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=2000)


@router.post("/points/cleanup")
async def cleanup(body: CleanIn, request: Request, user: CurrentUser = Depends(require_admin)):
    pool = request.app.state.pool
    async with pool.acquire() as conn:
        async with conn.transaction():
            ids = [r["gateway_id"] for r in await conn.fetch(f"SELECT g.gateway_id {CLEAN_SQL} AND g.gateway_id = ANY($1::text[])", body.ids)]
            await conn.execute("DELETE FROM gateway_channels WHERE gateway_id = ANY($1::text[])", ids)
            await conn.execute("DELETE FROM gateways WHERE gateway_id = ANY($1::text[])", ids)
    await audit(pool, user, "endpoint.cleanup", "gateway", None, {"removed": ids})
    await reload_all(request)
    return {"data": {"removed": len(ids)}}


class ChannelsIn(BaseModel):
    channels: list[str] = Field(min_length=1, max_length=200)
    list: int


def public_channels(request: Request) -> set[str]:
    """Каналите, чиито пакети наистина се отварят с общия ключ AQ== (не само по име)."""
    from ..ingest.mesh_decode import expand_psk
    ing = getattr(request.app.state, "ingest", None)
    key, bag = expand_psk(b"\x01"), getattr(ing, "key_bag", None)
    return {c for c, k in (getattr(bag, "learned", None) or {}).items() if k == key} | set(getattr(ing, "psk_defaults", []) or [])


@router.get("/outbound")
async def outbound_state(request: Request, user: CurrentUser = Depends(require_perm("bridges", "view"))):
    """Изключено ли е изнасянето през bridges за цялата програма (ключът на профила)."""
    return {"data": {"outbound_off": not request.app.state.bridge.outbound_enabled}}


@router.get("/channels")
async def channels(request: Request, user: CurrentUser = Depends(require_perm("zones", "view"))):
    pub = public_channels(request)
    rows = await request.app.state.pool.fetch(
        "SELECT gc.channel, sum(gc.packets)::bigint AS n, count(DISTINCT gc.gateway_id)::int AS gws, k.list_no FROM gateway_channels gc"
        " LEFT JOIN known_channels k ON k.channel = gc.channel WHERE gc.last_ts > now() - interval '7 days' AND gc.channel <> ''"
        " GROUP BY gc.channel, k.list_no ORDER BY 2 DESC LIMIT 200")
    seen = {r["channel"] for r in rows}
    known = await request.app.state.pool.fetch("SELECT channel, list_no FROM known_channels ORDER BY channel")
    out = [{"channel": r["channel"], "packets": int(r["n"]), "gateways": r["gws"], "list": r["list_no"], "public": r["channel"] in pub} for r in rows]
    out += [{"channel": k["channel"], "packets": 0, "gateways": 0, "list": k["list_no"], "public": k["channel"] in pub} for k in known if k["channel"] not in seen]
    return {"data": out}


@router.post("/channels")
async def set_channels(body: ChannelsIn, request: Request, user: CurrentUser = Depends(require_perm("zones", "configure"))):
    if body.list not in (0, 1, 2):
        raise HTTPException(422, "списъкът е 1, 2 или 0 (махни)")
    if not may_set(user, "zones"):
        raise HTTPException(403, "forbidden: списъците се сменят от администратор")
    chans = [c.strip() for c in body.channels if c.strip() and len(c.strip()) <= 64]
    pool = request.app.state.pool
    if body.list == 0:
        await pool.execute("DELETE FROM known_channels WHERE channel = ANY($1::text[])", chans)
    else:
        await pool.executemany("INSERT INTO known_channels (channel, source, added_by, list_no) VALUES ($1, 'manual', $2, $3)"
                               " ON CONFLICT (channel) DO UPDATE SET list_no = $3", [(c, user.username, body.list) for c in chans])
    await audit(pool, user, "learning.channels", "known_channel", None, {"channels": chans, "list": body.list})
    await apply_factory(pool)
    await request.app.state.policy.reload()
    n = await resync_accounts(pool, request.app.state.adapter)
    return {"data": {"channels": len(chans), "accounts": n}}


@router.get("/levels/{level}/impact")
async def level_impact(level: int, request: Request, user: CurrentUser = Depends(require_perm("zones", "view"))):
    """Какво ще спре нивото, ако мине на „Спира наистина“: по канали и по гейтове, от последните 24 часа."""
    if not 1 <= level <= 7:
        raise HTTPException(404, "няма такова ниво")
    pool = request.app.state.pool
    from ..endpoints.factory import TEMPLATES
    tpl = {t.key for t in TEMPLATES[level]}
    known = [r["channel"] for r in await pool.fetch("SELECT channel FROM known_channels")]
    pts = await pool.fetch("SELECT kind, ref_id FROM endpoints WHERE trust_level = $1 AND NOT factory_off AND NOT read_all", level)
    open_n = await pool.fetchval("SELECT count(*) FROM endpoints WHERE trust_level = $1 AND read_all", level)
    gws = [p["ref_id"].lower() for p in pts if p["kind"] == "gateway"]
    brs = [p["ref_id"] for p in pts if p["kind"] == "remote_bridge"]
    cond = "true" if "all" in tpl else "channel IS NOT NULL AND NOT (channel = ANY($3::text[]))" if "unknown_ch" in tpl and known else "false"
    rows = await pool.fetch(
        "SELECT channel, lower(gateway_id) AS gw, count(*)::int AS n FROM packet_obs WHERE first_ts > now() - interval '24 hours'"
        f" AND (lower(gateway_id) = ANY($1::text[]) OR bridge_id::text = ANY($2::text[])) AND ($3::text[] IS NOT NULL) AND {cond}"
        " GROUP BY 1, 2 ORDER BY 3 DESC LIMIT 2000", gws, brs, known)
    total = await pool.fetchval("SELECT count(*) FROM packet_obs WHERE first_ts > now() - interval '24 hours'"
                                " AND (lower(gateway_id) = ANY($1::text[]) OR bridge_id::text = ANY($2::text[]))", gws, brs)
    ch: dict[str, int] = {}
    gw: dict[str, int] = {}
    for r in rows:
        ch[r["channel"] or "—"] = ch.get(r["channel"] or "—", 0) + r["n"]
        gw[r["gw"]] = gw.get(r["gw"], 0) + r["n"]
    top = sorted(gw.items(), key=lambda x: -x[1])[:15]
    nm = await request.app.state.names.many([g for g, _ in top]) if top else {}
    stop = sum(ch.values())
    main = [c["channel"] for c in await pool.fetch(
        "SELECT channel, sum(packets) AS n FROM gateway_channels WHERE last_ts > now() - interval '24 hours' AND channel <> '' GROUP BY 1 ORDER BY 2 DESC LIMIT 3")]
    return {"data": {"level": level, "points": len(pts), "read_all": open_n, "stop": stop, "total": int(total or 0),
                     "channels": [{"channel": c, "n": n} for c, n in sorted(ch.items(), key=lambda x: -x[1])[:15]],
                     "gateways": [{"id": g, "name": (nm.get(g) or {}).get("title") or g, "n": n} for g, n in top],
                     "blocked_by": [c for c in main if c not in known]}}      # главните канали още не са познати → бутонът е заключен


@router.get("/zone-impact")
async def zone_impact(src: str, dst: str, request: Request, user: CurrentUser = Depends(require_perm("zones", "view"))):
    counts = await request.app.state.zones.counts(1440)

    def hit(a, b):
        return a == b or (a == "bridge:*" and b.startswith("bridge:")) or a == "*"
    out = {"allow": 0, "deny": 0, "monitor": 0}
    for (s, d, v), n in counts.items():
        if hit(src, s) and hit(dst, d):
            out[v] += n
    return {"data": {"hours": 24, "total": sum(out.values()), **out}}


@router.get("/noise")
async def noise(request: Request, user: CurrentUser = Depends(require_perm("filters", "view"))):
    from ..noise import suggestions
    return {"data": await suggestions(request.app.state.pool, request.app.state.names)}


class NoiseIn(BaseModel):
    kind: str
    id: str
    action: str                      # stop | watch | rate | leave | never | ask
    per_min: int | None = Field(default=None, ge=1, le=10000)
    channel: str | None = None
    portnum: int | None = None
    hours: int | None = Field(default=None, ge=1, le=8760)


@router.post("/noise")
async def noise_act(body: NoiseIn, request: Request, user: CurrentUser = Depends(require_perm("filters", "operate"))):
    pool = request.app.state.pool
    if body.kind not in ("node", "gateway", "bridge"):
        raise HTTPException(422, "видът е node, gateway или bridge")
    if body.action in ("leave", "never", "ask"):
        if body.action == "ask":
            await pool.execute("DELETE FROM noise_ignores WHERE kind = $1 AND ref_id = $2", body.kind, body.id)
        else:
            await pool.execute("INSERT INTO noise_ignores (kind, ref_id, until, by_user) VALUES ($1, $2, CASE WHEN $3 THEN now() + interval '24 hours' END, $4)"
                               " ON CONFLICT (kind, ref_id) DO UPDATE SET until = EXCLUDED.until, by_user = $4",
                               body.kind, body.id, body.action == "leave", user.username)
        await audit(pool, user, f"noise.{body.action}", body.kind, body.id, {})
        return {"data": {"ok": True}}
    if body.action not in ("stop", "watch", "rate"):
        raise HTTPException(422, "непознато действие")
    if body.action != "watch" and not may_set(user, "filters"):
        raise HTTPException(403, "forbidden: спирането наистина е за администратор")
    ref = body.id if body.kind == "bridge" else _norm_gw(body.id)
    if not ref:
        raise HTTPException(422, "непознат възел")
    if body.action == "rate" and not body.per_min:
        raise HTTPException(422, "колко пакета в минута да минават")
    if body.kind == "bridge":
        title = await pool.fetchval("SELECT name FROM bridge_configs WHERE id::text = $1", ref)
        if title is None:
            raise HTTPException(404, "няма такъв bridge")
    else:
        title = ((await request.app.state.names.many([ref])).get(ref) or {}).get("title") or ref
    from ..noise import make_filter
    rid = await make_filter(pool, body.kind, ref, body.action, title, user.username, per_min=body.per_min, channel=body.channel,
                            portnum=body.portnum, hours=body.hours)
    await request.app.state.policy.reload()
    await audit(pool, user, "noise.filter", "filter_rule", rid, {"kind": body.kind, "id": body.id, "action": body.action, "channel": body.channel, "hours": body.hours})
    return {"data": {"id": rid}}


class PacketIn(BaseModel):
    node: str | None = None
    gateway: str | None = None
    bridge: str | None = None
    channel: str | None = None
    portnum: int | None = None
    to: str | None = None            # навън: bridge:<id> | air:<гейт>


@router.post("/try-packet")
async def try_packet(body: PacketIn, request: Request, user: CurrentUser = Depends(require_perm("filters", "view"))):
    """Минава ли такъв пакет: същите правила, по реда на проверка. Нищо не се брои и не се праща."""
    pol = request.app.state.policy
    ctx = PolicyCtx(bridge_id=body.bridge or None, gateway_id=_norm_gw(body.gateway), channel=body.channel or None, portnum=body.portnum,
                    from_node=int(body.node[1:], 16) if body.node and GW_RE.match(body.node.lower()) else None,
                    source_kind="bridge" if body.bridge else "direct", now=time.time(), dst_zone=body.to or None)
    steps, blocked = [], None
    for stage in (["egress"] if body.to else (["edge"] if body.bridge else []) + ["core"]):
        for r in pol.engine.rules:
            if r.stage != stage or not r.active(ctx.now) or not r.match.matches(ctx):
                continue
            real = r.mode == "enforce"
            v = "allow" if r.action == "allow" else "rate" if r.action == "rate" else "stop" if real else "would_stop"
            steps.append({"id": r.id, "name": r.name, "stage": stage, "priority": r.priority, "verdict": v,
                          "per_min": r.params.get("per_min") if r.action == "rate" else None, "real": real})
            if v == "stop":
                blocked = steps[-1]
            if r.action != "tag":
                break
        if blocked:
            break
    return {"data": {"blocked": blocked, "steps": steps, "checked": len(pol.engine.rules)}}
