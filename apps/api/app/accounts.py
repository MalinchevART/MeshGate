"""Кой какво може с чужд акаунт (решение на собственика, 25.12.2026). Чисти функции.

Стълбата: само четене < оператор < администратор. Прекъсва и блокира се само по-ниско стъпало; равен не пипа равен.
Над всички е спасителният вход (app/rescue), който не е акаунт в тази таблица и работи само на самия компютър."""

from __future__ import annotations

RANK = {"viewer": 0, "operator": 1, "admin": 2}


def outranks(actor: str, target: str) -> bool:
    return RANK.get(actor, -1) > RANK.get(target, 99)


def can_stop(actor_id: str, actor: str, target_id: str, target: str) -> bool:
    """Прекъсване на сесия: своята винаги, чужда — само на по-ниско стъпало."""
    return str(actor_id) == str(target_id) or outranks(actor, target)


def password_refusal(actor: str, target: str, target_sessions: int) -> str | None:
    """Защо чуждата парола не може да се смени; None = може. Администратор на администратор — само ако другият не е влязъл."""
    if outranks(actor, target):
        return None
    if actor == target == "admin":
        return None if target_sessions == 0 else "администраторът е влязъл в момента; паролата му се сменя само от спасителния вход"
    return "акаунтът е на твоето ниво или над него"
