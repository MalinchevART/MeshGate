import json
import secrets
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from .. import modules, security, ticket as tk
from ..config import settings
from ..prefs import SYSTEM_DEFAULTS, effective_prefs, sanitize_prefs
from ..security import audit, login_rate_limited
from ..ext.auth import token_hash
from ..ext.scopes import normalize_scopes

router = APIRouter(prefix="/v1/auth", tags=["auth"])


GRAFANA_ROLES = {"admin": "Admin", "operator": "Editor", "viewer": "Viewer"}


def forward_headers(username: str, role: str) -> dict[str, str]:
    """Заглавки за Grafana auth proxy: потребител, показвано име, роля (Admin/Editor/Viewer)."""
    return {
        "X-Webauth-User": username,
        "X-Webauth-Name": username,
        "X-Webauth-Role": GRAFANA_ROLES.get(role, "Viewer"),
    }


@router.get("/forward", include_in_schema=False)
async def forward_auth(request: Request, optional: int = 0):
    """ForwardAuth за Traefik (общ вход, Grafana). Само чете сесията, без одит.
    Валидна сесия -> 204 + X-Webauth-*; няма сесия -> 401 (или 204 без заглавки при
    ?optional=1, за да остане формата на Grafana достъпна за мастер админа)."""
    user = await security.current_user(request)
    if not user:
        return Response(status_code=204 if optional else 401)
    return Response(status_code=204, headers=forward_headers(user.username, user.role))


# ---------- №35 (ADR-014): билет за общ вход на комплекта ----------
_SEEN = tk.Seen()
_ISSUED: dict[str, list[float]] = {}


class TicketIn(BaseModel):
    aud: str
    ttl: int = tk.DEFAULT_TTL_S


class TicketVerifyIn(BaseModel):
    ticket: str
    aud: str


@router.post("/ticket")
async def issue_ticket(body: TicketIn, request: Request):
    """Сесия на Гейта → краткотраен билет за друг продукт. Лимит 20/мин на потребител; одит без самия билет."""
    user = await security.current_user(request)
    if not user:
        raise HTTPException(status_code=401, detail="unauthorized")
    now = datetime.now(timezone.utc).timestamp()
    hist = [t for t in _ISSUED.get(user.username, []) if now - t < 60]
    if len(hist) >= 20:
        raise HTTPException(status_code=429, detail="rate_limited")
    _ISSUED[user.username] = hist + [now]
    try:
        token = tk.issue(settings().meshgate_secret_key, user.username, user.role, body.aud, body.ttl)
    except tk.TicketError as e:
        raise HTTPException(status_code=422, detail=f"validation_failed: {e}")
    await audit(request.app.state.pool, user, "auth.ticket.issue", "ticket", body.aud, {"aud": body.aud, "ttl": min(body.ttl, tk.MAX_TTL_S)})
    return {"data": {"ticket": token, "aud": body.aud, "expires_in": max(5, min(body.ttl, tk.MAX_TTL_S))}}


@router.post("/ticket/verify", include_in_schema=False)
async def verify_ticket(body: TicketVerifyIn, request: Request):
    """За приемника (служебно): проверка + еднократност. Удостоверява се с ключа на продукта в X-Product-Key."""
    if body.aud not in tk.AUDIENCES:
        raise HTTPException(status_code=422, detail="validation_failed: непознат продукт")
    master = settings().meshgate_secret_key
    given = request.headers.get("x-product-key", "")
    if not secrets.compare_digest(given.encode(), tk.key_text(master, body.aud).encode()):
        raise HTTPException(status_code=401, detail="unauthorized")
    try:
        p = tk.verify(body.ticket, tk.audience_key(master, body.aud), body.aud, _SEEN)
    except tk.TicketError as e:
        raise HTTPException(status_code=401, detail=f"ticket_invalid: {e}")
    return {"data": {"sub": p["sub"], "role": p["role"], "aud": p["aud"], "exp": p["exp"]}}


@router.get("/ticket/keys")
async def ticket_keys(request: Request):
    """Админ: ключовете на продуктите (за да ги сложи в настройките им). Одитира се."""
    user = await security.current_user(request)
    if not user:
        raise HTTPException(status_code=401, detail="unauthorized")
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="forbidden")
    master = settings().meshgate_secret_key
    await audit(request.app.state.pool, user, "auth.ticket.keys", "ticket", None, {})
    return {"data": {"products": [{"aud": a, "key": tk.key_text(master, a)} for a in tk.AUDIENCES],
                     "ttl_max_s": tk.MAX_TTL_S, "accepting_foreign_tickets": False}}


class LoginIn(BaseModel):
    username: str
    password: str


class ChangePasswordIn(BaseModel):
    old_password: str
    new_password: str = Field(min_length=8, max_length=128)


class PrefsIn(BaseModel):
    language: str | None = None
    palette: str | None = None
    look: str | None = None
    start_page: str | None = None
    text_size: str | None = None
    viz: dict | None = None
    dash: dict | None = None
    pano: dict | None = None
    hub: dict | None = None
    motion: str | None = None
    explain: str | None = None
    notifications: dict | None = None


async def _me_payload(pool, user) -> dict:
    row = await pool.fetchrow(
        "SELECT u.prefs, u.expires_at, u.must_change_password, u.away_from, r.name AS role_name"
        " FROM users u LEFT JOIN roles r ON r.id = COALESCE(u.role_id, u.role) WHERE u.id = $1",
        user.id,
    )
    prefs = row["prefs"] if row else {}
    if isinstance(prefs, str):
        prefs = json.loads(prefs)
    defaults = await security.get_setting(pool, "ui_defaults", SYSTEM_DEFAULTS)
    return {
        "id": str(user.id),
        "username": user.username,
        "role": user.role,
        "role_id": user.role_id,
        "role_name": row["role_name"] if row else user.role,
        "kind": user.kind,
        "perms": user.perms,
        "must_change_password": bool(row and row["must_change_password"]),
        "expires_at": row["expires_at"].isoformat() if row and row["expires_at"] else None,
        # откога човекът не е влизал (над денонощие); само за оператор и администратор, докато затвори прозореца
        "away_from": row["away_from"].isoformat() if row and row["away_from"] and user.role != "viewer" else None,
        "prefs": effective_prefs(defaults, prefs),
        # Е1ж: фабричната подредба на таблото, записана от админа (празно = тази от кода)
        "dash_defaults": await security.get_setting(pool, "dash_defaults", {}),
        "default_password": await security.uses_default_password(pool),
        # кои програми около MeshGate се ползват: само те се виждат в менютата и в хъба
        "modules": await modules.current(pool),
    }


@router.post("/login")
async def login(body: LoginIn, request: Request, response: Response):
    ip = security.client_ip(request)
    if login_rate_limited(ip):
        raise HTTPException(status_code=429, detail="rate_limited")
    pool = request.app.state.pool
    row = await pool.fetchrow(
        "SELECT id, password_hash, role, disabled, kind, expires_at, locked_until"
        " FROM users WHERE username = $1",
        body.username,
    )
    lock = await security.get_setting(pool, "lockout", security.DEFAULT_LOCKOUT)
    now = datetime.now(timezone.utc)
    if row and row["locked_until"] and row["locked_until"] > now:
        await audit(pool, None, "auth.login_locked", "user", body.username, {"ip": ip})
        raise HTTPException(status_code=423, detail="locked")
    ok = bool(row) and not row["disabled"] and await security.verify_password_async(
        body.password, row["password_hash"])
    if not ok:
        if row:
            n = await pool.fetchval(
                "UPDATE users SET failed_logins = failed_logins + 1 WHERE id = $1 RETURNING failed_logins",
                row["id"])
            if int(lock["max_failures"]) > 0 and n >= int(lock["max_failures"]):
                await pool.execute(
                    "UPDATE users SET locked_until = now() + make_interval(mins => $2),"
                    " failed_logins = 0 WHERE id = $1", row["id"], int(lock["lock_minutes"]))
                await audit(pool, None, "auth.lockout", "user", body.username, {"ip": ip})
        await audit(pool, None, "auth.login_failed", "user", body.username, {"ip": ip})
        raise HTTPException(status_code=401, detail="unauthorized")
    if row["kind"] in ("service", "suite_product"):
        # акаунти за API/продукти не влизат интерактивно — те ползват токени
        await audit(pool, None, "auth.login_denied_kind", "user", body.username, {"ip": ip})
        raise HTTPException(status_code=401, detail="unauthorized")
    if row["expires_at"] and row["expires_at"] <= now:
        await audit(pool, None, "auth.login_expired", "user", body.username, {"ip": ip})
        raise HTTPException(status_code=401, detail="unauthorized")
    token = await security.create_session(pool, row["id"], ip, request.headers.get("user-agent"))
    await pool.execute(
        "UPDATE users SET failed_logins = 0, locked_until = NULL, last_login_at = now() WHERE id = $1",
        row["id"])
    await security.touch_active(pool, row["id"])
    response.set_cookie(
        security.SESSION_COOKIE,
        token,
        httponly=True,
        samesite="lax",
        secure=request.headers.get("x-forwarded-proto", "").split(",")[0].strip() == "https",
        max_age=security.SESSION_TTL_SECONDS,
    )
    await audit(pool, None, "auth.login", "user", body.username, {"ip": ip})
    return {
        "data": {
            "username": body.username,
            "role": row["role"],
            "default_password": await security.uses_default_password(pool),
        }
    }


@router.post("/logout")
async def logout(request: Request, response: Response):
    token = request.cookies.get(security.SESSION_COOKIE)
    if token:
        await request.app.state.pool.execute(
            "DELETE FROM sessions WHERE token_hash = $1", security._token_hash(token)
        )
    response.delete_cookie(security.SESSION_COOKIE)
    return {"data": {"ok": True}}


@router.get("/me")
async def me(request: Request):
    user = await security.current_user(request)
    if user is None:
        raise HTTPException(status_code=401, detail="unauthorized")
    return {"data": await _me_payload(request.app.state.pool, user)}


@router.put("/prefs")
async def put_prefs(body: PrefsIn, request: Request):
    """Собствените предпочитания (език, палитра, облик, начална страница, известия)."""
    user = await security.current_user(request)
    if user is None:
        raise HTTPException(status_code=401, detail="unauthorized")
    try:
        clean = sanitize_prefs(body.model_dump(exclude_none=True))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"validation_failed: {exc}")
    pool = request.app.state.pool
    await pool.execute(
        "UPDATE users SET prefs = prefs || $2::jsonb WHERE id = $1", user.id, json.dumps(clean))
    return {"data": await _me_payload(pool, user)}


@router.get("/sessions")
async def my_sessions(request: Request):
    user = await security.current_user(request)
    if user is None:
        raise HTTPException(status_code=401, detail="unauthorized")
    cur = security._token_hash(request.cookies.get(security.SESSION_COOKIE, ""))
    rows = await request.app.state.pool.fetch(
        "SELECT id, token_hash, created_at, last_seen_at, expires_at, ip, user_agent FROM sessions"
        " WHERE user_id = $1 AND expires_at > now() ORDER BY last_seen_at DESC", user.id)
    return {"data": [
        {"id": str(r["id"]), "created_at": r["created_at"].isoformat(),
         "last_seen_at": r["last_seen_at"].isoformat(), "expires_at": r["expires_at"].isoformat(),
         "ip": r["ip"], "user_agent": r["user_agent"], "current": r["token_hash"] == cur}
        for r in rows]}


@router.delete("/sessions/{session_id}")
async def revoke_my_session(session_id: str, request: Request):
    user = await security.current_user(request)
    if user is None:
        raise HTTPException(status_code=401, detail="unauthorized")
    try:
        uuid.UUID(session_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="not_found")
    n = await request.app.state.pool.fetchval(
        "WITH d AS (DELETE FROM sessions WHERE id = $1 AND user_id = $2 RETURNING 1) SELECT count(*) FROM d",
        session_id, user.id)
    if not n:
        raise HTTPException(status_code=404, detail="not_found")
    await audit(request.app.state.pool, user, "session.revoke_own", "session", session_id)
    return {"data": {"ok": True}}


@router.get("/tokens")
async def my_tokens(request: Request):
    user = await security.current_user(request)
    if user is None:
        raise HTTPException(status_code=401, detail="unauthorized")
    rows = await request.app.state.pool.fetch(
        "SELECT id, name, scopes, created_at, last_used_at FROM api_tokens"
        " WHERE owner_user_id = $1 ORDER BY created_at", user.id)
    return {"data": [
        {"id": str(r["id"]), "name": r["name"],
         "scopes": json.loads(r["scopes"]) if isinstance(r["scopes"], str) else r["scopes"],
         "created_at": r["created_at"].isoformat(),
         "last_used_at": r["last_used_at"].isoformat() if r["last_used_at"] else None}
        for r in rows]}


class MyTokenIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    scopes: list[str] = Field(default_factory=lambda: ["read:*"])


@router.post("/tokens", status_code=201)
async def create_my_token(body: MyTokenIn, request: Request):
    """Собствен API токен. Само за четене (read:*) — токени с по-широки права се
    издават от администратор в Интеграции. Токенът се показва САМО веднъж."""
    user = await security.current_user(request)
    if user is None:
        raise HTTPException(status_code=401, detail="unauthorized")
    if not security.allows(user.perms, "integrations", "view"):
        raise HTTPException(status_code=403, detail="forbidden: integrations.view")
    try:
        scopes = normalize_scopes(body.scopes)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"validation_failed: {exc}")
    # ключ, който и пише, е акаунт за програма: издава го само администратор
    if any(not sc.startswith("read:") for sc in scopes) and not security.allows(
            user.perms, "accounts", "configure"):
        raise HTTPException(status_code=403, detail="forbidden: само read:* обхвати")
    token = "mg_" + secrets.token_urlsafe(32)
    pool = request.app.state.pool
    row = await pool.fetchrow(
        "INSERT INTO api_tokens (name, token_hash, can_publish, allowed_topics, scopes, owner_user_id)"
        " VALUES ($1,$2,false,'[]'::jsonb,$3::jsonb,$4) RETURNING id",
        body.name, token_hash(token), json.dumps(scopes), user.id)
    await audit(pool, user, "token.create_own", "token", body.name, {"scopes": scopes})
    return {"data": {"id": str(row["id"]), "name": body.name, "token": token, "scopes": scopes}}


@router.delete("/tokens/{token_id}")
async def delete_my_token(token_id: str, request: Request):
    user = await security.current_user(request)
    if user is None:
        raise HTTPException(status_code=401, detail="unauthorized")
    try:
        uuid.UUID(token_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="not_found")
    name = await request.app.state.pool.fetchval(
        "DELETE FROM api_tokens WHERE id = $1 AND owner_user_id = $2 RETURNING name", token_id, user.id)
    if not name:
        raise HTTPException(status_code=404, detail="not_found")
    await audit(request.app.state.pool, user, "token.delete_own", "token", name)
    return {"data": {"ok": True}}


@router.post("/change-password")
async def change_password(body: ChangePasswordIn, request: Request):
    """Всеки вписан потребител сменя СОБСТВЕНАТА си парола; останалите му
    сесии се прекъсват, текущата остава."""
    pool = request.app.state.pool
    user = await security.current_user(request)
    if user is None:
        raise HTTPException(status_code=401, detail="unauthorized")
    row = await pool.fetchrow(
        "SELECT id, password_hash FROM users WHERE id = $1", user.id
    )
    if not row or not await security.verify_password_async(body.old_password, row["password_hash"]):
        raise HTTPException(status_code=403, detail="forbidden: грешна текуща парола")
    await security.enforce_password_policy(pool, body.new_password)
    await pool.execute(
        "UPDATE users SET password_hash = $1, must_change_password = false WHERE id = $2",
        await security.hash_password_async(body.new_password),
        user.id,
    )
    current_hash = security._token_hash(request.cookies.get(security.SESSION_COOKIE, ""))
    await pool.execute(
        "DELETE FROM sessions WHERE user_id = $1 AND token_hash != $2",
        user.id,
        current_hash,
    )
    await audit(pool, user, "user.password_change", "user", user.username)
    return {"data": {"ok": True}}
