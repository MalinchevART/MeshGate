"""№35 (ADR-014): краткотраен подписан билет за общ вход на комплекта. Без нови зависимости (HMAC-SHA256).

Билетът носи самоличността от сесията на Гейта (потребител + роля) към ДРУГ продукт (aud) за ≤ 120 s.
Подписва се с ключ, ИЗВЕДЕН за всеки продукт от главния таен ключ: key_aud = HMAC(master, "mg-ticket-v1|"+aud).
Приемникът получава само своя ключ → може да проверява офлайн, но не може да издава билети за други продукти.
Формат: v1.<payload b64url>.<подпис b64url>. Еднократност: jti се помни до изтичане (в паметта на процеса)."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time

VERSION = "v1"
MAX_TTL_S = 120
DEFAULT_TTL_S = 60
AUDIENCES = ("control-center", "meshcontrol", "mesheye", "vigito", "grafana")
ROLES = ("admin", "operator", "viewer")


class TicketError(Exception):
    pass


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def audience_key(master: str, aud: str) -> bytes:
    return hmac.new(master.encode(), f"mg-ticket-v1|{aud}".encode(), hashlib.sha256).digest()


def key_text(master: str, aud: str) -> str:
    """Ключът на продукта във вид, който се поставя в настройките му (hex)."""
    return audience_key(master, aud).hex()


def issue(master: str, sub: str, role: str, aud: str, ttl: int = DEFAULT_TTL_S, now: float | None = None) -> str:
    if aud not in AUDIENCES:
        raise TicketError("непознат продукт")
    if role not in ROLES:
        raise TicketError("непозната роля")
    ttl = max(5, min(int(ttl), MAX_TTL_S))
    t = int(now if now is not None else time.time())
    payload = {"v": 1, "iss": "meshgate", "sub": sub, "role": role, "aud": aud, "iat": t, "exp": t + ttl, "jti": secrets.token_hex(8)}
    body = _b64(json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode())
    sig = hmac.new(audience_key(master, aud), f"{VERSION}.{body}".encode(), hashlib.sha256).digest()
    return f"{VERSION}.{body}.{_b64(sig)}"


class Seen:
    """Еднократност на jti до изтичането му (ограничен размер)."""

    def __init__(self, cap: int = 5000):
        self.cap, self.m = cap, {}

    def use(self, jti: str, exp: float, now: float) -> bool:
        if len(self.m) > self.cap:
            self.m = {k: e for k, e in self.m.items() if e > now}
            if len(self.m) > self.cap:
                return False      # пълно с още живи билети: отказваме (преди чистеше всичко → повторно използване)
        if jti in self.m and self.m[jti] > now:
            return False
        self.m[jti] = exp
        return True


def verify(token: str, key: bytes, aud: str, seen: Seen | None = None, now: float | None = None) -> dict:
    """Проверява подпис, продукт, срок и (по желание) еднократност. Връща payload или TicketError."""
    now = now if now is not None else time.time()
    try:
        ver, body, sig = token.split(".")
        if ver != VERSION:
            raise ValueError
        good = hmac.new(key, f"{ver}.{body}".encode(), hashlib.sha256).digest()
        if not hmac.compare_digest(good, _unb64(sig)):
            raise TicketError("лош подпис")
        p = json.loads(_unb64(body))
    except TicketError:
        raise
    except Exception:
        raise TicketError("невалиден билет")
    if p.get("aud") != aud:
        raise TicketError("билетът е за друг продукт")
    if p.get("role") not in ROLES or not p.get("sub"):
        raise TicketError("невалидна самоличност")
    if now >= float(p.get("exp", 0)):
        raise TicketError("билетът е изтекъл")
    if float(p.get("exp", 0)) - float(p.get("iat", 0)) > MAX_TTL_S:
        raise TicketError("твърде дълъг срок")
    if seen is not None and not seen.use(str(p.get("jti")), float(p["exp"]), now):
        raise TicketError("билетът вече е използван")
    return p
