"""Връзката на MeshGate с N&M Control (сървър някъде по мрежата: IP или DNS име + порт).

Чисти функции + една проба. Пробата различава защо сървърът не е намерен (името, портът, мрежата, сертификатът)
и дали отговорилият изобщо е N&M Control: MeshGate например отговаря с 200 на всеки адрес."""

from __future__ import annotations

import asyncio
import html
import ipaddress
import re
import socket
import ssl
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx

PRODUCT = "control-center"
INSTANCE = "main"
TIMEOUT_S = 5.0
MAX_BODY = 200_000
PATHS = ("/center/", "/")                 # в стека на MeshGate е на /center/, самостоятелен — на корена
LOOPBACK = ("localhost", "127.0.0.1", "::1")
HOST_GATEWAY = "host.docker.internal"     # „localhost“ на човека е неговият компютър, не контейнерът на API-то
HOST_RE = re.compile(r"^(?=.{1,253}$)[a-z0-9_]([a-z0-9_-]{0,61}[a-z0-9_])?(\.[a-z0-9_]([a-z0-9_-]{0,61}[a-z0-9_])?)*$")
TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)


class AddressError(ValueError):
    """Адресът не може да се разчете; текстът е кодът на причината."""


@dataclass(frozen=True)
class Address:
    host: str
    port: int
    tls: bool

    def url(self, host: str | None = None) -> str:
        h = host or self.host
        h = f"[{h}]" if ":" in h else h
        std = 443 if self.tls else 80
        return f"{'https' if self.tls else 'http'}://{h}" + ("" if self.port == std else f":{self.port}")


def parse_address(text: str, port: int | None = None, tls: bool = False) -> Address:
    """„10.0.0.5“, „control.local“, „10.0.0.5:8080“ или цял адрес от браузъра. Написаното в полето „порт“ е с предимство."""
    s = (text or "").strip()
    if not s or any(c.isspace() for c in s):
        raise AddressError("bad_host")
    if "://" in s:
        scheme = s.split("://", 1)[0].lower()
        if scheme not in ("http", "https"):
            raise AddressError("bad_host")
        tls = scheme == "https"
    elif s.count(":") > 1 and not s.startswith("["):
        s = f"//[{s}]"                    # гол IPv6 адрес
    else:
        s = "//" + s
    try:
        u = urlsplit(s)
        host, inline = u.hostname or "", u.port
    except ValueError as exc:
        raise AddressError("bad_port" if "port" in str(exc).lower() else "bad_host") from exc
    if u.username or u.password:
        raise AddressError("bad_host")
    try:
        host = str(ipaddress.ip_address(host))
    except ValueError:
        try:
            host = host.rstrip(".").encode("idna").decode().lower() if host else ""
        except UnicodeError as exc:
            raise AddressError("bad_host") from exc
        # само цифри и точки, но не е IP (10.0.0.300) → сгрешен IP адрес, не име
        if not HOST_RE.match(host) or re.fullmatch(r"[\d.]+", host):
            raise AddressError("bad_host") from None
    p = port if port is not None else inline if inline is not None else (443 if tls else 80)
    if not 1 <= p <= 65535:
        raise AddressError("bad_port")
    return Address(host, p, tls)


def identify(body: str) -> tuple[bool, str | None]:
    """HTML страница → (N&M Control ли е, как се представя)."""
    m = TITLE_RE.search(body)
    title = html.unescape(re.sub(r"\s+", " ", m.group(1))).strip()[:80] if m else ""
    return bool(re.match(r"N\s*&\s*M Control\b", title, re.I)), title or None


def _reason(exc: BaseException) -> str:
    """Причината за неуспешна връзка — от веригата изключения, не от текста на най-горното."""
    if isinstance(exc, httpx.TimeoutException):
        return "timeout"
    e: BaseException | None = exc
    seen = 0
    while e is not None and seen < 10:
        if isinstance(e, ssl.SSLError):
            return "tls"
        if isinstance(e, socket.gaierror):
            return "dns"
        if isinstance(e, ConnectionRefusedError):
            return "refused"
        group = getattr(e, "exceptions", None)          # име с няколко адреса: по една грешка на адрес
        e, seen = (group[0] if group else e.__cause__ or e.__context__), seen + 1
    text = str(exc).lower()
    if "ssl" in text or "certificate" in text:
        return "tls"
    if "name or service" in text or "getaddrinfo" in text or "name resolution" in text:
        return "dns"
    if "refused" in text:
        return "refused"
    return "unreachable"


async def _resolves(host: str, port: int) -> bool:
    try:
        await asyncio.wait_for(asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM), TIMEOUT_S)
        return True
    except (OSError, asyncio.TimeoutError, UnicodeError):
        return False


async def _page(c: httpx.AsyncClient, url: str) -> tuple[int, str]:
    async with c.stream("GET", url, headers={"Accept": "text/html"}) as r:
        buf = b""
        async for chunk in r.aiter_bytes():
            buf += chunk
            if len(buf) >= MAX_BODY:
                break
        return r.status_code, buf.decode("utf-8", "replace")


async def find(a: Address, any_cert: bool = False) -> dict:
    """Търси N&M Control на адреса → {ok, code, ui_url, title, ms}. Кодовете са ключове за текста в интерфейса."""
    out = {"ok": False, "code": "unreachable", "ui_url": None, "title": None, "ms": None}
    target = a.host
    if a.host in LOOPBACK and await _resolves(HOST_GATEWAY, a.port):
        target = HOST_GATEWAY
    elif not await _resolves(a.host, a.port):
        return {**out, "code": "dns"}
    status = title = None
    async with httpx.AsyncClient(timeout=httpx.Timeout(TIMEOUT_S), verify=not any_cert, follow_redirects=True,
                                 max_redirects=3, trust_env=False) as c:
        for path in PATHS:
            t0 = time.monotonic()
            try:
                # общ таван: сървър, който пуска по байт, не бива да държи пробата
                code, body = await asyncio.wait_for(_page(c, a.url(target) + path), TIMEOUT_S * 2)
            except (httpx.HTTPError, httpx.InvalidURL, asyncio.TimeoutError) as exc:
                if status is not None:      # вече е отговорил веднъж → има сървър, но не е този
                    break
                return {**out, "code": "timeout" if isinstance(exc, asyncio.TimeoutError) else _reason(exc)}
            is_control, name = identify(body)
            if code == 200 and is_control:
                return {"ok": True, "code": "ok", "ui_url": a.url() + path, "title": name,
                        "ms": round((time.monotonic() - t0) * 1000)}
            status, title = code, (name if code == 200 else None) or title
    return {**out, "code": "not_control", "title": title}
