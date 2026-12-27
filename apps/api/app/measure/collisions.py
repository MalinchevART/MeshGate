"""Идея 11 — кой кого заглушава.

За гейт В и възел Б: каква част от чуждите пакети В изпуска, когато Б предава в същия момент (±NEAR_S), срещу
каква част изпуска, когато Б е предавал малко преди или след това (CTRL_LO..CTRL_HI s). Сравнението е със
същите оживени минути, затова общо натоварен ефир не се приписва на Б.
„Изпуснат“ = чут от друг гейт, но не и от В, при работещ В и подател, когото В обичайно чува.

Точност на времето: rx_time е в цели секунди по часовника на гейта. Отместването на всеки часовник се вади по
общите пакети; гейт, чийто часовник пак се разминава, не участва. Ако и след това ушите не са съгласни до
MAX_SPREAD_S, резултат няма (`time_ok = false`) — екранът го казва."""
from __future__ import annotations

import asyncio
import bisect
import datetime as dt
import math
from collections import defaultdict
from statistics import median
from typing import Iterable, Mapping

from .common import fetch_limited, node_hex
from .findings import node_scope, save

WINDOW = dt.timedelta(days=7)
NEAR_S = 2.0
CTRL_LO, CTRL_HI = 10.0, 120.0
MAX_SPREAD_S = 1.5
MIN_NEAR = 15
MIN_HEARD = 10
MIN_RATE = 0.3           # В обичайно чува подателя
DIFF = 0.15
Z_SUSPECT, Z_LIKELY = 3.1, 4.5
MAX_ROWS = 600_000
MAX_PAIRS = 4_000_000

SQL = """
SELECT mesh_from, packet_id, gateway_id, extract(epoch FROM min(rx_time))::float8 AS rx,
       bool_or(hop_start > 0 AND hop_start = hop_limit) AS direct
  FROM packet_obs
 WHERE day >= (($1::timestamptz) AT TIME ZONE 'UTC')::date AND first_ts >= $1 AND first_ts < $2
   AND via_mqtt IS NOT TRUE AND rx_time IS NOT NULL
   AND gateway_id <> '!' || lpad(to_hex(mesh_from), 8, '0') AND {scope}
 GROUP BY 1, 2, 3 LIMIT {limit}
"""


def clocks(pk: Mapping[tuple, Mapping[str, tuple[float, bool]]]) -> tuple[dict[str, float], float | None]:
    """→ (отместване на всеки годен часовник, средно несъгласие между ушите в секунди след поправката)."""
    diff: dict[str, list[float]] = defaultdict(list)
    for ears in pk.values():
        d = [(g, t) for g, (t, direct) in ears.items() if direct]
        if len(d) >= 2:
            m = median([t for _, t in d])
            for g, t in d:
                diff[g].append(t - m)
    off = {}
    for g, v in diff.items():
        if len(v) >= 5:
            m = median(v)
            if median([abs(x - m) for x in v]) <= MAX_SPREAD_S:
                off[g] = m
    sp = []
    for ears in pk.values():
        d = [t - off[g] for g, (t, direct) in ears.items() if direct and g in off]
        if len(d) >= 2:
            sp.append(max(d) - min(d))
    return off, (round(sum(sp) / len(sp), 2) if len(sp) >= 20 else None)


def analyze_rows(rows: Iterable[Mapping]) -> tuple[list[dict], dict]:
    """rows: mesh_from, packet_id, gateway_id, rx, direct."""
    pk: dict[tuple, dict[str, tuple[float, bool]]] = defaultdict(dict)
    for r in rows:
        pk[(r["mesh_from"], r["packet_id"])][r["gateway_id"]] = (r["rx"], bool(r["direct"]))
    off, sp = clocks(pk)
    meta = {"packets": len(pk), "clock_gateways": len(off), "spread_s": sp, "time_ok": sp is not None and sp <= MAX_SPREAD_S,
            "pairs_checked": 0, "pairs_few": 0}
    if not meta["time_ok"]:
        return [], meta
    when = []
    for key, ears in pk.items():
        good = [(t - off[g], d) for g, (t, d) in ears.items() if g in off]
        if good:
            direct = [t for t, d in good if d]
            # препредаденото копие идва по-късно: пряко чутото време е моментът на излъчване
            when.append((median(direct) if direct else min(t for t, _ in good), key))
    when.sort()
    times = [t for t, _ in when]
    heard: dict[str, dict[int, int]] = defaultdict(lambda: defaultdict(int))
    total: dict[int, int] = defaultdict(int)
    alive: dict[str, set[int]] = defaultdict(set)
    for t, key in when:
        total[key[0]] += 1
        for g in pk[key]:
            heard[g][key[0]] += 1
            alive[g].add(int(t // 600))
    # В обичайно чува подателя: достатъчно пъти и достатъчен дял
    usual = {g: {s for s, n in by.items() if n >= MIN_HEARD and n / total[s] >= MIN_RATE} for g, by in heard.items()}
    of_node: dict[int, list[str]] = defaultdict(list)
    for g, ss in usual.items():
        if len(ss) >= 3:                                              # Б + поне двама други
            for s in ss:
                of_node[s].append(g)
    sets = {s: set(v) for s, v in of_node.items()}
    # (гейт, Б) → [близо: всички, изпуснати, контрола: всички, изпуснати], жертви
    acc: dict[tuple[str, int], list[int]] = defaultdict(lambda: [0, 0, 0, 0])
    vict: dict[tuple[str, int], dict[int, list[int]]] = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    pairs = 0
    for i, (t, (a, pid)) in enumerate(when):
        ga = sets.get(a)
        ears = pk[(a, pid)]
        if not ga or pairs > MAX_PAIRS:
            continue
        lo, hi = bisect.bisect_left(times, t - CTRL_HI), bisect.bisect_right(times, t + CTRL_HI)
        near_b: set[int] = set()
        ctrl_b: set[int] = set()
        for j in range(lo, hi):
            b = when[j][1][0]
            if b == a or b not in sets:
                continue
            d = abs(times[j] - t)
            if d <= NEAR_S:
                near_b.add(b)
            elif d >= CTRL_LO:
                ctrl_b.add(b)
        for b in near_b | ctrl_b:
            k = 0 if b in near_b else 2
            for g in ga & sets[b]:
                pairs += 1
                if int(t // 600) not in alive[g]:
                    continue
                others = len(ears) - (g in ears)
                if not others:
                    continue                                          # само В го е чул: не се знае колко губи
                miss = g not in ears
                x = acc[(g, b)]
                x[k] += 1
                x[k + 1] += miss
                if k == 0:
                    v = vict[(g, b)][a]
                    v[0] += 1
                    v[1] += miss
    out = []
    for (g, b), (n, m, cn, cm) in acc.items():
        if n < MIN_NEAR or cn < MIN_NEAR:
            meta["pairs_few"] += 1
            continue
        meta["pairs_checked"] += 1
        p1, p0 = m / n, cm / cn
        pool = (m + cm) / (n + cn)
        z = (p1 - p0) / math.sqrt(pool * (1 - pool) * (1 / n + 1 / cn)) if 0 < pool < 1 else 0.0
        if p1 - p0 < DIFF or z < Z_SUSPECT:
            continue
        vs = sorted(((s, x) for s, x in vict[(g, b)].items() if x[1]), key=lambda i: -i[1][1])[:5]
        out.append({"subject": f"{g}|{node_hex(b)}", "gateway": g, "node": node_hex(b), "near": n, "near_missed": m,
                    "loss_near": round(p1, 3), "loss_usual": round(p0, 3), "z": round(z, 1),
                    "level": "likely" if z >= Z_LIKELY and n >= 40 else "suspect",
                    "victims": [{"node": node_hex(s), "missed": x[1], "of": x[0]} for s, x in vs],
                    "rank": round((p1 - p0) * math.sqrt(n), 3)})
    out.sort(key=lambda i: -i["rank"])
    meta["truncated"] = pairs > MAX_PAIRS
    return out[:200], meta


async def analyze(pool, since: dt.datetime, until: dt.datetime, test: bool = False) -> tuple[list[dict], dict]:
    rows = await fetch_limited(pool, SQL.format(scope=node_scope(test), limit=MAX_ROWS), since, until, timeout="300s")
    items, meta = await asyncio.to_thread(analyze_rows, rows)
    return items, {**meta, "window_days": WINDOW.days, "near_s": NEAR_S, "min_near": MIN_NEAR, "max_spread_s": MAX_SPREAD_S}


async def compute(pool, now: dt.datetime | None = None) -> int:
    now = now or dt.datetime.now(dt.timezone.utc)
    items, meta = await analyze(pool, now - WINDOW, now)
    return await save(pool, "collisions", items, meta)
