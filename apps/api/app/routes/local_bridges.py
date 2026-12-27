"""Етап 4: локален суб-мост като точка — личен акаунт и права (ACL) в брокера.

  GET  /v1/local-bridges/meta                      продукти, тавани, познати канали
  POST /v1/local-bridges                           нов личен акаунт (админ) → паролата се показва ВЕДНЪЖ
  GET  /v1/local-bridges/{endpoint_id}/account     права, ACL като текст, свързан ли е сега
  POST /v1/local-bridges/{endpoint_id}/account/preview   „Ще смениш X → Y“
  PUT  /v1/local-bridges/{endpoint_id}/account     запази правата (админ) — първо в EMQX, после в базата
  POST /v1/local-bridges/{endpoint_id}/account/apply     запиши правата в EMQX отново (админ)
  POST /v1/local-bridges/{endpoint_id}/account/password  нова парола (админ)

Безопасно по подразбиране: новият акаунт може да пише САМО по каналите, които
администраторът е отметнал (празно = само чете); чете всички канали, докато не се избере списък."""
from __future__ import annotations

import json
import secrets

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from ..broker.adapter import BrokerUnavailable
from ..endpoints import local_bridge as lb
from ..endpoints.sync import sync_endpoints
from ..security import CurrentUser, audit, require_admin, require_perm
from .endpoints import _connected_users, _uuid

router = APIRouter(prefix="/v1/local-bridges", tags=["local-bridges"])

MQTT_PORT = 1883


class CreateIn(BaseModel):
    product: str
    instance: str
    write_channels: list[str] = []
    read_channels: list[str] | None = None     # None = всички канали
    notes: str | None = None


class RightsIn(BaseModel):
    write_channels: list[str] = []
    read_channels: list[str] | None = None


def _jl(v):
    if v is None:
        return None
    return json.loads(v) if isinstance(v, str) else list(v)


def _clean_rights(write, read) -> tuple[list[str], list[str] | None]:
    try:
        w = lb.clean_channels(write, lb.MAX_WRITE, "може да пише")
        r = None if read is None else lb.clean_channels(read, lb.MAX_READ, "може да чете")
    except ValueError as e:
        raise HTTPException(422, f"validation_failed: {e}")
    if r is not None and not r:
        raise HTTPException(422, "validation_failed: избери поне един канал за четене или „всички канали“")
    return w, r


async def _cred_of(pool, endpoint_id: str):
    r = await pool.fetchrow(
        "SELECT e.id AS eid, e.trust_level, c.id, c.username, c.product, c.instance, c.write_channels,"
        "       c.read_channels, c.acl_applied_at, c.acl_error, c.password_set_at, c.created_at"
        "  FROM endpoints e JOIN mqtt_credentials c ON c.id::text = e.ref_id AND c.kind = 'suite'"
        " WHERE e.id = $1::uuid AND e.kind = 'local_bridge'", _uuid(endpoint_id))
    if r is None:
        raise HTTPException(404, "няма такъв локален мост")
    if r["instance"] is None:
        raise HTTPException(409, "това е общ акаунт на продукта (nm-<продукт>) — правата му не се сменят оттук")
    return r


async def _push_acl(request: Request, cred_id, username: str, rules: list[dict]) -> str | None:
    """Записва правата в EMQX; връща грешката (или None) и я помни в базата."""
    pool = request.app.state.pool
    err = None
    try:
        await request.app.state.adapter.set_acl_rule_list(username, rules)
    except BrokerUnavailable as exc:
        err = str(exc)[:300]
    await pool.execute(
        "UPDATE mqtt_credentials SET acl_error = $2,"
        " acl_applied_at = CASE WHEN $2::text IS NULL THEN now() ELSE acl_applied_at END WHERE id = $1",
        cred_id, err)
    return err


def _connect_info(request: Request, username: str, product: str, instance: str) -> dict:
    host = request.headers.get("x-forwarded-host") or request.url.hostname or "localhost"
    return {"host": host.split(":")[0], "port": MQTT_PORT, "username": username,
            "own_topic": f"nm/{product}/{instance}/#"}


@router.get("/meta")
async def meta(request: Request, user: CurrentUser = Depends(require_perm("filters", "view"))):
    pool = request.app.state.pool
    known = [r["channel"] for r in await pool.fetch("SELECT channel FROM known_channels ORDER BY channel")]
    return {"data": {"products": [{"id": k, "name": v} for k, v in lb.PRODUCTS.items()],
                     "max_write": lb.MAX_WRITE, "max_read": lb.MAX_READ, "known_channels": known,
                     "port": MQTT_PORT}}


@router.post("", status_code=201)
async def create(body: CreateIn, request: Request, user: CurrentUser = Depends(require_admin)):
    try:
        product = lb.clean_product(body.product)
        instance = lb.clean_instance(body.instance)
    except ValueError as e:
        raise HTTPException(422, f"validation_failed: {e}")
    write, read = _clean_rights(body.write_channels, body.read_channels)
    username = lb.username_for(product, instance)
    pool = request.app.state.pool
    if await pool.fetchval("SELECT 1 FROM mqtt_credentials WHERE username = $1", username):
        raise HTTPException(409, f"копие „{instance}“ на {lb.PRODUCTS[product]} вече има")
    password = secrets.token_urlsafe(18)
    rules = lb.acl_rules(product, instance, write, read)
    adapter = request.app.state.adapter
    try:
        await adapter.create_mqtt_user(username, password)
        await adapter.set_acl_rule_list(username, rules)
    except BrokerUnavailable as exc:
        try:                              # без половин акаунт: потребител без права се маха
            await adapter.delete_mqtt_user(username)
        except BrokerUnavailable:
            pass
        raise HTTPException(503, f"broker_unavailable: {exc}")
    cid = await pool.fetchval(
        "INSERT INTO mqtt_credentials (username, allowed_topics, kind, product, instance, write_channels,"
        " read_channels, acl_applied_at, password_set_at)"
        " VALUES ($1, $2::jsonb, 'suite', $3, $4, $5::jsonb, $6::jsonb, now(), now()) RETURNING id",
        username, json.dumps([f"nm/{product}/{instance}/#"]), product, instance, json.dumps(write),
        None if read is None else json.dumps(read))
    zr = getattr(request.app.state, "zones", None)
    if zr is not None:
        await zr.reload()
    await sync_endpoints(pool)
    eid = await pool.fetchval("SELECT id FROM endpoints WHERE kind = 'local_bridge' AND ref_id = $1", str(cid))
    if body.notes:
        await pool.execute("UPDATE endpoints SET notes = $2 WHERE id = $1", eid, body.notes[:500])
    await request.app.state.policy.reload()
    await audit(pool, user, "local_bridge.create", "mqtt_user", username,
                {"product": product, "instance": instance, "write": write, "read": read})
    return {"data": {"endpoint_id": str(eid), "password": password,
                     **_connect_info(request, username, product, instance),
                     "write_channels": write, "read_channels": read, "acl": lb.acl_text(rules)}}


@router.get("/{endpoint_id}/account")
async def account(endpoint_id: str, request: Request, user: CurrentUser = Depends(require_perm("filters", "view"))):
    pool = request.app.state.pool
    c = await _cred_of(pool, endpoint_id)
    write, read = _jl(c["write_channels"]) or [], _jl(c["read_channels"])
    rules = lb.acl_rules(c["product"], c["instance"], write, read)
    connected = await _connected_users(request)
    known = {r["channel"] for r in await pool.fetch("SELECT channel FROM known_channels")}
    return {"data": {
        "product": c["product"], "product_name": lb.PRODUCTS.get(c["product"], c["product"]),
        "instance": c["instance"], "level": c["trust_level"],
        "write_channels": write, "read_channels": read,
        "unknown_write": [w for w in write if w not in known],
        "acl": lb.acl_text(rules), "acl_rules": len(rules),
        "acl_applied_at": c["acl_applied_at"].isoformat() if c["acl_applied_at"] else None,
        "acl_error": c["acl_error"],
        "password_set_at": c["password_set_at"].isoformat() if c["password_set_at"] else None,
        "connected": None if connected is None else c["username"] in connected,
        **_connect_info(request, c["username"], c["product"], c["instance"]),
        "max_write": lb.MAX_WRITE, "max_read": lb.MAX_READ}}


@router.post("/{endpoint_id}/account/preview")
async def preview(endpoint_id: str, body: RightsIn, request: Request,
                  user: CurrentUser = Depends(require_perm("filters", "view"))):
    pool = request.app.state.pool
    c = await _cred_of(pool, endpoint_id)
    write, read = _clean_rights(body.write_channels, body.read_channels)
    pv = lb.change_preview(_jl(c["write_channels"]) or [], write, _jl(c["read_channels"]), read)
    return {"data": {**pv, "acl_rules": len(lb.acl_rules(c["product"], c["instance"], write, read))}}


@router.put("/{endpoint_id}/account")
async def save(endpoint_id: str, body: RightsIn, request: Request, user: CurrentUser = Depends(require_admin)):
    pool = request.app.state.pool
    c = await _cred_of(pool, endpoint_id)
    write, read = _clean_rights(body.write_channels, body.read_channels)
    rules = lb.acl_rules(c["product"], c["instance"], write, read)
    err = None
    try:
        await request.app.state.adapter.set_acl_rule_list(c["username"], rules)
    except BrokerUnavailable as exc:
        err = str(exc)[:300]
    if err is not None:
        # брокерът не прие — базата остава със старите права (те действат в брокера)
        await pool.execute("UPDATE mqtt_credentials SET acl_error = $2 WHERE id = $1", c["id"], err)
        raise HTTPException(503, f"broker_unavailable: {err}")
    await pool.execute(
        "UPDATE mqtt_credentials SET write_channels = $2::jsonb, read_channels = $3::jsonb,"
        " allowed_topics = $4::jsonb, acl_applied_at = now(), acl_error = NULL WHERE id = $1",
        c["id"], json.dumps(write), None if read is None else json.dumps(read),
        json.dumps([f"nm/{c['product']}/{c['instance']}/#"]))
    pv = lb.change_preview(_jl(c["write_channels"]) or [], write, _jl(c["read_channels"]), read)
    await audit(pool, user, "local_bridge.rights", "mqtt_user", c["username"],
                {"write": write, "read": read, "change": pv})
    return {"data": {"ok": True, "write_channels": write, "read_channels": read, "change": pv,
                     "acl": lb.acl_text(rules)}}


@router.post("/{endpoint_id}/account/apply")
async def reapply(endpoint_id: str, request: Request, user: CurrentUser = Depends(require_admin)):
    """Записва правата в брокера отново (напр. след нов EMQX с празна база)."""
    pool = request.app.state.pool
    c = await _cred_of(pool, endpoint_id)
    rules = lb.acl_rules(c["product"], c["instance"], _jl(c["write_channels"]) or [], _jl(c["read_channels"]))
    err = await _push_acl(request, c["id"], c["username"], rules)
    if err:
        raise HTTPException(503, f"broker_unavailable: {err}")
    await audit(pool, user, "local_bridge.reapply", "mqtt_user", c["username"], {"rules": len(rules)})
    return {"data": {"ok": True, "acl_rules": len(rules)}}


@router.post("/{endpoint_id}/account/password")
async def new_password(endpoint_id: str, request: Request, user: CurrentUser = Depends(require_admin)):
    pool = request.app.state.pool
    c = await _cred_of(pool, endpoint_id)
    password = secrets.token_urlsafe(18)
    try:
        await request.app.state.adapter.set_mqtt_password(c["username"], password)
    except BrokerUnavailable as exc:
        raise HTTPException(503, f"broker_unavailable: {exc}")
    await pool.execute("UPDATE mqtt_credentials SET password_set_at = now() WHERE id = $1", c["id"])
    await audit(pool, user, "local_bridge.password", "mqtt_user", c["username"], {})
    return {"data": {"password": password, **_connect_info(request, c["username"], c["product"], c["instance"])}}


async def reapply_all(app) -> int:
    """При старт: правата на всички лични акаунти се записват в брокера (ако EMQX е нов/празен)."""
    pool = app.state.pool
    n = 0
    for c in await pool.fetch(
            "SELECT id, username, product, instance, write_channels, read_channels FROM mqtt_credentials"
            " WHERE kind = 'suite' AND instance IS NOT NULL"):
        rules = lb.acl_rules(c["product"], c["instance"], _jl(c["write_channels"]) or [], _jl(c["read_channels"]))
        err = None
        try:
            await app.state.adapter.set_acl_rule_list(c["username"], rules)
            n += 1
        except BrokerUnavailable as exc:
            err = str(exc)[:300]
        await pool.execute(
            "UPDATE mqtt_credentials SET acl_error = $2,"
            " acl_applied_at = CASE WHEN $2::text IS NULL THEN now() ELSE acl_applied_at END WHERE id = $1",
            c["id"], err)
    return n
