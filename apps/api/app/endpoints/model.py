"""Точка на връзка — чист модел (без I/O).

Точката е всяко място, през което трафик влиза в MeshGate или излиза от него.
Видове (ниво 2 на йерархията):
  gateway        — Meshtastic нод с интернет, пише направо в нашия брокер
  local_bridge   — софтуер от комплекта (MeshControl, Окото, Вигито…), suite акаунт
  remote_bridge  — външен MQTT сървър (bridge_configs)
  iot            — резерв за бъдещето (ниво 7), още не се попълва

Стълбата на доверието 0–7 = зони на защитна стена: 0–3 вътрешна (доверена),
4 DMZ (полудоверена), 5–7 външна (недоверена). Не са видове устройства —
устройството само получава ниво по подразбиране; администраторът го мести.
"""

from __future__ import annotations

KINDS = ("gateway", "local_bridge", "remote_bridge", "iot")

LEVELS: dict[int, str] = {
    # нивата са ЗОНИ на защитна стена, не видове устройства; устройствата само
    # получават ниво по подразбиране (default_trust) и могат да се местят
    0: "core",                 # ядрото на MeshGate — не е точка
    1: "inside_high",
    2: "inside",
    3: "inside_limited",
    4: "dmz",
    5: "outside_known",
    6: "outside_untrusted",
    7: "outside_unknown",
}

ZONE_BAND = {0: "inside", 1: "inside", 2: "inside", 3: "inside", 4: "dmz", 5: "outside", 6: "outside", 7: "outside"}

# продукти от комплекта: заключеният софтуер (MeshControl) стои по-високо от свободния
LOCKED_PRODUCTS = ("meshcontrol",)


def default_trust(kind: str, *, gateway_trust: str | None = None, has_credential: bool = False,
                  product: str | None = None, bridge_role: str | None = None, owner: str | None = None) -> int:
    """Нивото, което системата предлага за точката. owner = отговорът на „Чий е?“."""
    if owner and kind == "gateway":
        return {"mine": 1, "friend": 3, "unknown": 4, "public": 6}[owner]
    if owner and kind == "remote_bridge":
        return {"mine": 3, "friend": 5, "unknown": 6, "public": 6}[owner]
    if owner and kind == "local_bridge" and owner != "mine":
        return {"friend": 3, "unknown": 4, "public": 6}[owner]
    if kind == "gateway":
        # доверен гейт = собствен акаунт, привързан към гейта (Ф5); иначе общ акаунт
        return 1 if (gateway_trust == "trusted" and has_credential) else 4
    if kind == "local_bridge":
        return 2 if (product or "").lower() in LOCKED_PRODUCTS else 3
    if kind == "remote_bridge":
        return 5 if bridge_role == "peer" else 6
    return 7


def valid_level(level: int) -> bool:
    """Точка може да е на 1..7 (0 е само ядрото)."""
    return isinstance(level, int) and not isinstance(level, bool) and 1 <= level <= 7


def zone_of(kind: str, ref_id: str, *, gateway_trust: str | None = None,
            quarantine_state: str | None = None) -> str:
    """Зоната на точката — изчислена, както я определя класификаторът (app/zones/classify.py)."""
    if kind == "remote_bridge":
        return f"bridge:{ref_id}"
    if kind == "local_bridge":
        return "internal"
    if kind == "iot":
        return "iot"
    if gateway_trust == "trusted":
        return "own"
    if quarantine_state == "active":
        return "quarantine"
    return "external"


def account_of(credential_id) -> str:
    """„own“ = собствен (личен) акаунт; „common“ = общ публичен акаунт."""
    return "own" if credential_id else "common"


LIVE_WINDOW_S = 30 * 60      # „чува се сега" = чут през последните 30 минути


def is_live(last_seen, now) -> bool:
    """Състоянието се смята от last_seen на едно място (не се пази)."""
    if last_seen is None:
        return False
    return (now - last_seen).total_seconds() <= LIVE_WINDOW_S


IDLE_WINDOW_S = 24 * 3600    # тих, но чут през последното денонощие


def state_of(last_seen, now) -> str:
    """LIVE (≤30 мин) · IDLE (≤24 ч) · SILENT (по-отдавна или никога). Смята се на едно място."""
    if last_seen is None:
        return "silent"
    age = (now - last_seen).total_seconds()
    return "live" if age <= LIVE_WINDOW_S else "idle" if age <= IDLE_WINDOW_S else "silent"
