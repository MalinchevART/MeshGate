"""nm.entity.v1 — общо име/кратко име/цветови слот за обект на комплекта (№6).

Правило за цветовия слот (идентично с web/src/core/colors.ts `entityColorIndex`):
    slot = FNV-1a-32( UTF-16 кодови единици на  "<kind>:<id>" ) % 12 + 1      → 1..12
Слотът се мапва от всеки продукт на неговата палитра (--cat-1..--cat-12 в MeshGate).
kind ∈ node | gateway | bridge | channel | zone | filter; за нод id е `!xxxxxxxx` (малки букви)."""
from __future__ import annotations

CAT_COUNT = 12
FNV_OFFSET = 0x811C9DC5
FNV_PRIME = 0x01000193


def hash32(s: str) -> int:
    h = FNV_OFFSET
    b = s.encode("utf-16-le")
    for i in range(0, len(b), 2):
        h ^= b[i] | (b[i + 1] << 8)          # charCodeAt = UTF-16 кодова единица
        h = (h * FNV_PRIME) & 0xFFFFFFFF
    return h


def color_slot(kind: str, ident: str) -> int:
    return hash32(f"{kind}:{ident}") % CAT_COUNT + 1
