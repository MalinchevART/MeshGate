import json
import re
import secrets

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from ..broker.adapter import BrokerUnavailable
from ..config import settings
from ..security import CurrentUser, audit, require_admin, require_operator, require_viewer

router = APIRouter(prefix="/v1/broker", tags=["broker"])


@router.get("/status")
async def broker_status(request: Request, user: CurrentUser = Depends(require_viewer)):
    try:
        return {"data": await request.app.state.adapter.status()}
    except BrokerUnavailable as exc:
        raise HTTPException(status_code=503, detail=f"broker_unavailable: {exc}")


@router.get("/clients")
async def clients(request: Request, user: CurrentUser = Depends(require_viewer)):
    rows = await request.app.state.adapter.clients()
    return {
        "data": [
            {
                "client_id": c.get("clientid"),
                "username": c.get("username"),
                "ip": c.get("ip_address"),
                "connected": c.get("connected"),
                "connected_at": c.get("connected_at"),
                "subscriptions_count": c.get("subscriptions_cnt"),
            }
            for c in rows
        ]
    }


@router.get("/subscriptions")
async def subscriptions(request: Request, user: CurrentUser = Depends(require_viewer)):
    rows = await request.app.state.adapter.subscriptions()
    return {
        "data": [
            {
                "client_id": s.get("clientid"),
                "topic": s.get("topic"),
                "qos": s.get("qos"),
            }
            for s in rows
        ]
    }


@router.delete("/clients/{client_id}")
async def kick_client(
    client_id: str, request: Request, user: CurrentUser = Depends(require_operator)
):
    if client_id.startswith(("meshgate-", "mg-testnet-")):
        raise HTTPException(status_code=422, detail="това е собствена връзка на MeshGate — не се прекъсва оттук")
    await request.app.state.adapter.kick_client(client_id)
    await audit(request.app.state.pool, user, "broker.kick_client", "client", client_id)
    return {"data": {"ok": True}}


class TestPublishIn(BaseModel):
    topic: str
    payload: str
    qos: int = 0


@router.post("/test-publish")
async def test_publish(
    body: TestPublishIn, request: Request, user: CurrentUser = Depends(require_operator)
):
    # Ф4 downlink firewall: и тестовото публикуване не може към радиото без egress allow
    from ..policy.downlink import downlink_violation, egress_violation, service_violation
    msg = service_violation(body.topic) or downlink_violation(body.topic) or egress_violation(
        request.app.state.policy.rules, body.topic)
    if msg:
        await audit(request.app.state.pool, user, "egress.denied", "topic", body.topic,
                    {"where": "broker_test_publish"})
        raise HTTPException(status_code=422, detail=msg)
    await request.app.state.adapter.publish(body.topic, body.payload, body.qos)
    await audit(
        request.app.state.pool,
        user,
        "broker.test_publish",
        "topic",
        body.topic,
        {"qos": body.qos, "size": len(body.payload)},
    )
    return {"data": {"ok": True}}


class CredentialIn(BaseModel):
    username: str
    topics: list[str]
    kind: str = "client"        # ФZ: client | ha | iot (suite и gateway имат свои пътища)


PRODUCT_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,30}$")


class SuiteCredentialIn(BaseModel):
    product: str


def suite_acl_rules(product: str) -> list[dict]:
    """Шаблон „suite-product“: пише само nm/<product>/#, чете nm/#; нищо друго."""
    return [
        {"permission": "allow", "action": "publish", "topic": f"nm/{product}/#"},
        {"permission": "allow", "action": "subscribe", "topic": "nm/#"},
        {"permission": "deny", "action": "all", "topic": "#"},
    ]


@router.post("/credentials/suite", status_code=201)
async def create_suite_credential(
    body: SuiteCredentialIn, request: Request, user: CurrentUser = Depends(require_admin)
):
    """Креденшъл за продукт от комплекта (N&M Control Center, NetSight, NVR…):
    потребител `nm-<product>`; трафикът му е зона `internal`."""
    product = body.product.strip().lower()
    if not PRODUCT_RE.match(product) or product == "meshgate":
        raise HTTPException(422, "product: 2–31 знака a-z 0-9 -, различен от „meshgate“")
    username = f"nm-{product}"
    pool = request.app.state.pool
    if await pool.fetchval("SELECT 1 FROM mqtt_credentials WHERE username = $1", username):
        raise HTTPException(409, "такъв suite креденшъл вече има")
    password = secrets.token_urlsafe(16)
    adapter = request.app.state.adapter
    rules = suite_acl_rules(product)
    try:
        await adapter.create_mqtt_user(username, password)
        await adapter.set_acl_rule_list(username, rules)
    except BrokerUnavailable as exc:
        raise HTTPException(status_code=503, detail=f"broker_unavailable: {exc}")
    row = await pool.fetchrow(
        "INSERT INTO mqtt_credentials (username, allowed_topics, kind, product)"
        " VALUES ($1, $2::jsonb, 'suite', $3) RETURNING id",
        username, __import__("json").dumps([f"nm/{product}/#"]), product)
    zr = getattr(request.app.state, "zones", None)
    if zr is not None:
        await zr.reload()
    await audit(pool, user, "broker.suite_credential_create", "mqtt_user", username, {"product": product})
    return {"data": {"id": str(row["id"]), "username": username, "password": password,
                     "publish": f"nm/{product}/#", "subscribe": "nm/#", "zone": "internal"}}


@router.get("/credentials")
async def list_credentials(request: Request, user: CurrentUser = Depends(require_admin)):
    rows = await request.app.state.pool.fetch(
        "SELECT id, username, allowed_topics, kind, product, created_at FROM mqtt_credentials"
        " ORDER BY created_at DESC"
    )
    return {
        "data": [
            {
                "id": str(r["id"]),
                "username": r["username"],
                # jsonb идва като текст от asyncpg — екранът очаква списък (Метро → Брокер падаше)
                "allowed_topics": json.loads(r["allowed_topics"]) if isinstance(r["allowed_topics"], str)
                else (r["allowed_topics"] or []),
                "kind": r["kind"],
                "product": r["product"],
                "created_at": r["created_at"].isoformat(),
            }
            for r in rows
        ]
    }


USER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.@-]{1,62}$")


def credential_error(username: str, topics: list[str], service_user: str, testnet: bool = False) -> str | None:
    """Преди да се пипне EMQX: създаване със заето име би сменило паролата и правата на съществуващия.
    testnet=True идва само от тестовата мрежа в самия api — „tst-…“ са нейните акаунти."""
    if not USER_RE.match(username or ""):
        return "username: 2–63 знака — латински букви, цифри, точка, тире, долна черта; започва с буква или цифра"
    low = username.lower()
    if low == service_user.lower() or low.startswith(("meshgate", "nm-") if testnet else ("meshgate", "nm-", "tst-")):
        return "username: името е запазено за MeshGate (meshgate…, nm-…, tst-…)"
    if not topics or len(topics) > 50:
        return "topics: между 1 и 50 теми"
    for t in topics:
        lv = t.split("/")
        if (not t or len(t) > 256 or t.startswith("$") or "\x00" in t or any(ch.isspace() for ch in t)
                or any(("#" in x and (x != "#" or i != len(lv) - 1)) or ("+" in x and x != "+") for i, x in enumerate(lv))):
            return f"topics: „{t[:60]}“ не е правилна MQTT тема (+ е цяло ниво, # е само накрая)"
    return None


@router.post("/credentials", status_code=201)
async def create_credential(
    body: CredentialIn, request: Request, user: CurrentUser = Depends(require_admin)
):
    return await make_credential(body, request, user)


async def make_credential(body: CredentialIn, request, user: CurrentUser, testnet: bool = False) -> dict:
    if body.kind not in ("client", "ha", "iot"):
        raise HTTPException(422, "kind: client, ha или iot (suite — през /credentials/suite)")
    body.username = body.username.strip()
    body.topics = [t.strip() for t in body.topics if t.strip()]
    err = credential_error(body.username, body.topics, settings().emqx_ingest_user, testnet)
    if err:
        raise HTTPException(422, err)
    if await request.app.state.pool.fetchval("SELECT 1 FROM mqtt_credentials WHERE lower(username) = lower($1)", body.username):
        raise HTTPException(409, "conflict: има MQTT потребител с това име")
    password = secrets.token_urlsafe(16)
    adapter = request.app.state.adapter
    try:
        await adapter.create_mqtt_user(body.username, password)
        await adapter.set_acl_rules(body.username, body.topics, action="all")
    except BrokerUnavailable as exc:
        raise HTTPException(status_code=503, detail=f"broker_unavailable: {exc}")
    pool = request.app.state.pool
    row = await pool.fetchrow(
        "INSERT INTO mqtt_credentials (username, allowed_topics, kind) VALUES ($1, $2::jsonb, $3)"
        " RETURNING id",
        body.username,
        __import__("json").dumps(body.topics),
        body.kind,
    )
    zr = getattr(request.app.state, "zones", None)
    if zr is not None:
        await zr.reload()
    await audit(
        pool,
        user,
        "broker.credential_create",
        "mqtt_user",
        body.username,
        {"topics": body.topics},
    )
    return {"data": {"id": str(row["id"]), "username": body.username, "password": password}}


@router.delete("/credentials/{cred_id}")
async def delete_credential(
    cred_id: str, request: Request, user: CurrentUser = Depends(require_admin)
):
    pool = request.app.state.pool
    row = await pool.fetchrow(
        "DELETE FROM mqtt_credentials WHERE id = $1 RETURNING username", cred_id
    )
    if not row:
        raise HTTPException(status_code=404, detail="not_found")
    adapter = request.app.state.adapter
    try:
        await adapter.drop_acl_rules(row["username"])
    except BrokerUnavailable:
        pass
    try:
        await adapter.delete_mqtt_user(row["username"])
    except BrokerUnavailable as exc:
        raise HTTPException(status_code=503, detail=f"broker_unavailable: {exc}")
    # отворената връзка на изтрития акаунт се прекъсва веднага, не при следващото закачане
    try:
        from .netadmin import kick_user
        await kick_user(adapter, row["username"])
    except Exception:      # noqa: BLE001 — потребителят вече го няма; връзката пада при първата проверка
        pass
    zr = getattr(request.app.state, "zones", None)
    if zr is not None:
        await zr.reload()
    await audit(pool, user, "broker.credential_delete", "mqtt_user", row["username"])
    return {"data": {"ok": True}}
