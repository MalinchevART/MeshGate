"""№14: ограничения на токен — срок, лимит заявки/мин, списък разрешени IP, цели на write:outbound.
Чиста логика (без I/O) — unit тестове."""
from __future__ import annotations

import ipaddress
import time
from collections import deque
from datetime import datetime, timezone

RATE_MAX = 6000


def is_expired(expires_at, now: datetime | None = None) -> bool:
    if expires_at is None:
        return False
    now = now or datetime.now(timezone.utc)
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    return expires_at <= now


def normalize_ips(items) -> list[str]:
    """Валидира списък от IP/CIDR; ValueError при лош запис."""
    if items is None:
        return []
    if not isinstance(items, (list, tuple)) or len(items) > 64:
        raise ValueError("allowed_ips трябва да е списък до 64 записа")
    out: list[str] = []
    for x in items:
        if not isinstance(x, str):
            raise ValueError("IP е низ")
        try:
            n = str(ipaddress.ip_network(x.strip(), strict=False))
        except ValueError:
            raise ValueError(f"невалиден IP/мрежа „{x}“")
        if n not in out:
            out.append(n)
    return out


def ip_allowed(allowed: list[str] | None, ip: str | None) -> bool:
    """Празен списък = без ограничение. Непознат IP при непразен списък → отказ."""
    if not allowed:
        return True
    if not ip:
        return False
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return any(a in ipaddress.ip_network(n, strict=False) for n in allowed)


def normalize_rate(v) -> int | None:
    if v in (None, 0):
        return None
    if not isinstance(v, int) or isinstance(v, bool) or v < 1 or v > RATE_MAX:
        raise ValueError(f"лимитът е цяло число 1–{RATE_MAX} заявки/мин")
    return v


def normalize_targets(items, scopes) -> list[str]:
    """Цели на write:outbound — само ако токенът има този обхват."""
    if not items:
        return []
    if "write:outbound" not in (scopes or []):
        raise ValueError("outbound_targets има смисъл само с обхват write:outbound")
    if not isinstance(items, (list, tuple)) or len(items) > 64 or not all(isinstance(x, str) and 0 < len(x) <= 64 for x in items):
        raise ValueError("outbound_targets: списък от имена до 64")
    return sorted(set(x.strip() for x in items))


def target_allowed(targets: list[str] | None, target: str | None) -> bool:
    """Празен списък = всички цели, които OutboundGateway позволява. Иначе целта трябва да е изброена."""
    return not targets or (target is not None and target in targets)


class RateLimiter:
    """Плъзгащ прозорец 60 s на токен. check() → (разрешено, секунди до освобождаване)."""

    def __init__(self, clock=time.monotonic):
        self._hits: dict[str, deque] = {}
        self._clock = clock
        self.rejected = 0

    def check(self, token_id: str, limit: int | None) -> tuple[bool, int]:
        if not limit:
            return True, 0
        now = self._clock()
        q = self._hits.setdefault(token_id, deque())
        while q and now - q[0] >= 60.0:
            q.popleft()
        if len(q) >= limit:
            self.rejected += 1
            return False, max(1, int(60 - (now - q[0])) + 1)
        q.append(now)
        return True, 0

    def forget(self, token_id: str) -> None:
        self._hits.pop(token_id, None)


LIMITER = RateLimiter()
