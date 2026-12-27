"""ФZ/3: матрицата между зоните → правила за СЪЩИЯ PolicyEngine (без дублиране).

Клетка (src, dst, action, params) става 1–2 `Rule` с match.src_zones/dst_zones:
  allow           → allow правило;
  deny            → deny (enforce);
  monitor         → deny в режим dry_run (брои would_deny, пакетът минава);
  params.allow_channels → допълнително allow правило за тези канали преди deny/monitor.
Специфичност: точна двойка (100) преди wildcard от едната страна (200) преди двата (300);
src/dst поддържат `*` и `bridge:*`. Няма съвпадение → allow (като във firewall „permit
по подразбиране" за непосочени двойки; опасните са в DEFAULTS)."""

from __future__ import annotations

from .classify import valid_zone
from ..policy.engine import Rule, STAGES
from ..policy.match import MeshMatch

ACTIONS = ("allow", "deny", "monitor")

# (src, dst, action, params, бележка)
DEFAULTS: list[tuple[str, str, str, dict, str]] = [
    ("bridge:*", "own", "deny", {}, "публичен брокер → наши гейтове"),
    ("bridge:*", "air", "deny", {}, "публичен брокер → радио ефир"),
    ("bridge:*", "internal", "deny", {}, "публичен брокер → вътрешен протокол"),
    ("external", "internal", "deny", {}, "чужд гейт/клиент → вътрешен протокол"),
    ("external", "air", "deny", {}, "чужд гейт → радио ефир"),
    ("iot", "air", "deny", {}, "IoT → радио ефир"),
    ("iot", "own", "deny", {}, "IoT → собствени гейтове"),
    # uplink към публичен брокер: само избрани канали. Начално е MONITOR (брои
    # would_deny), за да не спре съществуващи изходящи мостове при ъпгрейд;
    # администраторът го превключва на deny + allow_channels (ADR-011 §5).
    # №9: нов гейт в карантина — само наблюдение, нищо не се препраща
    ("quarantine", "bridge:*", "deny", {}, "карантина → публичен брокер"),
    ("quarantine", "air", "deny", {}, "карантина → радио ефир"),
    ("quarantine", "own", "deny", {}, "карантина → собствени гейтове"),
    ("quarantine", "internal", "deny", {}, "карантина → вътрешен протокол"),
    ("quarantine", "ha", "deny", {}, "карантина → Home Assistant"),
    ("quarantine", "iot", "deny", {}, "карантина → IoT"),
    ("own", "bridge:*", "monitor", {"allow_channels": []}, "uplink към публичен брокер (само избрани канали)"),
]


def validate_cell(src: str, dst: str, action: str, params: dict | None) -> dict:
    """→ чисти params; ValueError (→ 422)."""
    if not valid_zone(src):
        raise ValueError(f"непозната зона на източника „{src}“")
    if not valid_zone(dst):
        raise ValueError(f"непозната зона на дестинацията „{dst}“")
    if src == "air":
        raise ValueError("„air“ е само дестинация (изход към радиото)")
    if action not in ACTIONS:
        raise ValueError(f"action трябва да е един от {', '.join(ACTIONS)}")
    clean: dict = {}
    ac = (params or {}).get("allow_channels")
    if ac is not None:
        if not isinstance(ac, list) or len(ac) > 64 or not all(
                isinstance(x, str) and x.strip() and len(x) <= 64 for x in ac):
            raise ValueError("params.allow_channels е списък от канали (до 64 низа)")
        clean["allow_channels"] = [x.strip() for x in ac]
    return clean


def _priority(src: str, dst: str) -> int:
    wild = (("*" in src) + ("*" in dst))
    return 100 + 100 * wild


def build_rules(cells: list[dict]) -> list[Rule]:
    """cells: [{src_zone,dst_zone,action,params}] → правила за всеки етап."""
    out: list[Rule] = []
    seq = 0
    for c in cells:
        src, dst, act = c["src_zone"], c["dst_zone"], c["action"]
        params = c.get("params") or {}
        win = c.get("active") or None
        pr = _priority(src, dst)
        for stage in STAGES:
            base = f"zone:{src}>{dst}"
            m = MeshMatch(src_zones=[src], dst_zones=[dst])
            channels = params.get("allow_channels") or []
            if channels and act != "allow":
                seq += 1
                out.append(Rule(id=f"{base}:ch:{stage}", name=f"{base} канали", stage=stage,
                                action="allow",
                                match=MeshMatch(src_zones=[src], dst_zones=[dst], channels=channels),
                                priority=pr, seq=seq, window=win))
            seq += 1
            if act == "allow":
                out.append(Rule(id=f"{base}:{stage}", name=base, stage=stage, action="allow",
                                match=m, priority=pr, seq=seq, window=win))
            else:
                out.append(Rule(id=f"{base}:{stage}", name=base, stage=stage, action="deny",
                                match=m, priority=pr, seq=seq,
                                mode="enforce" if act == "deny" else "dry_run", window=win))
    return out


def cell_from_rule_id(rule_id: str) -> tuple[str, str]:
    """'zone:src>dst[:ch]:stage' → (src, dst)."""
    body = rule_id[5:]
    pair = body.split(":ch:")[0] if ":ch:" in body else body.rsplit(":", 1)[0]
    src, _, dst = pair.partition(">")
    return src, dst
