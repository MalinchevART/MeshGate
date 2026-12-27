"""Спасителен вход (решение на собственика, 25.12.2026): супер администратор, с когото се влиза САМО от самия компютър.

Защо е отделно малко приложение на отделен порт, а не роля в програмата:
  • портът се отваря единствено на 127.0.0.1 (docker-compose.yml). Адресът на посетителя не стига за проверка — зад Docker
    на Windows и местен, и отдалечен посетител изглеждат еднакво;
  • акаунтът не е в таблицата с потребители: никой администратор, и хакнат, не може да го види, спре или смени;
  • главната програма изобщо не познава този вход, дори с вярна парола.
Влиза се с парола и код от телефона (или резервен код). Прави само спасителното: спира, блокира, трие, сменя пароли и роли,
създава администратор, показва защитения одит. Всяко действие остава завинаги в одита."""

from __future__ import annotations

import io
import json
import pathlib
import secrets
import time
import uuid

import segno
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field

from .. import security
from ..channels.secrets import decrypt, encrypt
from ..reqctx import RequestContextMiddleware
from ..security import CurrentUser, audit
from . import totp

PAGE = pathlib.Path(__file__).with_name("page.html")
IDLE_S = 15 * 60
MAX_FAILED, LOCK_MIN = 5, 15
_sessions: dict[str, dict] = {}         # само в паметта: рестарт = нов вход
_setups: dict[str, dict] = {}

app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)
app.add_middleware(RequestContextMiddleware)


@app.middleware("http")
async def only_here(request: Request, call_next):
    """Чужд сайт, отворен в браузъра на същия компютър, не бива да стига дотук: име, различно от местното, и заявка без
    нашата заглавка се отказват (браузърът не я пуска от друг сайт)."""
    host = request.headers.get("host", "").rsplit(":", 1)[0]
    if host not in ("127.0.0.1", "localhost"):
        return JSONResponse({"error": "not_local"}, 403)
    if request.url.path.startswith("/api/") and request.headers.get("x-rescue") != "1":
        return JSONResponse({"error": "bad_request"}, 403)
    r = await call_next(request)
    r.headers["Cache-Control"] = "no-store"
    r.headers["X-Frame-Options"] = "DENY"
    r.headers["Referrer-Policy"] = "no-referrer"
    r.headers["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; img-src data:; form-action 'none'; frame-ancestors 'none'; base-uri 'none'"
    return r


def fail(code: str, status: int = 422):
    raise HTTPException(status, code)


@app.get("/", response_class=HTMLResponse)
async def page():
    return PAGE.read_text(encoding="utf-8")


async def _row(pool):
    return await pool.fetchrow("SELECT * FROM super_admin WHERE id = 1")


@app.get("/api/state")
async def state(request: Request):
    r = await _row(request.app.state.pool)
    return {"configured": r is not None}


class SetupStart(BaseModel):
    username: str = Field(max_length=64)
    password: str = Field(max_length=128)


class SetupFinish(BaseModel):
    setup: str
    username: str = Field(min_length=3, max_length=64, pattern=r"^[a-zA-Z0-9_.-]+$")
    password: str = Field(max_length=128)
    code: str = Field(max_length=12)


@app.post("/api/setup/start")
async def setup_start(body: SetupStart, request: Request):
    """Първата настройка иска съществуващ администратор: не стига някой да е седнал пред компютъра."""
    pool = request.app.state.pool
    if await _row(pool) is not None:
        fail("already", 409)
    if security.login_rate_limited("rescue"):
        fail("too_many", 429)
    u = await pool.fetchrow("SELECT username, password_hash FROM users WHERE username = $1 AND role = 'admin' AND NOT disabled", body.username)
    if u is None or not await security.verify_password_async(body.password, u["password_hash"]):
        await audit(pool, None, "super.setup_refused", "super", body.username[:64])
        fail("bad_admin", 401)
    sid, secret = secrets.token_urlsafe(24), totp.new_secret()
    _setups.clear()
    _setups[sid] = {"secret": secret, "by": u["username"], "at": time.monotonic()}
    out = io.BytesIO()
    segno.make(totp.uri(secret, "rescue"), error="m").save(out, kind="svg", border=4, omitsize=True, light="#fff", dark="#000", xmldecl=False)
    return {"setup": sid, "secret": " ".join(secret[i:i + 4] for i in range(0, len(secret), 4)), "qr": out.getvalue().decode()}


@app.post("/api/setup/finish")
async def setup_finish(body: SetupFinish, request: Request):
    pool = request.app.state.pool
    s = _setups.get(body.setup)
    if s is None or time.monotonic() - s["at"] > 1800:
        fail("setup_expired", 409)
    if len(body.password) < 12:
        fail("short_password")
    if await pool.fetchval("SELECT 1 FROM users WHERE lower(username) = lower($1)", body.username):
        fail("name_taken")
    step = totp.match(s["secret"], body.code)
    if step is None:
        fail("bad_code")
    codes = totp.recovery_codes()
    done = await pool.fetchval(
        "INSERT INTO super_admin (id, username, password_hash, totp_enc, last_step, recovery) VALUES (1, $1, $2, $3, $4, $5::jsonb)"
        " ON CONFLICT (id) DO NOTHING RETURNING id",
        body.username, await security.hash_password_async(body.password), encrypt({"totp": s["secret"]}), step,
        json.dumps([totp.recovery_hash(c) for c in codes]))
    if done is None:
        fail("already", 409)
    _setups.clear()
    await audit(pool, None, "super.setup", "super", body.username, {"by": s["by"]})
    return {"recovery": codes}


class LoginIn(BaseModel):
    username: str = Field(max_length=64)
    password: str = Field(max_length=128)
    code: str = Field(max_length=24)


@app.post("/api/login")
async def login(body: LoginIn, request: Request):
    pool = request.app.state.pool
    r = await _row(pool)
    if r is None:
        fail("not_configured", 409)
    if await pool.fetchval("SELECT locked_until > now() FROM super_admin WHERE id = 1"):
        fail("locked", 423)
    good = secrets.compare_digest(body.username.lower().encode(), r["username"].lower().encode())
    good = await security.verify_password_async(body.password, r["password_hash"]) and good
    used = None
    if good:
        step = totp.match(decrypt(r["totp_enc"])["totp"], body.code, r["last_step"])
        if step is not None:
            # условието пази и от две едновременни заявки с един код
            good = bool(await pool.fetchval("UPDATE super_admin SET last_step = $1 WHERE id = 1 AND last_step < $1 RETURNING 1", step))
            used = "phone"
        else:
            h = totp.recovery_hash(body.code)
            left = await pool.fetchval("UPDATE super_admin SET recovery = recovery - $1 WHERE id = 1 AND recovery ? $1"
                                       " RETURNING jsonb_array_length(recovery)", h)
            good, used = left is not None, "recovery"
    if not good:
        await pool.execute("UPDATE super_admin SET failed = failed + 1, locked_until = CASE WHEN failed + 1 >= $1 THEN now() + make_interval(mins => $2) END"
                           " WHERE id = 1", MAX_FAILED, LOCK_MIN)
        await pool.execute("UPDATE super_admin SET failed = 0 WHERE id = 1 AND locked_until > now()")
        await audit(pool, None, "super.login_failed", "super", body.username[:64])
        fail("bad_login", 401)
    await pool.execute("UPDATE super_admin SET failed = 0, locked_until = NULL, last_login_at = now() WHERE id = 1")
    tok = secrets.token_urlsafe(32)
    _sessions.clear()                   # един вход наведнъж
    _sessions[tok] = {"username": r["username"], "seen": time.monotonic()}
    await audit(pool, _actor(r["username"]), "super.login", "super", r["username"], {"with": used})
    return {"token": tok, "username": r["username"], "recovery_left": len(json.loads(await pool.fetchval("SELECT recovery FROM super_admin WHERE id = 1")))}


def _actor(name: str) -> CurrentUser:
    return CurrentUser(id=None, username=name, role="super")


async def me(request: Request) -> CurrentUser:
    s = _sessions.get(request.headers.get("authorization", "").removeprefix("Bearer "))
    if s is None or time.monotonic() - s["seen"] > IDLE_S:
        fail("signed_out", 401)
    s["seen"] = time.monotonic()
    return _actor(s["username"])


@app.post("/api/logout")
async def logout(user: CurrentUser = Depends(me)):
    _sessions.clear()
    return {"ok": True}


def _uid(v: str) -> str:
    try:
        return str(uuid.UUID(v))
    except ValueError:
        fail("not_found", 404)


async def _target(pool, uid: str):
    t = await pool.fetchrow("SELECT id, username, role FROM users WHERE id = $1", _uid(uid))
    if t is None:
        fail("not_found", 404)
    return t


@app.get("/api/accounts")
async def accounts(request: Request, user: CurrentUser = Depends(me)):
    rows = await request.app.state.pool.fetch(
        "SELECT u.id, u.username, u.role, u.kind, u.disabled, u.disabled_reason, u.last_login_at, u.created_at,"
        " count(s.id) AS sessions, max(s.last_seen_at) AS seen, array_remove(array_agg(DISTINCT s.ip), NULL) AS ips"
        " FROM users u LEFT JOIN sessions s ON s.user_id = u.id AND s.expires_at > now()"
        " GROUP BY u.id ORDER BY (u.role = 'admin') DESC, (u.role = 'operator') DESC, u.username")
    iso = lambda v: v.isoformat() if v else None  # noqa: E731
    return {"accounts": [{"id": str(r["id"]), "username": r["username"], "role": r["role"], "kind": r["kind"], "disabled": r["disabled"],
                          "reason": r["disabled_reason"], "last_login": iso(r["last_login_at"]), "sessions": r["sessions"], "seen": iso(r["seen"]),
                          "ips": list(r["ips"])} for r in rows]}


class Why(BaseModel):
    reason: str = Field(min_length=3, max_length=300)


class NewAdmin(Why):
    username: str = Field(min_length=3, max_length=64, pattern=r"^[a-zA-Z0-9_.-]+$")


class SetRole(Why):
    role: str = Field(pattern=r"^(viewer|operator|admin)$")


class Block(Why):
    blocked: bool = True


async def _kick(pool, uid) -> int:
    return await pool.fetchval("WITH d AS (DELETE FROM sessions WHERE user_id = $1 RETURNING 1) SELECT count(*) FROM d", uid)


@app.post("/api/accounts")
async def new_admin(body: NewAdmin, request: Request, user: CurrentUser = Depends(me)):
    pool = request.app.state.pool
    if await pool.fetchval("SELECT 1 FROM users WHERE lower(username) = lower($1)", body.username):
        fail("name_taken", 409)
    pw = secrets.token_urlsafe(12)
    await pool.execute("INSERT INTO users (username, password_hash, role, role_id, must_change_password) VALUES ($1, $2, 'admin', 'admin', true)",
                       body.username, await security.hash_password_async(pw))
    await audit(pool, user, "user.create", "user", body.username, {"role_id": "admin"}, reason=body.reason)
    return {"password": pw}


@app.post("/api/accounts/{uid}/stop")
async def stop(uid: str, body: Why, request: Request, user: CurrentUser = Depends(me)):
    pool = request.app.state.pool
    t = await _target(pool, uid)
    n = await _kick(pool, t["id"])
    await audit(pool, user, "session.revoke_all", "user", t["username"], {"count": n}, reason=body.reason)
    return {"count": n}


@app.post("/api/accounts/{uid}/block")
async def block(uid: str, body: Block, request: Request, user: CurrentUser = Depends(me)):
    pool = request.app.state.pool
    t = await _target(pool, uid)
    await pool.execute("UPDATE users SET disabled = $2, disabled_reason = $3, locked_until = NULL, failed_logins = 0 WHERE id = $1",
                       t["id"], body.blocked, body.reason if body.blocked else None)
    n = await _kick(pool, t["id"]) if body.blocked else 0
    await audit(pool, user, "user.block" if body.blocked else "user.unblock", "user", t["username"], {"sessions": n}, reason=body.reason)
    return {"count": n}


@app.post("/api/accounts/{uid}/password")
async def password(uid: str, body: Why, request: Request, user: CurrentUser = Depends(me)):
    """Винаги нова случайна парола, която човекът сменя при влизане; старите му сесии падат."""
    pool = request.app.state.pool
    t = await _target(pool, uid)
    pw = secrets.token_urlsafe(12)
    await pool.execute("UPDATE users SET password_hash = $2, must_change_password = true, failed_logins = 0, locked_until = NULL WHERE id = $1",
                       t["id"], await security.hash_password_async(pw))
    await _kick(pool, t["id"])
    await audit(pool, user, "user.password_reset", "user", t["username"], {"force_change": True}, reason=body.reason)
    return {"password": pw}


@app.post("/api/accounts/{uid}/role")
async def role(uid: str, body: SetRole, request: Request, user: CurrentUser = Depends(me)):
    pool = request.app.state.pool
    t = await _target(pool, uid)
    await pool.execute("UPDATE users SET role = $2, role_id = $2, perms = NULL WHERE id = $1", t["id"], body.role)
    await _kick(pool, t["id"])
    await audit(pool, user, "user.update", "user", t["username"], {"role_id": body.role}, reason=body.reason)
    return {"ok": True}


@app.post("/api/accounts/{uid}/delete")
async def delete(uid: str, body: Why, request: Request, user: CurrentUser = Depends(me)):
    pool = request.app.state.pool
    t = await _target(pool, uid)
    await pool.execute("DELETE FROM users WHERE id = $1", t["id"])
    await audit(pool, user, "user.delete", "user", t["username"], {"role": t["role"]}, reason=body.reason)
    return {"ok": True}


@app.get("/api/audit")
async def protected_audit(request: Request, user: CurrentUser = Depends(me)):
    pool = request.app.state.pool
    v = await pool.fetchrow("SELECT * FROM audit_verify()")
    rows = await pool.fetch("SELECT ts, username, role, action, entity_id, ip, reason FROM audit_log WHERE tier = 1 ORDER BY id DESC LIMIT 200")
    return {"ok": v["broken_at"] is None, "total": v["total"], "broken_at": v["broken_at"],
            "items": [{**dict(r), "ts": r["ts"].isoformat()} for r in rows]}
