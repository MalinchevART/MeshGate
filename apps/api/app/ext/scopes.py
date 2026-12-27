"""Обхвати (scopes) на API токените. Чиста логика — без I/O, лесна за тестване.

`read:*` е единственият заместващ запис: покрива всички read:… обхвати. Записващите обхвати
(write:filters, write:notify, write:names) и events:subscribe НИКОГА не се пораждат от заместител —
дават се изрично."""
from __future__ import annotations

READ_SCOPES = ("read:packets", "read:nodes", "read:gateways", "read:bridges", "read:analytics", "read:zones", "read:names", "read:critical")
WRITE_SCOPES = ("write:filters", "write:anomalies", "write:notify", "write:names")
EVENT_SCOPES = ("events:subscribe",)
ALL_SCOPES = READ_SCOPES + WRITE_SCOPES + EVENT_SCOPES
WILDCARD_READ = "read:*"
DEFAULT_SCOPES = [WILDCARD_READ]          # токени без явни обхвати (обратна съвместимост)

SCOPE_HELP = {
    "read:packets": "пакети, „чут от“ (heard), курсорно страниране",
    "read:nodes": "възли, атрибути с източник/доверие, пътища",
    "read:gateways": "гейтове (доверие, зона, броячи)",
    "read:bridges": "мостове (здраве, броячи на защитите)",
    "read:analytics": "метрики и аномалии",
    "read:zones": "потоци между зоните",
    "read:names": "общи имена, кратки имена и цветови слот на нодове (nm.entity.v1)",
    "read:critical": "критични събития и здраве на Гейта (само четене)",
    "write:anomalies": "потвърждаване (ack) на аномалия — запис, не се поражда от read:*",
    "write:notify": "изпращане на известие през каналите на Гейта (POST /v1/ext/notify) — запис в журнала на доставките",
    "write:names": "локален прякор на нод (PUT /v1/ext/names) — само в Гейта, никога в mesh; с одит",
    "write:filters": "чернова на филтър от контекст и активиране",
    "events:subscribe": "WebSocket /v1/ext/ws (канали според read: обхватите)",
}


def normalize_scopes(scopes) -> list[str]:
    """Проверява и подрежда списък с обхвати; ValueError при непознат запис."""
    if scopes is None:
        return list(DEFAULT_SCOPES)
    if not isinstance(scopes, (list, tuple, set)):
        raise ValueError("scopes трябва да е списък")
    out: list[str] = []
    for s in scopes:
        if not isinstance(s, str):
            raise ValueError("обхватите са низове")
        s = s.strip()
        if s != WILDCARD_READ and s not in ALL_SCOPES:
            raise ValueError(f"непознат обхват „{s}“")
        if s not in out:
            out.append(s)
    return out


def has_scope(granted, need: str) -> bool:
    """Истина, ако `granted` (списък) дава `need`. read:* покрива read:<всичко>."""
    if not granted:
        return False
    g = set(granted)
    if need in g:
        return True
    return need.startswith("read:") and WILDCARD_READ in g


def expand(granted) -> list[str]:
    """Явен списък (без заместител) — за показване на клиента."""
    out = []
    for s in ALL_SCOPES:
        if has_scope(granted, s):
            out.append(s)
    return out
