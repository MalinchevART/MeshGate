"""Home Assistant интеграция (docs/13 §1): статус, вкл/изкл, тестов сензор."""
import json
import pathlib
import secrets

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from ..broker.adapter import BrokerUnavailable
from ..security import CurrentUser, audit, require_admin, require_viewer

router = APIRouter(prefix="/v1/home-assistant", tags=["home-assistant"])


@router.get("")
async def ha_status(request: Request, user: CurrentUser = Depends(require_viewer)):
    ha = request.app.state.ha
    counts = ha.counters()
    nodes = sorted(ha.entities.items(), key=lambda kv: -len(kv[1]))[:50]
    return {
        "data": {
            **counts, "connected": await ha_connected(request),
            "credential": bool(await request.app.state.pool.fetchval("SELECT 1 FROM mqtt_credentials WHERE username = $1", HA_USER)),
            "node_list": [
                {"node": n, "entities": ents} for n, ents in nodes
            ],
        }
    }


HA_USER = "homeassistant"
# Home Assistant чете устройствата и състоянията; пише само своя статус, спирачката на изхода и собствените си теми
HA_READ = ["homeassistant/#", "meshgate/#", "mg/clean/#"]
HA_WRITE = ["homeassistant/status", "meshgate/gate/+/set", "mg/ha/#"]


def ha_acl_rules() -> list[dict]:
    deny = [{"permission": "deny", "action": "publish", "topic": t} for t in ("msh/#", "mg/stamped/#", "mg/events/#")]
    return deny + [{"permission": "allow", "action": "subscribe", "topic": t} for t in HA_READ] \
        + [{"permission": "allow", "action": "publish", "topic": t} for t in HA_WRITE] + [{"permission": "deny", "action": "all", "topic": "#"}]


async def ha_connected(request: Request) -> bool | None:
    """Слуша ли Home Assistant наистина: в брокера има чужд абонамент за homeassistant/… None = брокерът не отговаря."""
    try:
        subs = await request.app.state.adapter.subscriptions(limit=1000)
    except Exception:
        return None
    return any(str(s.get("topic") or "").startswith("homeassistant/") for s in subs)


@router.post("/credential", status_code=201)
async def ha_credential(request: Request, user: CurrentUser = Depends(require_admin)):
    """MQTT потребител за Home Assistant. Паролата се показва веднъж; ново извикване я сменя."""
    password = secrets.token_urlsafe(16)
    a = request.app.state.adapter
    try:
        await a.delete_mqtt_user(HA_USER)
        await a.create_mqtt_user(HA_USER, password)
        await a.drop_acl_rules(HA_USER)
        await a.set_acl_rule_list(HA_USER, ha_acl_rules())
    except BrokerUnavailable as exc:
        raise HTTPException(status_code=503, detail=f"broker_unavailable: {exc}")
    await request.app.state.pool.execute(
        "INSERT INTO mqtt_credentials (username, allowed_topics) VALUES ($1, $2::jsonb)"
        " ON CONFLICT (username) DO UPDATE SET allowed_topics = $2::jsonb", HA_USER, json.dumps(HA_READ + HA_WRITE))
    await audit(request.app.state.pool, user, "integration.homeassistant_credential", "mqtt_user", HA_USER, {"read": HA_READ, "publish": HA_WRITE})
    host = (request.headers.get("x-forwarded-host") or request.url.hostname or "localhost").split(":")[0]
    return {"data": {"username": HA_USER, "password": password, "host": host, "port": 1883}}


async def _save(pool, **patch) -> None:
    cur = await pool.fetchval("SELECT value FROM settings WHERE key = 'homeassistant'")
    cur = json.loads(cur) if isinstance(cur, str) else (cur or {})
    cur.update(patch)
    await pool.execute(
        "INSERT INTO settings (key, value) VALUES ('homeassistant', $1::jsonb)"
        " ON CONFLICT (key) DO UPDATE SET value = $1::jsonb", json.dumps(cur))


async def _set_enabled(request: Request, enabled: bool, user) -> dict:
    pool = request.app.state.pool
    await _save(pool, enabled=enabled)
    ha = request.app.state.ha
    ha.enabled = enabled
    await audit(pool, user, "integration.homeassistant", "settings",
                f"homeassistant={'on' if enabled else 'off'}")
    # СЪЩИЯ shape като GET статуса — фронтендът сменя състоянието на място
    counts = ha.counters()
    nodes = sorted(ha.entities.items(), key=lambda kv: -len(kv[1]))[:50]
    return {
        "data": {
            **counts,
            "node_list": [{"node": n, "entities": ents} for n, ents in nodes],
        }
    }


@router.post("/enable")
async def ha_enable(request: Request, user: CurrentUser = Depends(require_admin)):
    return await _set_enabled(request, True, user)


@router.post("/disable")
async def ha_disable(request: Request, user: CurrentUser = Depends(require_admin)):
    return await _set_enabled(request, False, user)


@router.post("/test")
async def ha_test(request: Request, user: CurrentUser = Depends(require_admin)):
    """Публикува тестов възел !test1234 — ако HA е закачен, сензорите се
    появяват веднага (батерия 99% + съобщение)."""
    ha = request.app.state.ha
    if ha.ingest is None:
        raise HTTPException(status_code=503, detail="адаптерът още не е свързан с брокера")
    node = await ha.publish_test()
    await audit(request.app.state.pool, user, "integration.homeassistant_test",
                "settings", node)
    return {"data": {"test_node": node}}


# ---------- №21: HA 2.0 — „Какво публикуваме“, настройки, blueprints ----------
BP_DIR = pathlib.Path(__file__).resolve().parent.parent / "integrations" / "ha_blueprints"


@router.get("/published")
async def ha_published(request: Request, user: CurrentUser = Depends(require_viewer)):
    ha = request.app.state.ha
    return {"data": {"enabled": ha.enabled, **ha.published_view()}}


class HaSettings(BaseModel):
    allow_resume: bool


@router.put("/settings")
async def ha_settings(body: HaSettings, request: Request, user: CurrentUser = Depends(require_admin)):
    ha = request.app.state.ha
    await _save(request.app.state.pool, allow_resume=body.allow_resume)
    ha.allow_resume = body.allow_resume
    await audit(request.app.state.pool, user, "integration.homeassistant_settings", "settings",
                f"allow_resume={body.allow_resume}")
    return {"data": {"allow_resume": ha.allow_resume}}


@router.get("/blueprints")
async def ha_blueprints(request: Request, user: CurrentUser = Depends(require_viewer)):
    out = []
    for f in sorted(BP_DIR.glob("*.yaml")):
        txt = f.read_text(encoding="utf-8")
        name = next((ln.split(":", 1)[1].strip() for ln in txt.splitlines() if ln.strip().startswith("name:")), f.stem)
        out.append({"id": f.stem, "name": name, "yaml": txt})
    return {"data": out}
