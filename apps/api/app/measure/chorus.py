"""Идея 9 — възли в хор: маяци, които говорят в едни и същи секунди.

След спиране на тока възлите тръгват заедно и таймерите им остават в една фаза: пакетите им се застъпват на всеки
интервал, с дни. Два маяка са в един глас, ако поне SHARE от ударите на по-рядкия попадат до W секунди от удар на
другия и поне един гейт чува и двата. Два възела с еднакъв интервал пазят отстоянието си, затова в голяма мрежа малки
групи се събират и случайно: показва се само група, каквато случайно се очаква под CHANCE пъти (by_chance).
Гледат се само последните RECENT часа — след рестарт хорът изчезва от екрана до ден и половина."""
from __future__ import annotations

import math
from bisect import bisect_left
from typing import Mapping

from .common import median, node_hex

RECENT_S = 36 * 3600.0
W = 10.0
W_SHARE = 0.02
MIN_MATCH = 5
SHARE = 0.6
MIN_NODES = 3
CHANCE = 0.05


def _near(ts: list[float], t: float) -> float | None:
    j = bisect_left(ts, t)
    c = [ts[k] - t for k in (j - 1, j) if 0 <= k < len(ts)]
    return min(c, key=abs) if c else None


def judge(series: list[Mapping], until: float) -> tuple[list[dict], dict]:
    """series — от beacons.series: node, period, beats [(време, гейтове)]."""
    ss = []
    for s in series:
        b = [x for x in s["beats"] if x[0] >= until - RECENT_S]
        if len(b) >= MIN_MATCH:
            ss.append({"node": s["node"], "period": s["period"], "ts": [x[0] for x in b],
                       "gws": frozenset().union(*(x[1] for x in b))})
    up = list(range(len(ss)))

    def root(i: int) -> int:
        while up[i] != i:
            up[i] = up[up[i]]
            i = up[i]
        return i

    for i, a in enumerate(ss):
        for j in range(i + 1, len(ss)):
            b = ss[j]
            if a["node"] == b["node"] or not (a["gws"] & b["gws"]):
                continue
            x, y = (a, b) if len(a["ts"]) <= len(b["ts"]) else (b, a)
            w = min(W, W_SHARE * min(a["period"], b["period"]))
            hit = sum(1 for t in x["ts"] if (d := _near(y["ts"], t)) is not None and abs(d) <= w)
            if hit >= MIN_MATCH and hit >= SHARE * len(x["ts"]):
                up[root(i)] = root(j)
    comps: dict[int, list[Mapping]] = {}
    for i, s in enumerate(ss):
        comps.setdefault(root(i), []).append(s)
    heard: dict[str, set[int]] = {}                          # гейт → възлите с маяци, които чува
    for s in ss:
        for g in s["gws"]:
            heard.setdefault(g, set()).add(s["node"])
    out = []
    for comp in comps.values():
        best: dict[int, Mapping] = {}
        for s in comp:                                       # един възел с две редици се брои веднъж
            if s["node"] not in best or len(s["ts"]) > len(best[s["node"]]["ts"]):
                best[s["node"]] = s
        while len(best) >= MIN_NODES:
            ref = max(best.values(), key=lambda s: len(s["ts"]))
            p = min(s["period"] for s in best.values())
            off = {}
            for n, s in best.items():
                ds = [d for t in s["ts"] if (d := _near(ref["ts"], t)) is not None and abs(d) <= p / 4]
                off[n] = -median(ds) if ds else 0.0
            g, names = tightest(best, off, min(W, W_SHARE * p))
            if len(names) < MIN_NODES:
                break
            spread = max(off[n] for n in names) - min(off[n] for n in names)
            if by_chance(len(heard[g]), len(names), max(spread, 2.0), p) < CHANCE:
                order = sorted(names, key=lambda n: (off[n], n))
                both = frozenset.intersection(*(best[n]["gws"] for n in names))
                out.append({"subject": node_hex(order[0]), "size": len(order), "period_min": round(p / 60, 1),
                            "spread_s": round(spread, 1), "beats": min(len(best[n]["ts"]) for n in names), "gateways": sorted(both)[:3],
                            # план: всички се рестартират, на равни отстояния в периода — така фазите са известни
                            "plan": [{"node": node_hex(n), "at_min": round(k * p / 60 / len(order), 1)} for k, n in enumerate(order)],
                            "rank": float(len(order)) + 1 / (1 + p)})
            best = {n: s for n, s in best.items() if n not in names}
    out.sort(key=lambda i: -i["rank"])
    return out, {"series": len(ss), "hours": int(RECENT_S // 3600), "min_nodes": MIN_NODES, "window_s": W}


def tightest(best: Mapping[int, Mapping], off: Mapping[int, float], w: float) -> tuple[str, set[int]]:
    """Най-голямата група в прозорец w, чувана от един и същ гейт (не верига от съседи)."""
    top: tuple[int, float, str, set[int]] = (0, 0.0, "", set())
    for g in sorted(frozenset().union(*(s["gws"] for s in best.values()))):
        ns = sorted((n for n in best if g in best[n]["gws"]), key=lambda n: off[n])
        j = 0
        for i in range(len(ns)):
            while off[ns[i]] - off[ns[j]] > w:
                j += 1
            k = (i - j + 1, -(off[ns[i]] - off[ns[j]]))
            if k > top[:2]:
                top = (*k, g, set(ns[j:i + 1]))
    return top[2], top[3]


def by_chance(nodes: int, size: int, spread: float, period: float) -> float:
    """Колко такива групи се очакват случайно, ако всеки възел си пази своя фаза (фазите са независими)."""
    return math.comb(nodes, size) * size * (spread / period) ** (size - 1)
