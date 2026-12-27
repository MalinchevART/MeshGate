"""Удостоверяване на Bearer токени за /v1/ext/* (и WS първо съобщение)."""
from __future__ import annotations

import hashlib
import json
import logging
import time
from dataclasses import dataclass, field

from fastapi import HTTPException, Request, Security
from fastapi.security import HTTPBearer

from ..security import client_ip
from . import limits
from .scopes import DEFAULT_SCOPES, expand, has_scope

log = logging.getLogger("meshgate.ext")

TOUCH_EVERY_S = 60.0
_last_touch: dict[str, float] = {}


@dataclass
class ExtPrincipal:
    id: str
    name: str
    scopes: list[str] = field(default_factory=list)
    can_publish: bool = False
    allowed_topics: list[str] = field(default_factory=list)
    rate_limit_per_min: int | None = None
    outbound_targets: list[str] = field(default_factory=list)

    def can(self, scope: str) -> bool:
        return has_scope(self.scopes, scope)

    @property
    def actor(self) -> str:
        return f"ext:{self.name}"


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _jsonlist(v, default):
    if isinstance(v, list):
        return v
    try:
        out = json.loads(v) if isinstance(v, str) else None
        return out if isinstance(out, list) else default
    except (ValueError, TypeError):
        return default


async def authenticate(pool, token: str, ip: str | None = None) -> ExtPrincipal | None:
    """Токен → принципал или None. Обновява last_used_at най-много веднъж на минута на токен."""
    if not token or len(token) > 256:
        return None
    row = await pool.fetchrow(
        "SELECT t.id, t.name, t.can_publish, t.allowed_topics, t.scopes, t.expires_at, t.rate_limit_per_min,"
        " t.allowed_ips, t.outbound_targets FROM api_tokens t LEFT JOIN users u ON u.id = t.owner_user_id"
        " WHERE t.token_hash = $1"
        # личен токен не надживява човека: спрян или изтекъл акаунт → и токенът му спира
        "   AND (t.owner_user_id IS NULL OR (NOT u.disabled AND (u.expires_at IS NULL OR u.expires_at > now())))",
        token_hash(token))
    if not row:
        return None
    if limits.is_expired(row["expires_at"]) or not limits.ip_allowed(_jsonlist(row["allowed_ips"], []), ip):
        return None          # №14: изтекъл токен / IP извън списъка = като невалиден
    pid = str(row["id"])
    now = time.monotonic()
    if now - _last_touch.get(pid, -1e9) >= TOUCH_EVERY_S:
        _last_touch[pid] = now
        try:
            await pool.execute("UPDATE api_tokens SET last_used_at = now(), last_used_ip = $2 WHERE id = $1",
                               row["id"], ip)
        except Exception:
            log.exception("ext: last_used_at")
    return ExtPrincipal(pid, row["name"], _jsonlist(row["scopes"], list(DEFAULT_SCOPES)),
                        row["can_publish"], _jsonlist(row["allowed_topics"], []),
                        row["rate_limit_per_min"], _jsonlist(row["outbound_targets"], []))


def bearer(request: Request) -> str:
    auth = request.headers.get("Authorization", "")
    return auth.removeprefix("Bearer ").strip() if auth.startswith("Bearer ") else ""


_bearer_scheme = HTTPBearer(scheme_name="BearerToken", auto_error=False, description="API токен от Интеграции → Външен API (mg_…)")


def require_scope(scope: str | None):
    """FastAPI зависимост: 401 без/с лош токен, 403 ако токенът няма обхвата.
    scope=None → стига всеки валиден токен. Ползва се през `Security(dep, scopes=[scope])`,
    така че OpenAPI носи нужния обхват на всяка операция."""
    async def dep(request: Request, _creds=Security(_bearer_scheme)) -> ExtPrincipal:
        p = await authenticate(request.app.state.pool, bearer(request), client_ip(request))
        if p is None:
            raise HTTPException(status_code=401, detail="unauthorized")
        if scope is not None and not p.can(scope):
            raise HTTPException(status_code=403, detail=f"forbidden: липсва обхват {scope}")
        ok, retry = limits.LIMITER.check(p.id, p.rate_limit_per_min)
        if not ok:          # №14: лимит заявки/мин
            raise HTTPException(status_code=429, detail="rate_limited", headers={"Retry-After": str(retry)})
        request.state.ext_principal = p
        return p
    dep.__name__ = "require_" + (scope or "any").replace(":", "_")
    dep.required_scope = scope          # чете се от ext/openapi.py (обхватът на операцията)
    return dep


__all__ = ["ExtPrincipal", "authenticate", "require_scope", "bearer", "token_hash", "expand"]
