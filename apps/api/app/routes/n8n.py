"""Ф16a: вграден n8n (ADR-010). n8n е ОПЦИОНАЛЕН компонент (compose профил
`n8n`, изключен по подразбиране) със собствен вход. MeshGate само:
 - показва дали работи (status),
 - подготвя му API токен и MQTT потребител с тесни права.
Ако n8n не работи, нищо друго не се влияе — всичко тук връща честно
"не е достъпен", никога 500."""
import hashlib
import json
import secrets

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from ..readcache import cached_read, drop as drop_cached
from ..integrations import n8n_templates as tpls
from ..broker.adapter import BrokerUnavailable
from ..config import settings
from ..security import CurrentUser, audit, require_admin, require_operator, require_viewer

router = APIRouter(prefix="/v1/integrations/n8n", tags=["n8n"])

N8N_USER = "n8n"
N8N_TOKEN_NAME = "n8n"
DEFAULT_UI_URL = "/n8n/"
# n8n чете събития и mesh трафика, пише САМО в своя namespace mg/n8n/#
N8N_PUBLISH_TOPICS = ["mg/n8n/#"]
N8N_READ_TOPICS = ["mg/events/#", "msh/#"]


def n8n_acl_rules() -> list[dict]:
    """ACL шаблонът на MQTT потребителя `n8n`. Редът е важен: изричен deny на
    publish към msh/# (и mg/events/#) преди разрешенията — n8n никога не
    пише в mesh трафика, дори ако по-късно някой разшири правилата."""
    rules = [
        {"permission": "deny", "action": "publish", "topic": "msh/#"},
        {"permission": "deny", "action": "publish", "topic": "mg/events/#"},
    ]
    rules += [{"permission": "allow", "action": "subscribe", "topic": t} for t in N8N_READ_TOPICS]
    rules += [{"permission": "allow", "action": "publish", "topic": t} for t in N8N_PUBLISH_TOPICS]
    return rules


async def _setting(pool, key: str):
    """None = не е задавано. Грешка в БД не трябва да чупи статуса."""
    try:
        raw = await pool.fetchval("SELECT value FROM settings WHERE key=$1", key)
        return json.loads(raw) if raw is not None else None
    except Exception:
        return None


async def _probe(base: str) -> tuple[bool, str | None]:
    """(reachable, version). С N8N_PATH здравният път зависи от версията —
    пробваме и /healthz, и /n8n/healthz. Версията е от публичния /rest/settings
    (best effort)."""
    reachable = False
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(2.0), verify=False) as c:
            for path in ("/healthz", "/n8n/healthz"):
                try:
                    r = await c.get(base + path)
                except httpx.HTTPError:
                    continue
                if r.status_code == 200:
                    reachable = True
                    break
            if not reachable:
                return False, None
            version = None
            for path in ("/rest/settings", "/n8n/rest/settings"):
                try:
                    r = await c.get(base + path)
                    if r.status_code == 200:
                        d = r.json()
                        d = d.get("data", d) if isinstance(d, dict) else {}
                        version = d.get("versionCli") or None
                        if version:
                            break
                except (httpx.HTTPError, ValueError):
                    continue
            return True, version
    except Exception:
        return False, None


@router.get("/status")
@cached_read("n8n-status", ttl=10, stale=60)
async def n8n_status(request: Request, user: CurrentUser = Depends(require_viewer)):   # само „работи ли“, версия и адрес
    pool = request.app.state.pool
    flag = await _setting(pool, "n8n_enabled")
    url = await _setting(pool, "n8n_url")
    reachable, version = await _probe(settings().n8n_internal_url.rstrip("/"))
    # изрично зададеното печели; иначе "включен" = контейнерът отговаря
    enabled = bool(flag) if isinstance(flag, bool) else reachable
    if not enabled and not reachable:
        state = "disabled"
    elif reachable:
        state = "ok"
    else:
        state = "unreachable"
    return {
        "data": {
            "enabled": enabled,
            "reachable": reachable,
            "version": version,
            "url": url if isinstance(url, str) and url else DEFAULT_UI_URL,
            "state": state,
        }
    }


class N8nSettingsIn(BaseModel):
    enabled: bool | None = None
    url: str | None = None


@router.put("/settings")
async def n8n_settings(body: N8nSettingsIn, request: Request,
                       user: CurrentUser = Depends(require_admin)):
    pool = request.app.state.pool
    if body.url is not None and body.url and not (
        body.url.startswith("/") or body.url.startswith(("http://", "https://"))
    ):
        raise HTTPException(status_code=422, detail="validation_failed: url трябва да е път (/n8n/) или http(s)")
    for key, val in (("n8n_enabled", body.enabled), ("n8n_url", body.url)):
        if val is None:
            continue
        await pool.execute(
            "INSERT INTO settings (key, value) VALUES ($1, $2::jsonb)"
            " ON CONFLICT (key) DO UPDATE SET value = $2::jsonb",
            key, json.dumps(val),
        )
    await audit(pool, user, "integration.n8n_settings", "settings", "n8n",
                {"enabled": body.enabled, "url": body.url})
    drop_cached(request.app, "n8n-status:")
    return await n8n_status(request=request, user=user)


@router.post("/token", status_code=201)
async def n8n_token(request: Request, user: CurrentUser = Depends(require_admin)):
    """Създава (или сменя) Bearer токена "n8n": чете през /v1/integration/*,
    публикува САМО в mg/n8n/#. Старият токен с това име се отменя; новият се
    показва веднъж."""
    pool = request.app.state.pool
    token = "mg_" + secrets.token_urlsafe(32)
    async with pool.acquire() as conn:
        async with conn.transaction():
            await conn.execute("DELETE FROM api_tokens WHERE name=$1", N8N_TOKEN_NAME)
            await conn.execute(
                "INSERT INTO api_tokens (name, token_hash, can_publish, allowed_topics)"
                " VALUES ($1,$2,true,$3::jsonb)",
                N8N_TOKEN_NAME,
                hashlib.sha256(token.encode()).hexdigest(),
                json.dumps(N8N_PUBLISH_TOPICS),
            )
    await audit(pool, user, "integration.n8n_token", "token", N8N_TOKEN_NAME,
                {"topics": N8N_PUBLISH_TOPICS})
    return {"data": {"name": N8N_TOKEN_NAME, "token": token,
                     "publish_topics": N8N_PUBLISH_TOPICS}}


@router.post("/mqtt-credential", status_code=201)
async def n8n_mqtt_credential(request: Request, user: CurrentUser = Depends(require_admin)):
    """MQTT потребител `n8n` с ACL шаблона (четене mg/events/#, msh/#; запис
    само mg/n8n/#). Паролата се показва веднъж; повторно извикване я сменя."""
    password = secrets.token_urlsafe(16)
    adapter = request.app.state.adapter
    try:
        await adapter.delete_mqtt_user(N8N_USER)
        await adapter.create_mqtt_user(N8N_USER, password)
        await adapter.drop_acl_rules(N8N_USER)
        await adapter.set_acl_rule_list(N8N_USER, n8n_acl_rules())
    except BrokerUnavailable as exc:
        raise HTTPException(status_code=503, detail=f"broker_unavailable: {exc}")
    pool = request.app.state.pool
    topics = N8N_READ_TOPICS + N8N_PUBLISH_TOPICS
    await pool.execute(
        "INSERT INTO mqtt_credentials (username, allowed_topics) VALUES ($1, $2::jsonb)"
        " ON CONFLICT (username) DO UPDATE SET allowed_topics = $2::jsonb",
        N8N_USER, json.dumps(topics),
    )
    await audit(pool, user, "integration.n8n_mqtt", "mqtt_user", N8N_USER,
                {"read": N8N_READ_TOPICS, "publish": N8N_PUBLISH_TOPICS})
    return {"data": {"username": N8N_USER, "password": password, "host": "emqx",
                     "port": 1883, "read": N8N_READ_TOPICS, "publish": N8N_PUBLISH_TOPICS}}


# ---------- №22: галерия шаблони ----------
@router.get("/templates")
async def n8n_templates(request: Request, user: CurrentUser = Depends(require_operator)):
    return {"data": {"templates": tpls.public_list(),
                     "setup": {"broker_host": "emqx", "broker_port": 1883, "mqtt_user": N8N_USER,
                               "note": "MQTT креденшъл: потребител n8n (Интеграции → n8n → MQTT потребител). Шаблоните не съдържат тайни."}}}


@router.get("/templates/{tid}/sample")
async def n8n_template_sample(tid: str, request: Request, kind: str | None = None, anomaly_id: int | None = None,
                              user: CurrentUser = Depends(require_operator)):
    t = tpls.get_template(tid)
    if t is None:
        raise HTTPException(status_code=404, detail="not_found: шаблонът не съществува")
    kind = kind or t["default_kind"]
    if kind not in t["kinds"]:
        raise HTTPException(status_code=422, detail="validation_failed: видът не е в шаблона")
    return {"data": await tpls.sample_event(request.app.state.pool, request.app.state.names, kind, anomaly_id)}


@router.get("/templates/{tid}/workflow")
async def n8n_template_workflow(tid: str, kind: str | None = None, user: CurrentUser = Depends(require_operator)):
    t = tpls.get_template(tid)
    if t is None:
        raise HTTPException(status_code=404, detail="not_found: шаблонът не съществува")
    try:
        wf = tpls.build_workflow(t, kind or t["default_kind"])
    except ValueError as e:
        raise HTTPException(status_code=422, detail=f"validation_failed: {e}")
    return {"data": wf}
