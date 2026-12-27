"""Проба на външен брокер преди създаване на мост: връзка → абонамент → слушане. Без запис и без публикуване."""
from __future__ import annotations

import asyncio
import secrets
import time

import aiomqtt

from ..mqtt_sub import SubscribeRefused
from .tls import tls_context
from ..mqtt_sub import subscribe as subscribe_checked

CONNECT_S = 6.0
LISTEN_S = 5.0
MAX_MESSAGES = 200


def reason_of(exc: BaseException) -> str:
    """Кодът на причината — екранът го казва с думи."""
    if isinstance(exc, SubscribeRefused):
        return "subscribe_refused"
    rc = getattr(exc, "rc", None)
    v = getattr(rc, "value", rc)
    if v in (4, 5, 134, 135):                # MQTT 3.1.1: 4/5; MQTT 5: 134 грешно име/парола, 135 няма право
        return "auth"
    s = str(exc).lower()
    if "certificate" in s or "ssl" in s or "tls" in s:
        return "tls"
    if "not authorized" in s or "bad user name" in s:
        return "auth"
    if "refused" in s:
        return "refused"
    return "timeout" if isinstance(exc, (asyncio.TimeoutError, TimeoutError)) or "timed out" in s else "unreachable"


async def probe(host: str, port: int, username: str | None, password: str | None, topic: str | None,
                *, connect_s: float = CONNECT_S, listen_s: float = LISTEN_S,
                tls_mode: str = "plain") -> dict:
    out = {"ok": False, "stage": "connect", "reason": None, "detail": None, "connect_ms": None,
           "messages": 0, "samples": [], "listened_s": 0.0}
    t0 = time.monotonic()
    auth = {"username": username, "password": password or ""} if username else {}
    if (ctx := tls_context(tls_mode)) is not None:
        auth["tls_context"] = ctx
    try:
        cl = aiomqtt.Client(hostname=host, port=port, identifier=f"meshgate-probe-{secrets.token_hex(4)}",
                            timeout=connect_s, protocol=aiomqtt.ProtocolVersion.V5, **auth)
        async with cl as client:
            out["connect_ms"] = round((time.monotonic() - t0) * 1000)
            if topic:
                out["stage"] = "subscribe"
                await asyncio.wait_for(subscribe_checked(client, topic), connect_s)
                out["stage"] = "listen"
                t1 = time.monotonic()

                async def read():
                    async for m in client.messages:
                        out["messages"] += 1
                        tp = str(m.topic)
                        if tp not in out["samples"] and len(out["samples"]) < 3:
                            out["samples"].append(tp)
                        if out["messages"] >= MAX_MESSAGES:
                            return
                try:
                    await asyncio.wait_for(read(), listen_s)
                except asyncio.TimeoutError:
                    pass                      # тишината не е грешка: връзката и абонаментът са приети
                out["listened_s"] = round(time.monotonic() - t1, 1)
            out["ok"], out["stage"] = True, "done"
    except Exception as exc:                  # noqa: BLE001 — всяка грешка е отговорът на пробата
        if not out["ok"]:
            out["reason"], out["detail"] = reason_of(exc), str(exc)[:200] or type(exc).__name__
    return out
