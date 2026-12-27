"""№13: съветници за първо свързване (гейт, мост, Home Assistant, n8n, Telegram).
Чиста логика: от „факти“ (събрани от маршрута) → стъпки с живо състояние. Първата стъпка, която още не е
изпълнена, е „текуща“; последната — „чакам първи пакет…“ — се затваря, когато реалният трафик пристигне."""
from __future__ import annotations

KINDS = ("gateway", "bridge", "ha", "n8n", "telegram")

STEPS: dict[str, tuple[str, ...]] = {
    "gateway": ("broker", "credential", "first_packet"),
    "bridge": ("exists", "enabled", "connected", "first_packet"),
    "ha": ("enabled", "credential", "connected", "entities"),
    "n8n": ("reachable", "mqtt_user", "token", "event"),
    "telegram": ("channel", "enabled", "sent"),
}


def evaluate(kind: str, facts: dict) -> dict:
    """facts[<стъпка>] = истина/лъжа; facts["first"] = {"gateway"|"from"|...} при първия пакет (по избор)."""
    if kind not in STEPS:
        raise ValueError(kind)
    steps, current = [], None
    for sid in STEPS[kind]:
        done = bool(facts.get(sid))
        if not done and current is None:
            current = sid
        steps.append({"id": sid, "done": done, "current": sid == current})
    return {"kind": kind, "steps": steps, "done": current is None, "current": current,
            "first": facts.get("first") if facts.get("first_packet") else None}
