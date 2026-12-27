"""Етап 5: филтър в ЯДРОТО — „спри канал X от точка/възел Y, в посока“ (случаят Турну-Мъгуреле).

Различно от филтъра на точката (етап 2): той е на периметъра (какво приема точката);
филтърът в ядрото е за трафик, който ВЕЧЕ е влязъл — спира само един канал от един
източник, останалият трафик на източника продължава (България от същия гейт минава).

Източник (src_kind):
  gateway — гейт (!hex), откъдето и да влиза (пряко, през външен мост)
  node    — възел (подател на пакета)
Посока (to):
  all          — в ядрото: каналът от източника не стига до никого        → stage core
  bridge:<id>  — само към външен мост Z: другаде продължава               → stage egress
                 (проверява се при изпращане към моста; гейтът се взема от темата;
                  възел като източник не се вижда при изпращане → не се поддържа)
  air:<гейт>   — само към ефира през гейт Z (етап 6): пренасочването не пренася канала
                 от източника към Z; другаде продължава                     → stage egress
Към локален мост — правата на акаунта (етап 4).
Действие: само „спри“ (deny); по подразбиране в наблюдение."""
from __future__ import annotations

import re

SRC_KINDS = ("gateway", "node")
_GW = re.compile(r"^![0-9a-f]{8}$")


def norm_node(v: str | int) -> int:
    if isinstance(v, int):
        n = v
    else:
        s = str(v).strip().lower()
        n = int(s[1:], 16) if s.startswith("!") else int(s, 16) if re.fullmatch(r"[0-9a-f]{1,8}", s) else int(s)
    if not 0 < n < 2 ** 32:
        raise ValueError("възелът е !hex8 или число 1..2^32")
    return n


def translate_core(src_kind: str, src: str, channels: list[str], to: str = "all") -> tuple[str, dict, dict]:
    """→ (stage, match, source) за filter_rules. source е нормализираният източник за origin_context."""
    if src_kind not in SRC_KINDS:
        raise ValueError("източникът е gateway или node")
    chans = [c.strip() for c in (channels or []) if c and c.strip()]
    if not chans:
        raise ValueError("избери поне един канал — филтърът в ядрото спира канал, не целия източник")
    if len(chans) > 16:
        raise ValueError("най-много 16 канала в едно правило")
    if src_kind == "gateway":
        gw = str(src).strip().lower()
        if not gw.startswith("!"):
            gw = "!" + gw
        if not _GW.match(gw):
            raise ValueError("гейтът е !hex8, напр. !a1b2c3d4")
        source = {"kind": "gateway", "id": gw}
        who = {"gateway_ids": [gw]}
    else:
        n = norm_node(src)
        source = {"kind": "node", "id": f"!{n:08x}", "num": n}
        who = {"from_nodes": [n]}
    if to == "all":
        return "core", {**who, "channels": chans}, source
    if to.startswith("bridge:") and len(to) > 7:
        if src_kind == "node":
            raise ValueError("към мост се спира само по гейт — подателят не се вижда при изпращане към моста")
        return "egress", {"dst_zones": [to], **who, "channels": chans}, source
    if to.startswith("air:"):
        gz = to[4:].strip().lower()
        if not gz.startswith("!"):
            gz = "!" + gz
        if not _GW.match(gz):
            raise ValueError("гейтът към ефира е !hex8")
        return "egress", {"dst_zones": [f"air:{gz}"], **who, "channels": chans}, source
    raise ValueError("посоката е all, bridge:<id> или air:<гейт>")


def core_name(source: dict, channels: list[str], to_label: str | None) -> str:
    who = ("гейт " if source["kind"] == "gateway" else "възел ") + source["id"]
    dst = f" → само към {to_label}" if to_label else " (в ядрото)"
    return f"Спри канал {', '.join(channels)} от {who}{dst}"[:96]
