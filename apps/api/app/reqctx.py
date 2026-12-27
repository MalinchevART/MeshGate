"""Кой е в заявката и откъде: един контекст за всяка заявка, която променя нещо.

Ползват го: одитът (IP, роля, номер на заявката) и тригерът audit_track в базата (миграция 071), който сам записва
„преди“ и „след“ за всяка сменена настройка. Така нов екран не може да забрави да запише какво е сменил."""

from __future__ import annotations

import logging
import uuid
from contextvars import ContextVar
from dataclasses import dataclass, field

log = logging.getLogger("meshgate.audit")
WRITES = ("POST", "PUT", "PATCH", "DELETE")


@dataclass
class Req:
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    ip: str = ""
    path: str = ""
    user: object = None
    audited: bool = False
    done: bool = False          # задача, пусната от заявката, живее след нея — нейните промени вече не са на човека


current: ContextVar[Req | None] = ContextVar("mg_req", default=None)


def active() -> Req | None:
    r = current.get()
    return r if r is not None and not r.done else None


async def pool_setup(conn) -> None:
    """При всяко взимане на връзка в заявка, която променя: базата научава номера ѝ. Чисти се от RESET ALL при връщането."""
    r = active()
    if r is not None:
        await conn.execute("SELECT set_config('mg.req', $1, false)", r.id)


class RequestContextMiddleware:
    """Чист ASGI. Ако заявката е сменила настройка, а никой не я е записал в одита, записва се тук."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] not in WRITES:
            return await self.app(scope, receive, send)
        from starlette.requests import Request

        from .security import client_ip
        r = Req(ip=client_ip(Request(scope)), path=scope["path"])
        token = current.set(r)
        try:
            await self.app(scope, receive, send)
        finally:
            if not r.audited and r.user is not None:
                await _catch_all(scope, r)
            r.done = True
            current.reset(token)


async def _catch_all(scope, r: Req) -> None:
    from .security import audit
    pool = getattr(scope["app"].state, "pool", None)
    try:
        if pool is not None and await pool.fetchval("SELECT 1 FROM audit_changes WHERE req = $1::uuid LIMIT 1", r.id):
            await audit(pool, r.user, "config.change", "path", r.path[:200], {"method": scope["method"]})
    except Exception:
        log.exception("одит: незаписана промяна от %s", r.path)
