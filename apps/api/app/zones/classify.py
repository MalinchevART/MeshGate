"""ФZ/1: чист класификатор на трафика по зони (без I/O).

Зони: internal, own, external, quarantine (№9: нов гейт, само наблюдение), bridge:<id>, iot, ha, air (изход), core
(псевдо-зона „MeshGate" — приемникът на обикновения входящ трафик; не е в
матрицата, само се брои).

Две различни неща:
  * `classify()` → ИЗТОЧНИК на съобщението (src зона): кой го е публикувал;
  * `namespace_zone(topic)` → КЪДЕ СОЧИ темата (dst зона): nm/#, mg/events → internal,
    mg/ha, homeassistant → ha, други не-msh теми → iot, msh/… → core.
Пресичане (src ≠ dst и dst ≠ core) се проверява в матрицата, напр. външен
клиент, публикуващ в nm/#, е external → internal (по подразбиране deny).

Идентичност на публикуващия: MQTT потребителят идва от `mg_user` (user property,
поставя го EMQX message transformation — ADR-011). Ако липсва (mosquitto/без
EMQX) → класификация по темата и по гейт id („доверен гейт → own, иначе external")."""

from __future__ import annotations

from dataclasses import dataclass

ZONES = ("internal", "own", "external", "iot", "ha", "air", "quarantine")   # + bridge:<id>
CORE = "core"
SUITE_PREFIXES = ("nm/", "mg/events/", "mg/clean/")
HA_PREFIXES = ("mg/ha/", "homeassistant/")
IOT_PREFIX = "mg/iot/"
PLATFORM_ORIGINS = ("routing:", "system:", "alert:", "automation:", "out:")


def is_bridge_zone(z: str | None) -> bool:
    return bool(z) and z.startswith("bridge:")


def valid_zone(z: str) -> bool:
    """Име на зона за политиката: познатите, bridge:<id>, bridge:* и *."""
    return z in ZONES or z == "*" or z == "bridge:*" or (is_bridge_zone(z) and len(z) > 7)


def namespace_zone(topic: str) -> str:
    """Къде сочи темата (dst). msh/… е обикновеният входящ трафик → core."""
    t = topic or ""
    if t.startswith(SUITE_PREFIXES) or t in ("nm", "mg/events"):
        return "internal"
    if t.startswith(HA_PREFIXES) or t == "homeassistant":
        return "ha"
    if t.startswith("msh/") or t.startswith(("meshgate/", "deadletter/")):
        return CORE
    return "iot"


@dataclass
class Registry:
    """Какво знае класификаторът за средата (зарежда се от БД, виж runtime)."""

    trusted: dict[str, str | None]      # gateway_id(lower) → username на привързания креденшъл (или None)
    cred_kind: dict[str, str]           # username → client|suite|ha|iot|gateway
    quarantined: frozenset = frozenset()  # №9: gateway_id(lower) в активна карантина


@dataclass
class Classification:
    zone: str            # източник
    dst: str             # къде сочи темата
    basis: str           # origin|credential|gateway|topic|default
    spoofed: bool = False   # доверен гейт id, публикуван от друг креденшъл


def classify(topic: str, *, username: str | None = None, origin: str | None = "local",
             gateway_id: str | None = None, reg: Registry | None = None) -> Classification:
    reg = reg or Registry({}, {})
    dst = namespace_zone(topic)
    origin = origin or "local"
    if origin.startswith("bridge:"):
        return Classification(origin, dst, "origin")
    if origin.startswith("ha:"):
        return Classification("ha", dst, "origin")
    if origin.startswith(PLATFORM_ORIGINS):
        return Classification("internal", dst, "origin")
    kind = reg.cred_kind.get(username) if username else None

    if (topic or "").startswith(("meshgate/", "deadletter/")):
        return Classification("internal", dst, "topic")   # платформени изходи
    if dst == "internal":
        if username is None:
            return Classification("internal", dst, "topic")     # без идентичност: разчитаме на ACL
        if kind == "suite":
            return Classification("internal", dst, "credential")
        return Classification("external", dst, "credential")    # чужд клиент в нашето пространство
    if dst == "ha":
        if username is None or kind in ("ha", "suite"):
            return Classification("ha", dst, "credential" if username else "topic")
        return Classification("external", dst, "credential")
    if dst == "iot":
        if kind == "suite":
            return Classification("internal", dst, "credential")
        return Classification("iot", dst, "topic")
    # msh/… и платформените теми: гейт
    if kind == "suite":
        return Classification("internal", dst, "credential")
    gw = (gateway_id or "").lower()
    if gw and gw in reg.quarantined and gw not in reg.trusted:
        return Classification("quarantine", dst, "quarantine")   # №9: само наблюдение, без препращане
    if gw and gw in reg.trusted:
        bound = reg.trusted[gw]
        if username is None or bound is None or username == bound:
            return Classification("own", dst, "credential" if username else "gateway")
        return Classification("external", dst, "credential", spoofed=True)
    return Classification("external", dst, "gateway" if gw else "default")
