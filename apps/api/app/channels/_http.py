"""Малки HTTP помощници на адаптерите: грешки без адрес/тайни, но с разбираема причина."""

from __future__ import annotations

import re

_SNIP_MASKS = [re.compile(p, re.I) for p in (r"(token|key|secret|sig|password)[\"'=: ]+[^\s\"'&,}]{6,}",)]


def raise_for_status_safe(r) -> None:
    """Като httpx raise_for_status(), но БЕЗ URL-а в съобщението: той носи тайни
    (Telegram токен в пътя, apikey, webhook токени), а грешката се пази в журнала."""
    if not r.is_success:
        raise RuntimeError(f"HTTP {r.status_code} от {r.url.host}")


def snippet(r, n: int = 140) -> str:
    """Кратък откъс от тялото на отговора (обикновено причината: „invalid_token“,
    „channel_not_found“…), с изрязани тайно-подобни стойности."""
    try:
        s = " ".join((r.text or "").split())[:n]
    except Exception:
        return ""
    for rx in _SNIP_MASKS:
        s = rx.sub(lambda m: m.group(1) + "=***", s)
    return s


def check(r, who: str) -> None:
    """Неуспех → `<who>: HTTP 401 от host: <причина>`; без пълния адрес."""
    if r.is_success:
        return
    sn = snippet(r)
    raise RuntimeError(f"{who}: HTTP {r.status_code} от {r.url.host}" + (f" — {sn}" if sn else ""))
