"""Грешка при проверка на данните → изречение за човека: кое поле и какво се очаква (вместо голо „невалидни данни“)."""
from __future__ import annotations

FIELDS = {
    "name": "име", "username": "потребител", "password": "парола", "new_password": "нова парола", "topic": "тема", "topic_template": "тема на изхода",
    "payload": "съдържание", "definition": "правило", "destinations": "изходи", "source": "източник", "topics": "теми", "conditions": "условия",
    "max_failures": "опити до заключване", "lock_minutes": "минути заключване", "min_length": "най-малка дължина", "priority": "приоритет", "url": "адрес",
    "hours": "часове", "text": "текст", "template": "шаблон", "actions": "действия", "trigger": "кога", "limits": "ограничения", "channel": "канал",
    "remote_host": "адрес на брокера", "remote_port": "порт", "rate_limit_per_min": "лимит в минута", "expires_at": "валиден до", "scopes": "обхвати", "keep": "брой архиви",
}


def _why(e: dict) -> str:
    c, k = e.get("ctx") or {}, str(e.get("type") or "")
    if k == "missing":
        return "липсва"
    if k in ("greater_than_equal", "greater_than"):
        return f"трябва да е {'поне' if k.endswith('equal') else 'над'} {c.get('ge', c.get('gt'))}"
    if k in ("less_than_equal", "less_than"):
        return f"трябва да е {'най-много' if k.endswith('equal') else 'под'} {c.get('le', c.get('lt'))}"
    if k == "string_too_short":
        n = c.get("min_length", 1)
        return "не може да е празно" if n == 1 else f"поне {n} знака"
    if k == "string_too_long":
        return f"най-много {c.get('max_length')} знака"
    if k == "too_short":
        return f"трябва поне {c.get('min_length', 1)}"
    if k == "too_long":
        return f"най-много {c.get('max_length')}"
    if k.startswith(("int_", "float_")):
        return "трябва да е число"
    if k.startswith("bool_"):
        return "да или не"
    if k.startswith(("datetime", "date_", "time_")):
        return "невалидна дата или час"
    if k.startswith("json"):
        return "невалиден JSON"
    if k in ("string_pattern_mismatch", "literal_error", "enum"):
        return "непозволена стойност"
    if k == "value_error":
        return str(e.get("msg") or "").removeprefix("Value error, ") or "невалидна стойност"
    return "невалидна стойност"


# част от мястото, която не е поле: откъде идва стойността и клонът при „число или текст“
_SKIP = {"body", "query", "path", "header", "cookie", "int", "str", "float", "bool", "dict", "list"}


def validation_text(errors) -> str:
    out: list[str] = []
    for e in list(errors)[:3]:
        loc = [p for p in (e.get("loc") or ()) if isinstance(p, str) and p not in _SKIP]
        field = FIELDS.get(loc[-1], loc[-1]) if loc else ""
        s = f"{field} — {_why(e)}" if field else _why(e)
        if s not in out:
            out.append(s)
    return "невалидни данни: " + "; ".join(out) if out else "невалидни данни"
