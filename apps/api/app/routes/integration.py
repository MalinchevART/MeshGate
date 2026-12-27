"""Модул за външна интеграция: MeshGate се включва в по-голям мрежов проект
(напр. централен NMS) чрез API токен + REST + live поток + контролиран publish.
Контрактът е документиран в docs/08-external-integration.md."""

import asyncio
import json
import secrets
import time

from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field

import logging

from ..broker.adapter import BrokerUnavailable
from ..bridge.rules import mqtt_match
from ..bus import bus
from ..ext import cors as ext_cors
from ..ext import limits
from ..ext.auth import authenticate, token_hash
from ..ext.scopes import has_scope
from ..ext.scopes import ALL_SCOPES, DEFAULT_SCOPES, SCOPE_HELP, expand, normalize_scopes
from ..security import CurrentUser, audit, client_ip, require_admin, require_viewer
from ..util import parse_before

log = logging.getLogger("meshgate.integration")

router = APIRouter(prefix="/v1/integration", tags=["integration"])


class TokenPrincipal:
    def __init__(self, row_id: str, name: str, can_publish: bool, allowed_topics: list[str]):
        self.id = row_id
        self.name = name
        self.can_publish = can_publish
        self.allowed_topics = allowed_topics


async def _resolve_token(request: Request) -> TokenPrincipal | None:
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Bearer "):
        return None
    p = await authenticate(request.app.state.pool, auth.removeprefix("Bearer ").strip(), client_ip(request))
    if p is None:
        return None
    return TokenPrincipal(p.id, p.name, p.can_publish, p.allowed_topics)


def require_token(request: Request) -> TokenPrincipal:
    # синхронен вид, но се вика само от async маршрути с await _resolve_token
    raise HTTPException(status_code=401, detail="unauthorized")


class TokenIn(BaseModel):
    name: str = Field(min_length=2, max_length=64)
    can_publish: bool = False
    allowed_topics: list[str] = Field(default_factory=list)
    # Ф9: обхвати за /v1/ext/*; без поле → read:* (обратна съвместимост)
    scopes: list[str] | None = None
    # №14: тесни токени
    expires_in_days: int | None = Field(default=None, ge=1, le=3650)
    rate_limit_per_min: int | None = None
    allowed_ips: list[str] = Field(default_factory=list)
    outbound_targets: list[str] = Field(default_factory=list)


# --- управление на токените (само admin, сесия) ---

@router.get("/tokens")
async def list_tokens(request: Request, user: CurrentUser = Depends(require_admin)):
    rows = await request.app.state.pool.fetch(
        "SELECT id, name, can_publish, allowed_topics, scopes, created_at, last_used_at, last_used_ip,"
        " expires_at, rate_limit_per_min, allowed_ips, outbound_targets"
        " FROM api_tokens ORDER BY created_at"
    )
    return {
        "data": [
            {
                "id": str(r["id"]),
                "name": r["name"],
                "can_publish": r["can_publish"],
                "allowed_topics": r["allowed_topics"],
                "scopes": _scopes_out(r["scopes"]),
                "created_at": r["created_at"].isoformat(),
                "last_used_at": r["last_used_at"].isoformat() if r["last_used_at"] else None,
                "last_used_ip": r["last_used_ip"],
                "expires_at": r["expires_at"].isoformat() if r["expires_at"] else None,
                "expired": limits.is_expired(r["expires_at"]),
                "rate_limit_per_min": r["rate_limit_per_min"],
                "allowed_ips": _lst(r["allowed_ips"]),
                "outbound_targets": _lst(r["outbound_targets"]),
            }
            for r in rows
        ]
    }


def _lst(v) -> list:
    raw = json.loads(v) if isinstance(v, str) else v
    return list(raw) if isinstance(raw, list) else []


def _scopes_out(v) -> list[str]:
    raw = json.loads(v) if isinstance(v, str) else v
    return list(raw) if isinstance(raw, list) else list(DEFAULT_SCOPES)


@router.get("/scopes")
async def list_scopes(user: CurrentUser = Depends(require_admin)):
    """Каталог на обхватите за формата „нов токен“."""
    return {"data": [{"scope": s, "help": SCOPE_HELP[s]} for s in ALL_SCOPES]}


class ExtSettingsIn(BaseModel):
    cors_origins: list[str] = Field(default_factory=list)


@router.get("/ext-settings")
async def get_ext_settings(request: Request, user: CurrentUser = Depends(require_admin)):
    ext_cors.invalidate()
    return {"data": {"cors_origins": await ext_cors.allowed_origins(request.app.state.pool)}}


@router.put("/ext-settings")
async def put_ext_settings(body: ExtSettingsIn, request: Request, user: CurrentUser = Depends(require_admin)):
    """settings.ext.cors_origins — кои браузърни произходи (напр. MeshControl) могат да викат /v1/ext/*."""
    try:
        origins = ext_cors.normalize_origins(body.cors_origins)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"validation_failed: {exc}")
    pool = request.app.state.pool
    await pool.execute(
        "INSERT INTO settings (key, value) VALUES ('ext', $1::jsonb)"
        " ON CONFLICT (key) DO UPDATE SET value = settings.value || $1::jsonb, updated_at = now()",
        json.dumps({"cors_origins": origins}))
    ext_cors.invalidate()
    await audit(pool, user, "integration.ext_settings", "settings", "ext", {"cors_origins": origins})
    return {"data": {"cors_origins": origins}}


@router.post("/tokens", status_code=201)
async def create_token(body: TokenIn, request: Request, user: CurrentUser = Depends(require_admin)):
    if body.can_publish and not body.allowed_topics:
        raise HTTPException(
            status_code=422,
            detail="validation_failed: токен с publish изисква allowed_topics",
        )
    try:
        scopes = normalize_scopes(body.scopes)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"validation_failed: {exc}")
    try:
        ips = limits.normalize_ips(body.allowed_ips)
        rate = limits.normalize_rate(body.rate_limit_per_min)
        targets = limits.normalize_targets(body.outbound_targets, scopes)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"validation_failed: {exc}")
    token = "mg_" + secrets.token_urlsafe(32)
    pool = request.app.state.pool
    row = await pool.fetchrow(
        "INSERT INTO api_tokens (name, token_hash, can_publish, allowed_topics, scopes, expires_at,"
        " rate_limit_per_min, allowed_ips, outbound_targets)"
        " VALUES ($1,$2,$3,$4::jsonb,$5::jsonb,"
        " CASE WHEN $6::int IS NULL THEN NULL ELSE now() + make_interval(days => $6::int) END,"
        " $7,$8::jsonb,$9::jsonb) RETURNING id, expires_at",
        body.name,
        token_hash(token),
        body.can_publish,
        json.dumps(body.allowed_topics),
        json.dumps(scopes),
        body.expires_in_days,
        rate,
        json.dumps(ips),
        json.dumps(targets),
    )
    await audit(pool, user, "integration.token_create", "token", body.name,
                {"can_publish": body.can_publish, "topics": body.allowed_topics, "scopes": scopes,
                 "expires_at": row["expires_at"].isoformat() if row["expires_at"] else None,
                 "rate_limit_per_min": rate, "allowed_ips": ips, "outbound_targets": targets})
    # токенът се показва САМО тук — в базата е само SHA-256 хешът
    return {"data": {"id": str(row["id"]), "name": body.name, "token": token, "scopes": scopes,
                     "expires_at": row["expires_at"].isoformat() if row["expires_at"] else None}}


@router.get("/contract")
async def contract(request: Request, user: CurrentUser = Depends(require_viewer)):
    """№16: жива таблица на договора /v1/ext — точки (обхват), канали (схема, обхват, колко клиента слушат сега)."""
    from ..ext.hub import CHANNELS, SCHEMAS
    from ..ext.openapi import API_VERSION, ext_openapi
    spec = ext_openapi(request.app)
    hub = request.app.state.ext_hub
    rest = [{"method": m.upper(), "path": path, "scope": op.get("x-required-scope"), "summary": op.get("summary")}
            for path, ops in sorted(spec["paths"].items()) for m, op in ops.items()]
    return {"data": {"version": API_VERSION, "rest": rest,
                     "channels": [{"channel": c, "schema": SCHEMAS[c], "scope": n,
                                   "listeners": sum(1 for cl in hub.clients if c in cl.subs)} for c, n in CHANNELS.items()],
                     "hub": hub.stats()}}


@router.get("/tokens/{token_id}/can")
async def token_can(token_id: str, request: Request, user: CurrentUser = Depends(require_admin)):
    """№14: „Какво може този токен“ — точки, канали и ограничения на живо от договора."""
    row = await request.app.state.pool.fetchrow(
        "SELECT name, scopes, expires_at, rate_limit_per_min, allowed_ips, outbound_targets FROM api_tokens WHERE id=$1",
        token_id)
    if not row:
        raise HTTPException(status_code=404, detail="not_found")
    scopes = _scopes_out(row["scopes"])
    from ..ext.hub import CHANNELS
    from ..ext.openapi import ext_openapi
    spec = ext_openapi(request.app)
    can_ws = has_scope(scopes, "events:subscribe")
    rest = []
    for path, ops in sorted(spec["paths"].items()):
        for m, op in ops.items():
            need = op.get("x-required-scope")
            rest.append({"method": m.upper(), "path": path, "scope": need,
                         "allowed": need is None or has_scope(scopes, need), "summary": op.get("summary")})
    return {"data": {
        "name": row["name"], "scopes": expand(scopes), "rest": rest,
        "ws": {"allowed": can_ws, "channels": [{"channel": c, "scope": n, "allowed": can_ws and has_scope(scopes, n)}
                                                for c, n in CHANNELS.items()]},
        "limits": {"expires_at": row["expires_at"].isoformat() if row["expires_at"] else None,
                   "expired": limits.is_expired(row["expires_at"]), "rate_limit_per_min": row["rate_limit_per_min"],
                   "allowed_ips": _lst(row["allowed_ips"]), "outbound_targets": _lst(row["outbound_targets"])}}}


@router.delete("/tokens/{token_id}")
async def delete_token(token_id: str, request: Request, user: CurrentUser = Depends(require_admin)):
    pool = request.app.state.pool
    name = await pool.fetchval("DELETE FROM api_tokens WHERE id=$1 RETURNING name", token_id)
    if not name:
        raise HTTPException(status_code=404, detail="not_found")
    limits.LIMITER.forget(token_id)
    await audit(pool, user, "integration.token_delete", "token", name)
    return {"data": {"ok": True}}


# --- външен API (Bearer токен) ---

@router.get("/status")
async def integration_status(request: Request):
    principal = await _resolve_token(request)
    if principal is None:
        raise HTTPException(status_code=401, detail="unauthorized")
    state = request.app.state
    try:
        broker = await state.adapter.status()
    except BrokerUnavailable:
        broker = None
    return {
        "data": {
            "app": "meshgate",
            "token_name": principal.name,
            "broker": broker,
            "bridges": state.bridge.summary(),
            "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
    }


@router.get("/devices")
async def integration_devices(request: Request, limit: int = 100):
    principal = await _resolve_token(request)
    if principal is None:
        raise HTTPException(status_code=401, detail="unauthorized")
    limit = min(limit, 200)
    rows = await request.app.state.pool.fetch(
        "SELECT external_id, protocol, status, last_seen_at FROM devices"
        " ORDER BY last_seen_at DESC LIMIT $1",
        limit,
    )
    return {
        "data": [
            {
                "external_id": r["external_id"],
                "protocol": r["protocol"],
                "status": r["status"],
                "last_seen_at": r["last_seen_at"].isoformat(),
            }
            for r in rows
        ]
    }


@router.get("/packets")
async def integration_packets(
    request: Request,
    topic: str | None = None,
    limit: int = 50,
    before: str | None = None,
):
    principal = await _resolve_token(request)
    if principal is None:
        raise HTTPException(status_code=401, detail="unauthorized")
    limit = min(limit, 200)
    where = ["TRUE"]
    args: list = []
    if topic:
        args.append(f"%{topic}%")
        where.append(f"topic LIKE ${len(args)}")
    if before:
        args.append(parse_before(before))
        where.append(f"ts < ${len(args)}")
    args.append(limit)
    rows = await request.app.state.pool.fetch(
        f"SELECT ts, topic, packet_type, decode_status, payload_size FROM packets"
        f" WHERE {' AND '.join(where)} ORDER BY ts DESC LIMIT ${len(args)}",
        *args,
    )
    return {
        "data": [
            {
                "ts": r["ts"].isoformat(),
                "topic": r["topic"],
                "packet_type": r["packet_type"],
                "decode_status": r["decode_status"],
                "payload_size": r["payload_size"],
            }
            for r in rows
        ]
    }


@router.get("/dashboard")
async def integration_dashboard(request: Request, hours: int = 24):
    """Същият отговор като GET /v1/dashboard, но с Bearer токен (n8n/NMS
    нямат cookie сесия). Само четене."""
    principal = await _resolve_token(request)
    if principal is None:
        raise HTTPException(status_code=401, detail="unauthorized")
    from .dashboard import dashboard

    return await dashboard(
        request, hours, user=CurrentUser(id=principal.id, username=principal.name, role="viewer")
    )


class IntegrationPublishIn(BaseModel):
    topic: str
    payload: str


@router.post("/publish")
async def integration_publish(body: IntegrationPublishIn, request: Request):
    principal = await _resolve_token(request)
    if principal is None:
        raise HTTPException(status_code=401, detail="unauthorized")
    if not principal.can_publish:
        raise HTTPException(status_code=403, detail="forbidden: токенът няма publish")
    if not any(mqtt_match(pat, body.topic) for pat in principal.allowed_topics):
        raise HTTPException(
            status_code=403,
            detail=f"forbidden: темата не е в allowed_topics на токена",
        )
    # Ф4 downlink firewall: към msh/…/2/(e|json)/… само с изрично egress allow
    from ..policy.downlink import downlink_violation, egress_violation, service_violation
    msg = service_violation(body.topic) or downlink_violation(body.topic) or egress_violation(
        request.app.state.policy.rules, body.topic)
    if msg:
        await audit(request.app.state.pool, None, "egress.denied", "token", principal.name,
                    {"topic": body.topic, "where": "integration_publish"})
        raise HTTPException(status_code=422, detail=msg)
    try:
        await request.app.state.adapter.publish(body.topic, body.payload)
    except BrokerUnavailable as exc:
        raise HTTPException(status_code=503, detail=f"broker_unavailable: {exc}")
    await audit(
        request.app.state.pool,
        None,
        "integration.publish",
        "token",
        principal.name,
        {"topic": body.topic, "size": len(body.payload)},
    )
    return {"data": {"ok": True}}


DEPRECATION_HEADERS = [
    (b"deprecation", b"true"),
    (b"warning", b'299 meshgate "token in query string is deprecated; use /v1/ext/ws (auth in the first message)"'),
    (b"link", b'</v1/ext/ws>; rel="successor-version"'),
]
_deprecation_logged: set[str] = set()
WS_RECHECK_S = 60.0


@router.websocket("/ws/packets")
async def integration_ws(websocket: WebSocket):
    """ОТХВЪРЛЕНО (deprecated): токенът в query string остава в логовете на прокситата/историята.
    Работи както преди, но връща хедър Deprecation/Warning и пише предупреждение; препоръчан е /v1/ext/ws."""
    token = websocket.query_params.get("token", "")
    pool, ip = websocket.app.state.pool, client_ip(websocket)

    async def allowed():
        # същите проверки като /v1/ext: срок, разрешени адреси, спрян собственик, обхват
        p = await authenticate(pool, token, ip)
        return p if p is not None and p.can("read:packets") else None
    principal = await allowed()
    if principal is None:
        await websocket.close(code=4401)
        return
    if principal.name not in _deprecation_logged:
        _deprecation_logged.add(principal.name)
        log.warning("integration: токенът „%s“ ползва ОТХВЪРЛЕНОТО /v1/integration/ws/packets?token= — "
                    "премини на /v1/ext/ws (токен в първото съобщение)", principal.name)
    await websocket.accept(headers=DEPRECATION_HEADERS)
    topic_contains = websocket.query_params.get("topic") or None
    q = bus.subscribe()
    checked = time.monotonic()
    try:
        while True:
            if time.monotonic() - checked > WS_RECHECK_S:          # правото може да падне, докато връзката стои отворена
                checked = time.monotonic()
                if await allowed() is None:
                    await websocket.close(code=4401)
                    return
            get_task = asyncio.create_task(q.get())
            hb_task = asyncio.create_task(asyncio.sleep(15))
            done, pending = await asyncio.wait(
                {get_task, hb_task}, return_when=asyncio.FIRST_COMPLETED
            )
            for t in pending:
                t.cancel()
            if hb_task in done:
                await websocket.send_json({"type": "heartbeat"})
                continue
            event = get_task.result()
            if event.get("type") == "bridge.counters":
                continue  # вътрешни броячи на защитите — не за външния API
            data = event.get("data", {})
            if topic_contains and topic_contains not in data.get("topic", ""):
                continue
            await websocket.send_json(event)
    except WebSocketDisconnect:
        pass
    finally:
        bus.unsubscribe(q)
