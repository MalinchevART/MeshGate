"""Етап 2 (+6): филтър в точка и посока — превод към двигателя (чисто, без I/O).

Посоката е част от закачането, не свойство на правилото: един и същ избор
„канал София, спри“ означава различни неща навътре и навън.
  in  — от точката към нас (трафикът, който тя внася)
  out — от нас към точката (каквото ѝ изпращаме)

Поддържано в етап 2 (двигателят го прилага истински):
  gateway       in        → core   + gateway_ids
  remote_bridge in        → edge   + bridge_ids
  remote_bridge out       → egress + dst_zones=[bridge:<id>] (само по канал)
  local_bridge  in        → core   + usernames=[личният акаунт]   (етап 4)
Не е филтър:
  local_bridge  out       — какво чете локалният мост решават правата на акаунта (ACL в брокера)
  gateway       out       → egress + dst_zones=[air:<гейт>] (само по канал)   (етап 6)
                            проверява се в OutboundGateway — единственият изход към ефира""" 
from __future__ import annotations

DIRECTIONS = ("in", "out")
ACTIONS_IN = ("deny", "allow", "rate")
ACTIONS_OUT = ("deny", "allow")


class ViaAccount(ValueError):
    """Посоката не се управлява с филтър, а с правата на акаунта (ACL в брокера)."""


class NotYet(ValueError):
    """Комбинацията (вид точка, посока) идва в по-късен етап."""

    def __init__(self, stage_no: int, why: str):
        super().__init__(why)
        self.stage_no = stage_no


def supported(kind: str, direction: str) -> tuple[bool, int | None, str | None]:
    """(поддържано?, в кой етап идва, защо) — за интерфейса."""
    try:
        translate(kind, "x", direction, {"channels": ["x"]}, "deny")
        return True, None, None
    except NotYet as e:
        return False, e.stage_no, str(e)
    except ViaAccount as e:
        return False, None, str(e)
    except ValueError:
        return True, None, None


def translate(kind: str, ref_id: str, direction: str, what: dict, action: str) -> tuple[str, dict]:
    """(вид, ref, посока, какво, действие) → (stage, match) за filter_rules.
    what: {channels?, portnums?, from_nodes?} — празно = целият трафик на точката.
    За local_bridge ref е MQTT потребителят на личния акаунт (не id-то на реда)."""
    if direction not in DIRECTIONS:
        raise ValueError("посоката трябва да е in или out")
    if kind == "local_bridge" and direction == "out":
        raise ViaAccount("Какво получава локалният мост решават правата на акаунта му — "
                         "карта „Акаунт и права“ → „Може да чете“.")
    if kind == "iot":
        raise NotYet(8, "IoT точките са за бъдещето.")
    what = {k: list(v) for k, v in (what or {}).items() if v}
    unknown = set(what) - {"channels", "portnums", "from_nodes"}
    if unknown:
        raise ValueError("непознати полета: " + ", ".join(sorted(unknown)))
    if direction == "in":
        if action not in ACTIONS_IN:
            raise ValueError("навътре действието е deny, allow или rate")
        if kind == "gateway":
            return "core", {"gateway_ids": [ref_id.lower()], **what}
        if kind == "remote_bridge":
            return "edge", {"bridge_ids": [ref_id], **what}
        if kind == "local_bridge":
            return "core", {"usernames": [ref_id], **what}
    else:
        if action not in ACTIONS_OUT:
            raise ValueError("навън действието е deny или allow")
        if not what.get("channels"):
            raise ValueError("навън се филтрира по канал — избери поне един канал")
        if set(what) - {"channels"}:
            raise ValueError("навън се филтрира само по канал (типът и подателят не се виждат при изпращане)")
        if kind == "gateway":
            return "egress", {"dst_zones": [f"air:{ref_id.lower()}"], "channels": what["channels"]}
        return "egress", {"dst_zones": [f"bridge:{ref_id}"], "channels": what["channels"]}
    raise ValueError(f"непознат вид точка: {kind}")


def is_point_out(stage: str, dst_zones) -> bool:
    """Правило „навън към точка“ — проверява се само при изпращане към нея:
    bridge:<id> — към външен мост; air:<гейт> — към ефира през гейт (етап 6)."""
    return stage == "egress" and any((str(z).startswith("bridge:") and z != "bridge:*") or str(z).startswith("air:")
                                     for z in (dst_zones or []))


def auto_name(direction: str, action: str, point: str, what: dict) -> str:
    verb = {"deny": "Спри", "allow": "Пусни", "rate": "Ограничи"}.get(action, action)
    arrow = "↓ от" if direction == "in" else "↑ към"
    parts = []
    if what.get("channels"):
        parts.append("канал " + ", ".join(what["channels"]))
    if what.get("portnums"):
        parts.append("тип " + ", ".join(str(x) for x in what["portnums"]))
    if what.get("from_nodes"):
        parts.append("от " + ", ".join(str(x) for x in what["from_nodes"]))
    body = ", ".join(parts) if parts else "целия трафик"
    return f"{verb} {body} {arrow} {point}"[:96]
