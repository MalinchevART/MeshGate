"""Ф4: downlink firewall — кои изходящи теми са „към радиото".

Downlink = тема `msh/<…>/2/(e|json)/<канал>/<гейт>`: брокерът я връща към
гейта, който я предава по ефира. Шаблоните (с `+`, `#`, `{placeholder}`) се
смятат за downlink, ако МОГАТ да съвпаднат с такава тема (консервативно)."""

from __future__ import annotations

import re

_PLACEHOLDER = re.compile(r"\{[^}]*\}")


def probe(topic_template: str) -> str:
    """Шаблон на дестинация → MQTT шаблон ({x} → +)."""
    return _PLACEHOLDER.sub("+", topic_template or "")


def downlink_channel(topic: str) -> tuple[bool, str | None]:
    """(е ли възможно downlink, канал ако е известен)."""
    t = probe(topic).split("/")
    if not t or t[0] != "msh":
        return False, None
    if len(t) > 1 and t[1] == "#":
        return True, None
    for i in range(1, len(t) - 1):
        a, b = t[i], t[i + 1]
        if t[i] == "#":
            return (not any(x in ("stat", "map", "c") for x in t[:i])), None
        if a in ("2", "+") and b in ("e", "json", "+"):
            # a=='+' и b=='+' е твърде широко само ако няма нищо след него
            if a == "+" and b == "+" and i + 2 >= len(t):
                continue
            ch = t[i + 2] if i + 2 < len(t) else None
            if ch in ("+", "#"):
                ch = None
            return True, ch
    if t[-1] == "#":
        return (not any(x in ("stat", "map", "c") for x in t[:-1])), None
    return False, None


def radio_command_topic(topic: str) -> bool:
    """Командна тема на гейт: <корен>/2/json/mqtt/… — firmware-ът изпълнява оттам `sendtext` (говори в ефира).
    Коренът може да е всякакъв (не само msh). Обикновените /2/e/ и /2/json/<канал>/ НЕ са команди."""
    t = (topic or "").split("/")
    return any(t[i:i + 3] == ["2", "json", "mqtt"] for i in range(len(t) - 2))


def mesh_topic(topic: str) -> bool:
    """Темите на Meshtastic. Пакет, писан там, стига до радиото, затова програмата сама не пише в тях."""
    t = (topic or "").strip().lstrip("/").lower()
    return t == "msh" or t.startswith("msh/")


def egress_violation(rules, topic: str, now: float | None = None) -> str | None:
    """None ако темата не е downlink или има изрично enforce allow правило
    (stage=egress); иначе текст на отказа (→ 422)."""
    from .engine import egress_allows

    is_dl, channel = downlink_channel(topic)
    if not is_dl:
        return None
    if egress_allows(rules, probe(topic), channel, now) is not None:
        return None
    return (f"downlink firewall: темата „{topic}“ е към радиото (msh/…/2/e|json/…) — "
            "забранена, докато няма изрично правило stage=egress, action=allow (enforce), "
            "което я покрива (Филтри → egress allow)")


def downlink_violation(topic: str) -> str | None:
    """№4: към локалния брокер downlink (msh/…/2/e|json/…) никога не се праща оттук — egress allow тук
    не отваря път. None ако темата не е downlink."""
    is_dl, _ch = downlink_channel(topic)
    if not is_dl:
        return None
    return (f"downlink: темата „{topic}“ е към радиото (msh/…/2/e|json/…) — директно "
            "публикуване не се допуска")


# Темите, с които частите на Гейта говорят помежду си: копията с акаунта на подателя (mg/stamped — доверието по
# точка стъпва на тях), пулсът на приемника, събитията, ключът за спиране на изхода (meshgate/gate/…/set), центърът.
SERVICE_PREFIXES = ("mg/stamped", "mg/ingest", "mg/events", "mg/clean", "mg/testnet", "meshgate/gate", "nm", "mesh/emul")


def service_violation(topic: str) -> str | None:
    """Ръчно/външно публикуване: служебна тема, $-тема или шаблон с + и # не се допуска."""
    t = (topic or "").strip()
    if not t or "+" in t or "#" in t or t.startswith(("$", "/")) or "\x00" in t:
        return "темата за публикуване трябва да е точна, без +, # и $"
    if mesh_topic(t):
        return "в темите на Meshtastic (msh/…) не се публикува оттук: съобщението би стигнало до радиото"
    if any(t == p or t.startswith(p + "/") for p in SERVICE_PREFIXES):
        return f"темата „{t}“ е служебна за MeshGate — не се публикува отвън"
    return None
