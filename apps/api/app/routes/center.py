"""N&M Control Center API (ADR-012).

Потребителски част (сесията на MeshGate, същия origin):
  GET  /v1/center/overview                — продукти, здраве, версии, връзки, аларми, последни събития
  GET  /v1/center/services                — регистърът (без токени)
  POST /v1/center/services                — „Свържи“ външна инстанция (url + токен, проверка на здравето)
  DELETE /v1/center/services/{id}         — забрави свързана/открита инстанция
  GET|POST|DELETE /v1/center/control      — свързаният N&M Control (IP/DNS + порт); POST /control/check само търси
  POST /v1/center/services/{ref}/deploy|stop|restart|pull — заявка към deployer-а (admin, одит)
  GET  /v1/center/jobs, POST /v1/center/jobs/{id}/cancel
  GET  /v1/center/events?product=&severity=&hours=&limit=

Deployer част (/v1/center/deployer/*, заглавие X-Center-Deployer-Token):
  heartbeat, claim (взима най-старата queued заявка), jobs/{id} (progress/succeed/fail).
API-то никога не пуска Docker команди — само записва заявки (виж center/jobs.py)."""

from __future__ import annotations

import hmac
import json
import time
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field

from ..center import control as NC
from ..center import jobs as J
from ..center.registry import CATALOG, CATALOG_BY_KEY, INSTANCE_RE, PRODUCT_RE, aggregate, suite_health
from ..center.service import _api_base, probe_http
from ..channels.secrets import encrypt
from ..config import settings
from ..security import CurrentUser, audit, require_admin, require_viewer

router = APIRouter(prefix="/v1/center", tags=["center"])
deployer_router = APIRouter(prefix="/v1/center/deployer", tags=["center-deployer"])

SEV_RANK = {"info": 0, "warn": 1, "critical": 2}
SERVICE_COLS = ("id, product, instance, version, ui_url, api_url, status, health, reason, last_seen,"
                " deploy_mode, source, token_enc IS NOT NULL AS has_token, meta, created_at, updated_at")


def _iso(v):
    return v.isoformat() if isinstance(v, datetime) else v


def _svc(r) -> dict:
    d = dict(r)
    d["id"] = str(d["id"])
    meta = d.get("meta")
    d["meta"] = json.loads(meta) if isinstance(meta, str) else (meta or {})
    for k in ("last_seen", "created_at", "updated_at"):
        d[k] = _iso(d.get(k))
    return d


def _job(r) -> dict:
    d = dict(r)
    d["id"] = str(d["id"])
    p = d.get("progress")
    d["progress"] = json.loads(p) if isinstance(p, str) else (p or [])
    for k in ("created_at", "started_at", "finished_at"):
        d[k] = _iso(d.get(k))
    return d


def _event(r) -> dict:
    d = dict(r)
    d["id"] = str(d["id"])
    for k in ("subject", "data", "links"):
        v = d.get(k)
        d[k] = json.loads(v) if isinstance(v, str) else v
    for k in ("ts", "received_at"):
        d[k] = _iso(d.get(k))
    return d


def _center(request: Request):
    c = getattr(request.app.state, "center", None)
    if c is None:
        raise HTTPException(503, "center_unavailable")
    return c


# ------------------------------------------------------------------------------- преглед

@router.get("/overview")
async def overview(request: Request, user: CurrentUser = Depends(require_viewer)):
    pool = request.app.state.pool
    center = _center(request)
    rows = [_svc(r) for r in await pool.fetch(f"SELECT {SERVICE_COLS} FROM center_services ORDER BY product, instance")]
    by_product: dict[str, list[dict]] = {}
    for s in rows:
        by_product.setdefault(s["product"], []).append(s)
    alarms = {r["product"]: r["n"] for r in await pool.fetch(
        "SELECT product, count(*) AS n FROM center_events WHERE severity IN ('warn','critical')"
        " AND ts > now() - interval '24 hours' GROUP BY product")}
    try:
        crit_open = await pool.fetchval("SELECT count(*) FROM critical_events WHERE status = 'open'")
    except Exception:
        crit_open = 0
    last = {}
    for r in await pool.fetch(
            "SELECT DISTINCT ON (product) product, ts, kind, severity, title FROM center_events"
            " WHERE ts > now() - interval '30 days' ORDER BY product, ts DESC"):
        last[r["product"]] = {"ts": _iso(r["ts"]), "kind": r["kind"], "severity": r["severity"], "title": r["title"]}
    active_jobs = {r["product"]: _job(r) for r in await pool.fetch(
        "SELECT DISTINCT ON (product) * FROM center_jobs ORDER BY product, created_at DESC")}

    deployer_alive = center.deployer_alive()
    products = []
    healths = {}
    keys = [p.key for p in CATALOG] + sorted(k for k in by_product if k not in CATALOG_BY_KEY)
    for key in keys:
        p = CATALOG_BY_KEY.get(key)
        inst = by_product.get(key, [])
        h = aggregate(p, inst)
        healths[key] = h
        first = next((s for s in inst if s["status"] in ("online", "degraded")), inst[0] if inst else None)
        n_alarms = alarms.get(key, 0) + (crit_open if key == "meshgate" else 0)
        actions = []
        if first and (first.get("ui_url") or (p and p.ui_path)):
            actions.append("open")
        if key in J.WHITELIST:
            actions += ["stop", "restart"] if h.status in ("up", "degraded") else ["deploy"]
        if p is None or p.kind in ("external",) or (p.kind == "managed" and key not in J.WHITELIST):
            actions.append("connect")
        if any(s["source"] in ("connect", "mqtt") for s in inst) and key not in ("meshgate",):
            actions.append("disconnect")
        products.append({
            "key": key, "name": p.name if p else key, "role": p.role if p else "открит по MQTT",
            "kind": p.kind if p else "discovered", "note": p.note if p else None,
            "deployable": key in J.WHITELIST,
            "status": h.status, "reasons": h.reasons,
            "version": first.get("version") if first else None,
            # вградените се отварят по относителен път (работи и от друг компютър);
            # външните — по обявения/свързания си адрес
            "links": {"ui": (p.ui_path if p and p.kind in ("self", "managed") else None)
                      or (first or {}).get("ui_url"),
                      "api": (first or {}).get("api_url")},
            "instances": inst, "open_alarms": n_alarms, "last_event": last.get(key),
            "last_job": active_jobs.get(key), "actions": actions,
        })
    events = [_event(r) for r in await pool.fetch(
        "SELECT * FROM center_events ORDER BY ts DESC LIMIT 15")]
    return {"data": {
        "suite": {"status": suite_health(healths), "name": "N&M Control Center"},
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "deployer": {"alive": deployer_alive, "configured": bool(settings().center_deployer_token),
                     "info": center.deployer_info},
        "bus": center.stats(),
        "products": products, "last_events": events,
    }}


@router.get("/services")
async def list_services(request: Request, user: CurrentUser = Depends(require_viewer)):
    rows = await request.app.state.pool.fetch(f"SELECT {SERVICE_COLS} FROM center_services ORDER BY product, instance")
    return {"data": [_svc(r) for r in rows]}


class ConnectIn(BaseModel):
    product: str = Field(min_length=2, max_length=31)
    url: str = Field(min_length=8, max_length=300)
    # отива в заглавие Authorization: само видими ASCII знаци
    token: str | None = Field(default=None, max_length=500, pattern=r"^[\x21-\x7e]*$")
    instance: str = Field(default="main", max_length=48)
    ui_url: str | None = Field(default=None, max_length=300)


@router.post("/services", status_code=201)
async def connect_service(body: ConnectIn, request: Request, user: CurrentUser = Depends(require_admin)):
    """„Свържи“: външно инсталирана инстанция (MeshControl, NetSight, …). Здравето се
    проверява ВЕДНАГА с подадения токен; при неуспех нищо не се записва (422)."""
    product = body.product.strip().lower()
    if not PRODUCT_RE.match(product) or product in ("meshgate", NC.PRODUCT):
        raise HTTPException(422, "product: 2–31 знака a-z 0-9 -, различен от „meshgate“ и „control-center“")
    if not INSTANCE_RE.match(body.instance):
        raise HTTPException(422, "instance: A-Z a-z 0-9 _ -")
    url = body.url.strip().rstrip("/")
    if not url.startswith(("http://", "https://")):
        raise HTTPException(422, "url трябва да е http(s)://…")
    ui = (body.ui_url or "").strip() or url + "/"
    if not ui.startswith(("http://", "https://")):
        raise HTTPException(422, "ui_url трябва да е http(s)://…")
    p = CATALOG_BY_KEY.get(product)
    if p is not None and p.kind == "planned":
        raise HTTPException(422, f"{p.name} е „по-нататък“ — още няма адаптер")
    health_path = p.health_path if p else "/api/health"
    res = await probe_http(_api_base(url), health_path, body.token or None, timeout=5.0)
    if res["status"] == "offline":
        raise HTTPException(422, f"health_failed: {_api_base(url)}{health_path} — {res['reason']}")
    token_enc = encrypt({"token": body.token}) if body.token else None
    pool = request.app.state.pool
    row = await pool.fetchrow(
        "INSERT INTO center_services (product, instance, version, ui_url, api_url, status, health, reason,"
        " last_seen, deploy_mode, source, token_enc)"
        " VALUES ($1,$2,$3,$4,$5,$6,$7,$8, now(), 'external', 'connect', $9)"
        " ON CONFLICT (product, instance) DO UPDATE SET version=COALESCE(EXCLUDED.version, center_services.version),"
        "  ui_url=EXCLUDED.ui_url, api_url=EXCLUDED.api_url, status=EXCLUDED.status, health=EXCLUDED.health,"
        "  reason=EXCLUDED.reason, last_seen=now(), deploy_mode='external', source='connect',"
        "  token_enc=EXCLUDED.token_enc, updated_at=now()"
        f" RETURNING {SERVICE_COLS}",
        product, body.instance, res.get("version"), ui, url, res["status"], res["health"], res["reason"], token_enc)
    await audit(pool, user, "center.connect", "center_service", str(row["id"]),
                {"product": product, "instance": body.instance, "url": url, "token": bool(body.token)})
    return {"data": _svc(row)}


@router.delete("/services/{sid}")
async def disconnect_service(sid: uuid.UUID, request: Request, user: CurrentUser = Depends(require_admin)):
    pool = request.app.state.pool
    row = await pool.fetchrow("SELECT product, instance, source FROM center_services WHERE id=$1", sid)
    if row is None:
        raise HTTPException(404, "not_found")
    if row["source"] not in ("connect", "mqtt"):
        raise HTTPException(409, "вграденият компонент не може да се „забрави“")
    await pool.execute("DELETE FROM center_services WHERE id=$1", sid)
    await audit(pool, user, "center.disconnect", "center_service", str(sid),
                {"product": row["product"], "instance": row["instance"]})
    return {"data": {"deleted": str(sid)}}


# ------------------------------------------------------------------------------- N&M Control

class ControlIn(BaseModel):
    host: str = Field(min_length=1, max_length=300)
    port: int | None = Field(default=None, ge=1, le=65535)
    tls: bool = False
    any_cert: bool = False               # собствен (самоподписан) сертификат


def _control(r) -> dict | None:
    if r is None:
        return None
    d = _svc(r)
    m = d["meta"]
    return {"id": d["id"], "host": m.get("host"), "port": m.get("port"), "tls": bool(m.get("tls")),
            "any_cert": bool(m.get("any_cert")), "ui_url": d["ui_url"], "online": d["status"] == "online",
            "code": "ok" if d["status"] == "online" else d["reason"] or "unreachable",
            "last_seen": d["last_seen"], "checked_at": d["updated_at"], "since": m.get("since")}


async def _control_row(pool):
    return await pool.fetchrow(f"SELECT {SERVICE_COLS} FROM center_services"
                               " WHERE product=$1 AND source='connect' ORDER BY instance LIMIT 1", NC.PRODUCT)


async def _control_find(body: ControlIn) -> tuple[NC.Address | None, dict]:
    try:
        a = NC.parse_address(body.host, body.port, body.tls)
    except NC.AddressError as exc:
        return None, {"ok": False, "code": str(exc), "ui_url": None, "title": None, "ms": None}
    return a, await NC.find(a, body.any_cert and a.tls)


def _found(a: NC.Address | None, f: dict) -> dict:
    return {"found": f, "address": {"host": a.host, "port": a.port, "tls": a.tls} if a else None}


@router.get("/control")
async def get_control(request: Request, user: CurrentUser = Depends(require_viewer)):
    return {"data": {"control": _control(await _control_row(request.app.state.pool))}}


@router.post("/control/check")
async def check_control(body: ControlIn, user: CurrentUser = Depends(require_admin)):
    """„Провери“: само търси, нищо не записва."""
    return {"data": _found(*await _control_find(body))}


@router.post("/control")
async def connect_control(body: ControlIn, request: Request, user: CurrentUser = Depends(require_admin)):
    """„Свържи“: записва се само намерен N&M Control. Ненамерен не е грешка на заявката → 200 с found.ok=false."""
    a, f = await _control_find(body)
    pool = request.app.state.pool
    if a is None or not f["ok"]:
        return {"data": {**_found(a, f), "control": _control(await _control_row(pool))}}
    meta = {"host": a.host, "port": a.port, "tls": a.tls, "any_cert": body.any_cert and a.tls,
            "since": datetime.now(timezone.utc).isoformat()}
    row = await pool.fetchrow(
        "INSERT INTO center_services (product, instance, ui_url, api_url, status, health, last_seen, deploy_mode,"
        " source, meta) VALUES ($1,$2,$3,$4,'online','ok', now(), 'external', 'connect', $5::jsonb)"
        " ON CONFLICT (product, instance) DO UPDATE SET ui_url=EXCLUDED.ui_url, api_url=EXCLUDED.api_url,"
        "  status='online', health='ok', reason=NULL, last_seen=now(), deploy_mode='external', source='connect',"
        "  meta=EXCLUDED.meta, updated_at=now()"
        f" RETURNING {SERVICE_COLS}",
        NC.PRODUCT, NC.INSTANCE, f["ui_url"], a.url(), json.dumps(meta))
    await audit(pool, user, "center.connect", "center_service", str(row["id"]), {"product": NC.PRODUCT, "url": a.url()})
    return {"data": {**_found(a, f), "control": _control(row)}}


@router.post("/control/refresh")
async def refresh_control(request: Request, user: CurrentUser = Depends(require_viewer)):
    """„Провери сега“ на вече свързания."""
    pool = request.app.state.pool
    row = await _control_row(pool)
    if row is None:
        raise HTTPException(404, "not_found")
    await _center(request).probe_control(row)
    return {"data": {"control": _control(await _control_row(pool))}}


@router.delete("/control")
async def disconnect_control(request: Request, user: CurrentUser = Depends(require_admin)):
    pool = request.app.state.pool
    row = await pool.fetchrow("DELETE FROM center_services WHERE product=$1 AND source='connect' RETURNING id", NC.PRODUCT)
    if row is None:
        raise HTTPException(404, "not_found")
    await audit(pool, user, "center.disconnect", "center_service", str(row["id"]), {"product": NC.PRODUCT})
    return {"data": {"control": None}}


# ------------------------------------------------------------------------------- заявки

async def _resolve_product(pool, ref: str) -> str:
    try:
        sid = uuid.UUID(ref)
    except ValueError:
        if PRODUCT_RE.match(ref):
            return ref
        raise HTTPException(404, "not_found")
    p = await pool.fetchval("SELECT product FROM center_services WHERE id=$1", sid)
    if p is None:
        raise HTTPException(404, "not_found")
    return p


@router.post("/services/{ref}/{action}", status_code=202)
async def service_action(ref: str, action: str, request: Request, user: CurrentUser = Depends(require_admin)):
    if action not in J.API_ACTIONS:
        raise HTTPException(404, "not_found")
    pool = request.app.state.pool
    center = _center(request)
    product = await _resolve_product(pool, ref)
    dact = J.API_ACTIONS[action]
    try:
        J.check(product, dact)
    except J.JobError as exc:
        hint = ""
        if product in CATALOG_BY_KEY and CATALOG_BY_KEY[product].kind == "external":
            hint = " — инсталиран отделно: използвай „Свържи“"
        raise HTTPException(422, f"not_deployable: {exc}{hint}")
    busy = await pool.fetchval(
        "SELECT id FROM center_jobs WHERE product=$1 AND state IN ('queued','running') LIMIT 1", product)
    if busy:
        raise HTTPException(409, f"job_in_progress: {busy}")
    alive = center.deployer_alive() and bool(settings().center_deployer_token)
    state = "queued" if alive else J.transition("queued", "no_deployer")
    manual = None if alive else J.manual_command(product, dact)
    row = await pool.fetchrow(
        "INSERT INTO center_jobs (product, action, state, requested_by, manual_cmd, finished_at, error)"
        " VALUES ($1,$2,$3,$4,$5, CASE WHEN $3='manual' THEN now() END,"
        "         CASE WHEN $3='manual' THEN 'center-deployer не работи (профил center)' END) RETURNING *",
        product, dact, state, user.username, manual)
    await audit(pool, user, f"center.{action}", "center_job", str(row["id"]),
                {"product": product, "action": dact, "state": state})
    return {"data": _job(row)}


@router.get("/jobs")
async def list_jobs(request: Request, limit: int = 50, user: CurrentUser = Depends(require_viewer)):
    rows = await request.app.state.pool.fetch(
        "SELECT * FROM center_jobs ORDER BY created_at DESC LIMIT $1", max(1, min(limit, 200)))
    return {"data": [_job(r) for r in rows]}


@router.post("/jobs/{jid}/cancel")
async def cancel_job(jid: uuid.UUID, request: Request, user: CurrentUser = Depends(require_admin)):
    pool = request.app.state.pool
    row = await pool.fetchrow("SELECT state FROM center_jobs WHERE id=$1", jid)
    if row is None:
        raise HTTPException(404, "not_found")
    try:
        nxt = J.transition(row["state"], "cancel")
    except J.JobError as exc:
        raise HTTPException(409, str(exc))
    r = await pool.fetchrow("UPDATE center_jobs SET state=$2, finished_at=now() WHERE id=$1 RETURNING *", jid, nxt)
    await audit(pool, user, "center.job_cancel", "center_job", str(jid), {})
    return {"data": _job(r)}


# ------------------------------------------------------------------------------- времева линия

@router.get("/events")
async def list_events(request: Request, product: str | None = None, severity: str | None = None,
                      hours: float = 24, limit: int = 200, user: CurrentUser = Depends(require_viewer)):
    if severity is not None and severity not in SEV_RANK:
        raise HTTPException(422, "severity: info|warn|critical (минимална)")
    if product is not None and not PRODUCT_RE.match(product):
        raise HTTPException(422, "product")
    hours = max(0.1, min(hours, 24 * 30))
    sevs = [s for s, r in SEV_RANK.items() if r >= SEV_RANK.get(severity or "info", 0)]
    rows = await request.app.state.pool.fetch(
        "SELECT * FROM center_events WHERE ts > now() - make_interval(secs => $1)"
        " AND severity = ANY($2::text[]) AND ($3::text IS NULL OR product = $3)"
        " ORDER BY ts DESC LIMIT $4",
        hours * 3600, sevs, product, max(1, min(limit, 1000)))
    return {"data": [_event(r) for r in rows]}


# ------------------------------------------------------------------------------- deployer

def _deployer_auth(token: str | None) -> None:
    expected = settings().center_deployer_token
    if not expected:
        raise HTTPException(503, "deployer_disabled: CENTER_DEPLOYER_TOKEN не е зададен")
    if not token or not hmac.compare_digest(token.encode(), expected.encode()):
        raise HTTPException(401, "unauthorized")


class HeartbeatIn(BaseModel):
    version: str | None = Field(default=None, max_length=32)
    whitelist: dict | None = None


@deployer_router.post("/heartbeat")
async def deployer_heartbeat(body: HeartbeatIn, request: Request,
                             x_center_deployer_token: str | None = Header(default=None)):
    _deployer_auth(x_center_deployer_token)
    c = _center(request)
    c.deployer_seen = time.monotonic()
    c.deployer_info = {"version": body.version, "whitelist": body.whitelist,
                       "seen_at": datetime.now(timezone.utc).isoformat()}
    return {"data": {"ok": True}}


@deployer_router.post("/claim")
async def deployer_claim(request: Request, x_center_deployer_token: str | None = Header(default=None)):
    """Взима най-старата queued заявка (FOR UPDATE SKIP LOCKED) → running."""
    _deployer_auth(x_center_deployer_token)
    c = _center(request)
    c.deployer_seen = time.monotonic()
    row = await request.app.state.pool.fetchrow(
        "UPDATE center_jobs SET state='running', started_at=now() WHERE id = ("
        " SELECT id FROM center_jobs WHERE state='queued' ORDER BY created_at LIMIT 1 FOR UPDATE SKIP LOCKED)"
        " RETURNING id, product, action")
    if row is None:
        return {"data": {"job": None}}
    # бял списък и тук — deployer-ът го проверява пак, независимо
    try:
        args = J.compose_args(row["product"], row["action"])
    except J.JobError as exc:
        await request.app.state.pool.execute(
            "UPDATE center_jobs SET state='failed', error=$2, finished_at=now() WHERE id=$1", row["id"], str(exc))
        return {"data": {"job": None}}
    return {"data": {"job": {"id": str(row["id"]), "product": row["product"], "action": row["action"],
                             "compose_args": args}}}


class JobUpdateIn(BaseModel):
    event: str            # progress | succeed | fail
    line: str | None = Field(default=None, max_length=2000)
    error: str | None = Field(default=None, max_length=2000)


@deployer_router.post("/jobs/{jid}")
async def deployer_job_update(jid: uuid.UUID, body: JobUpdateIn, request: Request,
                              x_center_deployer_token: str | None = Header(default=None)):
    _deployer_auth(x_center_deployer_token)
    pool = request.app.state.pool
    c = _center(request)
    c.deployer_seen = time.monotonic()
    row = await pool.fetchrow("SELECT state, product, action FROM center_jobs WHERE id=$1", jid)
    if row is None:
        raise HTTPException(404, "not_found")
    if body.event not in ("progress", "succeed", "fail"):
        raise HTTPException(422, "event: progress|succeed|fail")
    try:
        nxt = J.transition(row["state"], body.event)
    except J.JobError as exc:
        raise HTTPException(409, str(exc))
    line = [{"ts": datetime.now(timezone.utc).isoformat(), "line": body.line[:500]}] if body.line else []
    r = await pool.fetchrow(
        "UPDATE center_jobs SET state=$2,"
        " progress = (CASE WHEN jsonb_array_length(progress) >= 200 THEN progress - 0 ELSE progress END) || $3::jsonb,"
        " error = COALESCE($4, error),"
        " finished_at = CASE WHEN $2 IN ('succeeded','failed') THEN now() ELSE finished_at END"
        " WHERE id=$1 RETURNING *", jid, nxt, json.dumps(line, ensure_ascii=False), body.error)
    if nxt in ("succeeded", "failed"):
        # в общата времева линия (продукт „center“)
        await pool.execute(
            "INSERT INTO center_events (id, ts, product, instance, kind, severity, title, data)"
            " VALUES ($1::uuid, now(), 'center', 'main', $2, $3, $4, $5::jsonb)",
            str(uuid.uuid4()), f"deploy.{nxt}", "info" if nxt == "succeeded" else "warn",
            f"{row['product']}: {row['action']} — {'готово' if nxt == 'succeeded' else 'неуспех'}",
            json.dumps({"job": str(jid), "product": row["product"], "action": row["action"],
                        "error": body.error}, ensure_ascii=False))
        # пробата веднага (не чакаме 30 s) — плочката светва
        try:
            await c.probe_once()
        except Exception:
            pass
    return {"data": _job(r)}
