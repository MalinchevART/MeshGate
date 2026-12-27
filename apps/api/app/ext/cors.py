"""Ф9: CORS allowlist само за /v1/ext/* (настройка settings → ключ `ext`, поле `cors_origins`).

По подразбиране списъкът е ПРАЗЕН = само същият произход (браузърът блокира чуждите).
Точно съвпадение на произхода (схема+хост+порт); без `*`; без бисквитки (Bearer токен).
Адресът на MeshControl се добавя от Интеграции → Външен API."""
from __future__ import annotations

import json
import re
import time

ORIGIN_RE = re.compile(r"^https?://[A-Za-z0-9.\-]+(:\d{1,5})?$|^https?://\[[0-9A-Fa-f:]+\](:\d{1,5})?$")
CACHE_TTL_S = 10.0
_cache: tuple[float, list[str]] | None = None
ALLOW_METHODS = "GET, POST, OPTIONS"
ALLOW_HEADERS = "Authorization, Content-Type"


def normalize_origins(items) -> list[str]:
    """Проверява и нормализира списък с произходи; ValueError при невалиден запис."""
    if items is None:
        return []
    if not isinstance(items, (list, tuple)):
        raise ValueError("cors_origins трябва да е списък")
    out: list[str] = []
    for o in items:
        if not isinstance(o, str):
            raise ValueError("произходите са низове")
        o = o.strip().rstrip("/").lower()
        if not o:
            continue
        if "*" in o or not ORIGIN_RE.match(o):
            raise ValueError(f"невалиден произход „{o}“ (очаква се https://host[:порт], без * и без път)")
        if o not in out:
            out.append(o)
    if len(out) > 20:
        raise ValueError("най-много 20 произхода")
    return out


def invalidate() -> None:
    global _cache
    _cache = None


async def allowed_origins(pool) -> list[str]:
    global _cache
    now = time.monotonic()
    if _cache and now - _cache[0] < CACHE_TTL_S:
        return _cache[1]
    try:
        v = await pool.fetchval("SELECT value FROM settings WHERE key = 'ext'")
        d = json.loads(v) if isinstance(v, str) else (v or {})
        origins = normalize_origins(d.get("cors_origins")) if isinstance(d, dict) else []
    except Exception:
        origins = []
    _cache = (now, origins)
    return origins


class ExtCorsMiddleware:
    """Чист ASGI (без BaseHTTPMiddleware — не пипа WebSocket и стрийминг)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope["path"].startswith("/v1/ext/"):
            return await self.app(scope, receive, send)
        headers = {k.decode().lower(): v.decode() for k, v in scope["headers"]}
        origin = headers.get("origin")
        if not origin:
            return await self.app(scope, receive, send)
        pool = getattr(scope["app"].state, "pool", None)
        allowed = origin.rstrip("/").lower() in (await allowed_origins(pool) if pool is not None else [])
        if scope["method"] == "OPTIONS" and "access-control-request-method" in headers:
            hdrs = [(b"content-length", b"0"), (b"vary", b"Origin")]
            if allowed:
                hdrs += [(b"access-control-allow-origin", origin.encode()),
                         (b"access-control-allow-methods", ALLOW_METHODS.encode()),
                         (b"access-control-allow-headers", ALLOW_HEADERS.encode()),
                         (b"access-control-max-age", b"600")]
            await send({"type": "http.response.start", "status": 204, "headers": hdrs})
            await send({"type": "http.response.body", "body": b""})
            return
        if not allowed:
            return await self.app(scope, receive, send)

        async def send_cors(message):
            if message["type"] == "http.response.start":
                h = list(message.get("headers") or [])
                h += [(b"access-control-allow-origin", origin.encode()), (b"vary", b"Origin")]
                message = {**message, "headers": h}
            await send(message)

        await self.app(scope, receive, send_cors)
