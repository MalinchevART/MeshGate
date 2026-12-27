"""Кой е ретранслаторът зад байта `relay_node`.

Във въздуха пътува само ПОСЛЕДНИЯТ байт от номера на възела, който е излъчил копието (0x00 се праща
като 0xFF). Един байт може да е на няколко възела, затова името се извежда за всеки гейт поотделно:
гейт, който чува ретранслатора, го чува пряко и когато той праща свои пакети. Ред:
  1. точно един възел с този байт, чут пряко от същия гейт → той е;
  2. няколко чути пряко → не се избира, остава байтът със списък на възможните;
  3. нито един чут пряко, но в мрежата има само един с този байт → той е;
  4. иначе → байтът със списък на възможните.
CLIENT_MUTE не препредава и никога не е кандидат."""
from __future__ import annotations

from typing import Iterable, Mapping

from .common import node_hex

MUTE = 1
ROUTER_ROLES = (2, 3, 4, 11)            # ROUTER, ROUTER_CLIENT, REPEATER, ROUTER_LATE


def last_byte(node: int) -> int:
    return (node & 0xFF) or 0xFF


class Resolver:
    """direct: (гейт, възел), чути пряко (хоп 0); nodes: всички чути възли; roles: възел → роля."""

    def __init__(self, direct: Iterable[tuple[str, int]], nodes: Iterable[int], roles: Mapping[int, int | None]):
        self.roles = roles
        self._near: dict[tuple[str, int], set[int]] = {}
        self._all: dict[int, set[int]] = {}
        self._memo: dict[tuple[str, int], str] = {}
        self.candidates: dict[str, set[int]] = {}      # „byte:58“ → възможните възли
        for n in nodes:
            if roles.get(n) != MUTE:
                self._all.setdefault(last_byte(n), set()).add(n)
        for gw, n in direct:
            if roles.get(n) != MUTE:
                self._near.setdefault((gw, last_byte(n)), set()).add(n)

    def subject(self, gw: str, byte: int) -> str:
        key = (gw, byte)
        got = self._memo.get(key)
        if got is not None:
            return got
        near, known = self._near.get(key, set()), self._all.get(byte, set())
        pick = near if near else known
        if len(pick) == 1:
            out = node_hex(next(iter(pick)))
        else:
            out = f"byte:{byte:02x}"
            self.candidates.setdefault(out, set()).update(pick)
        self._memo[key] = out
        return out

    def possible(self, subject: str) -> list[int]:
        """Възможните възли зад байт, рутерите отпред."""
        return sorted(self.candidates.get(subject, ()), key=lambda n: (self.roles.get(n) not in ROUTER_ROLES, n))
