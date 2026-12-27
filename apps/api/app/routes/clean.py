"""№7: Интеграции → „Чист поток“ (mg/clean/…)."""
import json
import secrets

from fastapi import APIRouter, Body, Depends, HTTPException, Request

from ..broker.adapter import BrokerUnavailable
from ..export import clean as cl
from ..security import CurrentUser, audit, get_setting, require_admin, require_viewer

router = APIRouter(prefix="/v1/integrations/clean-stream", tags=["clean-stream"])


async def subscribers(request: Request) -> list[dict]:
    """Кой е абониран за чистия поток (от брокера); при недостъпен брокер — празно."""
    try:
        subs = await request.app.state.adapter.subscriptions(limit=500)
    except Exception:
        return []
    out: dict[str, dict] = {}
    for s in subs:
        if cl.is_clean_sub(str(s.get("topic", ""))):
            cid = s.get("clientid") or "?"
            out[cid] = {"clientid": cid, "topic": s.get("topic")}
    return sorted(out.values(), key=lambda x: x["clientid"])


@router.get("")
async def status(request: Request, user: CurrentUser = Depends(require_viewer)):
    st = request.app.state.clean_stream.stats()
    return {"data": {**st, "subscribers": await subscribers(request), "user": cl.MQTT_USER,
                     "acl": cl.acl_rules()}}


@router.put("")
async def configure(request: Request, body: dict = Body(...), user: CurrentUser = Depends(require_admin)):
    try:
        cfg = cl.sanitize({**request.app.state.clean_stream.cfg, **body})
    except ValueError as e:
        raise HTTPException(status_code=422, detail=f"невалидно поле: {e}")
    pool = request.app.state.pool
    await pool.execute("INSERT INTO settings (key, value) VALUES ('clean_stream', $1::jsonb)"
                       " ON CONFLICT (key) DO UPDATE SET value = $1::jsonb", json.dumps(cfg))
    request.app.state.clean_stream.configure(cfg)
    await audit(pool, user, "integration.clean_stream", "settings", "clean_stream", cfg)
    return {"data": request.app.state.clean_stream.stats()}


@router.post("/credential", status_code=201)
async def credential(request: Request, user: CurrentUser = Depends(require_admin)):
    """MQTT потребител `clean` само за четене на mg/clean/#. Паролата се показва веднъж."""
    password = secrets.token_urlsafe(16)
    adapter = request.app.state.adapter
    try:
        await adapter.delete_mqtt_user(cl.MQTT_USER)
        await adapter.create_mqtt_user(cl.MQTT_USER, password)
        await adapter.drop_acl_rules(cl.MQTT_USER)
        await adapter.set_acl_rule_list(cl.MQTT_USER, cl.acl_rules())
    except BrokerUnavailable as exc:
        raise HTTPException(status_code=503, detail=f"broker_unavailable: {exc}")
    pool = request.app.state.pool
    await pool.execute("INSERT INTO mqtt_credentials (username, allowed_topics) VALUES ($1, $2::jsonb)"
                       " ON CONFLICT (username) DO UPDATE SET allowed_topics = $2::jsonb",
                       cl.MQTT_USER, json.dumps([cl.PREFIX + "#"]))
    await audit(pool, user, "integration.clean_stream_credential", "mqtt_user", cl.MQTT_USER, {})
    return {"data": {"username": cl.MQTT_USER, "password": password, "host": "emqx", "port": 1883,
                     "topic": cl.PREFIX + "#"}}
