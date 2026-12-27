import asyncio
import hashlib
import json
import os
import secrets
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field

import asyncpg
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import Depends, HTTPException, Request

from . import reqctx
from .permissions import allows, effective, path_perm

SESSION_COOKIE = "mg_session"
SESSION_TTL_SECONDS = 12 * 3600
ROLE_ORDER = {"viewer": 0, "operator": 1, "admin": 2}

# Начална парола по подразбиране (за първо влизане; gen-env.sh трябва да е
# синхронизиран с нея). Проверката дали още е в сила е динамична — по хеша.
DEFAULT_ADMIN_PASSWORD = "admin"

_ph = PasswordHasher()
_login_attempts: dict[str, deque[float]] = defaultdict(deque)
LOGIN_WINDOW_S = 60
# на IP; тестовете в контейнера споделят 127.0.0.1 с живите заявки, затова
# лимитът е конфигурируем (env MESHGATE_LOGIN_MAX); default 30/min остава
# разумна защита срещу brute-force отвън
LOGIN_MAX = int(os.environ.get("MESHGATE_LOGIN_MAX", "30"))


@dataclass
class CurrentUser:
    id: str
    username: str
    role: str  # базово ниво за старите require_* (viewer|operator|admin)
    role_id: str = ""
    kind: str = "human"
    perms: dict = field(default_factory=dict)
    must_change_password: bool = False


def hash_password(password: str) -> str:
    return _ph.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _ph.verify(password_hash, password)
    except VerifyMismatchError:
        return False
    except Exception:
        return False


async def verify_password_async(password: str, password_hash: str) -> bool:
    """В отделна нишка: проверката не спира приемането на пакети и другите заявки."""
    return await asyncio.to_thread(verify_password, password, password_hash)


async def hash_password_async(password: str) -> str:
    return await asyncio.to_thread(hash_password, password)


_default_pw: dict[str, bool] = {}      # хеш → „това е началната парола“


def new_session_token() -> tuple[str, str]:
    """Връща (token, token_hash). По базата пазим само хеша."""
    token = secrets.token_urlsafe(32)
    return token, _token_hash(token)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def client_ip(request) -> str:
    """IP на клиента за rate limit. Зад Traefik request.client.host е винаги
    адресът на проксито -> общ лимит за ВСИЧКИ (един натрапник заключваше
    входа на всички, QA-B07). Ползваме НАЙ-ДЕСНИЯ X-Forwarded-For — него го
    добавя нашият Traefik (левите са подправими от клиента). API портът не
    е публикуван; при директен достъп без прокси хедърът не се доверява."""
    xff = request.headers.get("x-forwarded-for", "")
    last = xff.split(",")[-1].strip() if xff else ""
    return last or (request.client.host if request.client else "?")


def login_rate_limited(ip: str) -> bool:
    now = time.monotonic()
    dq = _login_attempts[ip]
    while dq and now - dq[0] > LOGIN_WINDOW_S:
        dq.popleft()
    if len(dq) >= LOGIN_MAX:
        return True
    dq.append(now)
    return False


async def create_session(pool: asyncpg.Pool, user_id: str, ip: str | None = None,
                         user_agent: str | None = None) -> str:
    token, token_hash = new_session_token()
    async with pool.acquire() as conn:
        # гост с expires_at: сесията не надживява акаунта
        await conn.execute(
            "INSERT INTO sessions (token_hash, user_id, expires_at, ip, user_agent)"
            " SELECT $1, u.id, LEAST(now() + make_interval(secs => $3),"
            "        COALESCE(u.expires_at, 'infinity'::timestamptz)), $4, $5"
            " FROM users u WHERE u.id = $2",
            token_hash,
            user_id,
            SESSION_TTL_SECONDS,
            ip,
            (user_agent or "")[:300] or None,
        )
    return token


async def touch_active(conn, user_id) -> None:
    """Човекът е тук. Ако преди това го е нямало над денонощие, помни се откога: таблото му показва „Докато те нямаше“."""
    await conn.execute("UPDATE users SET away_from = CASE WHEN last_active_at < now() - interval '24 hours' THEN coalesce(away_from, last_active_at) ELSE away_from END,"
                       " last_active_at = now() WHERE id = $1", user_id)


async def resolve_session(pool: asyncpg.Pool, token: str | None) -> CurrentUser | None:
    if not token:
        return None
    th = _token_hash(token)
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT u.id, u.username, u.role, u.role_id, u.kind, u.must_change_password,"
            "       u.perms AS own_perms, r.perms AS role_perms, s.last_seen_at < now() - interval '1 minute' AS stale"
            " FROM sessions s JOIN users u ON u.id = s.user_id"
            " LEFT JOIN roles r ON r.id = COALESCE(u.role_id, u.role)"
            " WHERE s.token_hash = $1 AND s.expires_at > now() AND NOT u.disabled"
            "   AND (u.expires_at IS NULL OR u.expires_at > now())",
            th,
        )
        if row and row["stale"]:
            await conn.execute("UPDATE sessions SET last_seen_at = now() WHERE token_hash = $1", th)
            await touch_active(conn, row["id"])
    if not row:
        return None
    rid = row["role_id"] or row["role"]
    perms = effective(row["role"], row["role_perms"], row["own_perms"])
    return CurrentUser(
        id=row["id"], username=row["username"], role=row["role"], role_id=rid,
        kind=row["kind"], perms=perms, must_change_password=row["must_change_password"],
    )


async def uses_default_password(pool: asyncpg.Pool) -> bool:
    """Истина, ако bootstrap администраторът все още ползва началната парола."""
    from .config import settings

    row = await pool.fetchrow(
        "SELECT password_hash FROM users WHERE username = $1",
        settings().meshgate_admin_user,
    )
    if not row:
        return False
    # argon2 е нарочно бавен (стотици ms): резултатът за даден хеш е постоянен — смята се веднъж
    h = row["password_hash"]
    if h not in _default_pw:
        ok = await verify_password_async(DEFAULT_ADMIN_PASSWORD, h)
        _default_pw.clear()
        _default_pw[h] = ok
    return _default_pw[h]


async def current_user(request: Request) -> CurrentUser | None:
    pool = request.app.state.pool
    user = await resolve_session(pool, request.cookies.get(SESSION_COOKIE))
    r = reqctx.active()
    if r is not None and user is not None:
        r.user = user
    return user


def _must_change(user: CurrentUser) -> None:
    """Паролата, дадена от администратор, служи само за смяната ѝ — не и за работа през API-то."""
    if user.must_change_password:
        raise HTTPException(status_code=403, detail="must_change_password: първо смени паролата си")


def require(role: str):
    min_level = ROLE_ORDER[role]

    async def dep(request: Request) -> CurrentUser:
        user = await current_user(request)
        if user is None:
            raise HTTPException(status_code=401, detail="unauthorized")
        _must_change(user)
        # Решава матрицата на правата (роля или собствените права на акаунта): оператор с дадена „настройка“ минава и там,
        # където адресът иска администратор. Адрес, който не е в никой модул, остава по базовото ниво.
        need = path_perm(request.url.path, role, getattr(request, "method", ""))
        if need:
            if not allows(user.perms, *need):
                raise HTTPException(status_code=403, detail=f"forbidden: {need[0]}.{need[1]}")
        elif ROLE_ORDER[user.role] < min_level:
            raise HTTPException(status_code=403, detail="forbidden")
        return user

    return dep


def may_set(user: "CurrentUser", module: str) -> bool:
    """Може ли този акаунт да настройва екрана — правото от „Роли и права“, не името на ролята."""
    return allows(user.perms, module, "configure")


def require_perm(module: str, action: str):
    """Зависимост по матрицата модул × действие на ролята на потребителя.
    Вградените роли дават същото като старите require_* (виж permissions.py)."""

    async def dep(request: Request) -> CurrentUser:
        user = await current_user(request)
        if user is None:
            raise HTTPException(status_code=401, detail="unauthorized")
        _must_change(user)
        if not allows(user.perms, module, action):
            raise HTTPException(status_code=403, detail=f"forbidden: {module}.{action}")
        return user

    return dep


# ---------- политика за пароли и заключване (settings: password_policy, lockout) ----------

DEFAULT_PASSWORD_POLICY = {"min_length": 8, "require_upper": False, "require_digit": False,
                           "require_symbol": False}
DEFAULT_LOCKOUT = {"max_failures": 10, "lock_minutes": 15}


def check_password(password: str, policy: dict | None) -> list[str]:
    """Връща списък нарушения (празен = ок). Чиста функция — лесна за unit тест."""
    p = {**DEFAULT_PASSWORD_POLICY, **(policy or {})}
    bad: list[str] = []
    if len(password) < int(p["min_length"]):
        bad.append(f"min_length:{p['min_length']}")
    if p["require_upper"] and not any(c.isupper() for c in password):
        bad.append("require_upper")
    if p["require_digit"] and not any(c.isdigit() for c in password):
        bad.append("require_digit")
    if p["require_symbol"] and not any(not c.isalnum() for c in password):
        bad.append("require_symbol")
    return bad


async def get_setting(pool, key: str, default: dict) -> dict:
    import json as _json
    v = await pool.fetchval("SELECT value FROM settings WHERE key = $1", key)
    if isinstance(v, str):
        try:
            v = _json.loads(v)
        except ValueError:
            v = None
    return {**default, **v} if isinstance(v, dict) else dict(default)


async def enforce_password_policy(pool, password: str) -> None:
    bad = check_password(password, await get_setting(pool, "password_policy", DEFAULT_PASSWORD_POLICY))
    if bad:
        raise HTTPException(status_code=422, detail="validation_failed: password_policy " + ",".join(bad))


require_viewer = require("viewer")
require_operator = require("operator")
require_admin = require("admin")


AUDIT_LISTENERS: list = []      # №16: синхронни слушатели (action, entity, entity_id, details, actor) → ext WS


async def audit(
    pool: asyncpg.Pool,
    user: CurrentUser | None,
    action: str,
    entity: str | None = None,
    entity_id: str | None = None,
    details: dict | None = None,
    reason: str | None = None,
) -> None:
    """Един ред в одита. IP, ролята и номерът на заявката идват от контекста ѝ (reqctx); по номера се намират
    „преди“ и „след“, които базата сама е записала (audit_changes)."""
    r = reqctx.active()
    if r is not None:
        r.audited = True
    async with pool.acquire() as conn:
        await conn.execute(
            "INSERT INTO audit_log (user_id, username, action, entity, entity_id, details, ip, role, reason, req)"
            " VALUES ($1, $2, $3, $4, $5, $6::jsonb, $7, $8, $9, $10::uuid)",
            user.id if user else None,
            user.username if user else None,
            action,
            entity,
            entity_id,
            json.dumps(details or {}),
            (r.ip or None) if r is not None else None,
            user.role if user else None,
            reason,
            r.id if r is not None else None,
        )
    for fn in AUDIT_LISTENERS:
        try:
            fn(action, entity, entity_id, details or {}, user.username if user else None)
        except Exception:
            pass


def raise_for_status_safe(r) -> None:
    """Като httpx raise_for_status(), но БЕЗ URL-а в съобщението: той носи
    тайни (Telegram bot токен в пътя, CallMeBot apikey, webhook токени), а
    грешката се пази в notification_log/routing_executions и е видима за
    viewer (QA-B04)."""
    if not r.is_success:
        raise RuntimeError(f"HTTP {r.status_code} от {r.url.host}")
