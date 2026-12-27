"""№25: „Парк“ — разпределение на нодовете по версия на фърмуера, хардуер и роля (от NODEINFO/MAP_REPORT)
+ подсказки: „стар фърмуер“ и „ROUTER в гъст район“. Чиста логика (без I/O) — unit тестове."""
from __future__ import annotations

import math
import re
from collections import Counter

ROUTER_ROLES = (2, 3, 11)           # ROUTER, ROUTER_CLIENT, ROUTER_LATE
LAG_MINORS = 2                      # „стар“: поне 2 минорни версии зад най-новата (или по-стара главна)
DENSE_N = 10                        # повече от толкова други нода в радиуса = гъст район
DENSE_KM = 3.0
EXAMPLES = 20
_FW = re.compile(r"^v?(\d+)\.(\d+)(?:\.(\d+))?")


def parse_fw(s) -> tuple[int, int, int] | None:
    m = _FW.match(str(s or "").strip())
    return (int(m[1]), int(m[2]), int(m[3] or 0)) if m else None


def _km(a, b) -> float:
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 12742 * math.asin(min(1.0, math.sqrt(h)))


def _dist(counter: Counter, total: int, label=lambda k: k) -> list[dict]:
    return [{"key": "?" if k is None else str(k), "label": label(k), "count": n, "share": round(n / total, 4) if total else 0.0}
            for k, n in sorted(counter.items(), key=lambda kv: (-kv[1], str(kv[0])))]


def latest_version(versions: Counter) -> tuple[int, int, int] | None:
    """Най-новата версия, която има поне 2 нода (един подправен/тестов нод не я определя); иначе най-новата изобщо."""
    vs = [v for v in versions if v is not None]
    if not vs:
        return None
    multi = [v for v in vs if versions[v] >= 2]
    return max(multi or vs)


def is_old(v, latest) -> bool:
    return bool(v and latest and (v[0] < latest[0] or (v[0] == latest[0] and latest[1] - v[1] >= LAG_MINORS)))


def build(rows: list[dict], hw_names: dict, role_names: dict, dense_n: int = DENSE_N, dense_km: float = DENSE_KM) -> dict:
    """rows: node_id, firmware, hw_model, role, lat, lng (последните три/две могат да са None)."""
    total = len(rows)
    fw = Counter(parse_fw(r.get("firmware")) for r in rows)
    hw = Counter(r.get("hw_model") for r in rows)
    ro = Counter(r.get("role") for r in rows)
    latest = latest_version(fw)
    old = [r["node_id"] for r in rows if is_old(parse_fw(r.get("firmware")), latest)]
    pos = [(r["node_id"], (r["lat"], r["lng"])) for r in rows if r.get("lat") is not None and r.get("lng") is not None]
    dense: list[dict] = []
    for r in rows:
        if r.get("role") not in ROUTER_ROLES or r.get("lat") is None or r.get("lng") is None:
            continue
        me = (r["lat"], r["lng"])
        near = sum(1 for nid, p in pos if nid != r["node_id"] and abs(p[0] - me[0]) < 0.1 and _km(me, p) <= dense_km)
        if near >= dense_n:
            dense.append({"node": r["node_id"], "near": near, "role": role_names.get(r["role"], str(r["role"]))})
    dense.sort(key=lambda d: -d["near"])
    hints = []
    if old:
        hints.append({"kind": "old_firmware", "count": len(old), "nodes": old[:EXAMPLES],
                      "latest": ".".join(map(str, latest)) if latest else None})
    if dense:
        hints.append({"kind": "router_dense", "count": len(dense), "nodes": [d["node"] for d in dense[:EXAMPLES]],
                      "items": dense[:EXAMPLES], "radius_km": dense_km, "near_min": dense_n})
    unk = fw.get(None, 0)
    if total and unk / total >= 0.5:
        hints.append({"kind": "firmware_unknown", "count": unk, "nodes": []})
    return {
        "total": total, "latest": ".".join(map(str, latest)) if latest else None,
        "firmware": _dist(Counter({(".".join(map(str, k)) if k else "?"): n for k, n in fw.items()}), total),
        "hardware": _dist(hw, total, lambda k: hw_names.get(k, f"#{k}") if k is not None else "?"),
        "role": _dist(ro, total, lambda k: role_names.get(k, f"#{k}") if k is not None else "?"),
        "hints": hints,
    }
