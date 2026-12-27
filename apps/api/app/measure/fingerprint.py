"""Идея 5 — радио-отпечатък: пакет от името на X, който не звучи като X.

Стационарен възел има устойчив подпис: с колко го чува пряко всеки гейт СПРЯМО останалите. Мощността на
подателя се съкращава, остава мястото. За всеки пакет, чут пряко (хоп 0) от поне 3 гейта от подписа:
  отклонение = разсейването на (SNR − обичайното за гейта) след изваждане на общото за пакета.
Отделно: пакет, който никой от обичайните гейтове не е чул, а го чуват пряко поне два, които иначе не чуват X
(при работещи обичайни гейтове).
Невинните, които приличат на подправен възел, се отделят:
  гейт с нова антена или повреда — отместването му за деня е еднакво за много податели и се изважда;
  подвижен възел — голямо обичайно разсейване → mobile, без присъда;
  преместен възел — различните пакети са една непрекъсната поредица → moved.
„Две места“ (two) = различните и обичайните пакети се редуват. Това е съмнение, не доказателство.
Нарочно НЕ се пази и не се показва кои гейтове са чули различния пакет: от това се познава място на чужд възел."""
from __future__ import annotations

import asyncio
import datetime as dt
import math
from collections import defaultdict
from statistics import median
from typing import Iterable, Mapping

from .common import fetch_limited, node_hex
from .findings import node_scope, save

WINDOW = dt.timedelta(days=7)
MIN_GWS = 3
MIN_PER_GW = 10
MIN_PKTS = 30
ODD_DB = 6.0
ODD_X = 4.0              # пъти обичайното разсейване
MOBILE_DB = 5.0
MIN_ODD = 5
MIN_RUNS = 3             # толкова отделни поредици различни пакети = редуване
USUAL, NEVER = 0.8, 0.1   # чува почти всичко от X; чува X почти само когато обичайните не го чуват
MAX_ROWS = 600_000

SQL = """
SELECT mesh_from, packet_id, gateway_id, max(rx_snr)::float8 AS snr, min(extract(epoch FROM first_ts))::float8 AS ts
  FROM packet_obs
 WHERE day >= (($1::timestamptz) AT TIME ZONE 'UTC')::date AND first_ts >= $1 AND first_ts < $2
   AND hop_start > 0 AND hop_start = hop_limit AND via_mqtt IS NOT TRUE AND rx_snr IS NOT NULL
   AND gateway_id <> '!' || lpad(to_hex(mesh_from), 8, '0') AND {scope}
 GROUP BY 1, 2, 3 LIMIT {limit}
"""


def spread(res: list[float]) -> float:
    m = median(res)
    return math.sqrt(sum((x - m) ** 2 for x in res) / len(res))


def analyze_rows(rows: Iterable[Mapping]) -> list[dict]:
    """rows: mesh_from, packet_id, gateway_id, snr, ts (само пряко чути)."""
    pk: dict[int, dict[int, dict[str, float]]] = defaultdict(lambda: defaultdict(dict))
    ts: dict[tuple[int, int], float] = {}
    gw_slots: dict[str, set[int]] = defaultdict(set)
    for r in rows:
        s, p, g = r["mesh_from"], r["packet_id"], r["gateway_id"]
        pk[s][p][g] = r["snr"]
        ts[(s, p)] = min(ts.get((s, p), r["ts"]), r["ts"])
        gw_slots[g].add(int(r["ts"] // 1800))
    prof: dict[int, dict[str, float]] = {}
    order: dict[int, list[int]] = {}
    for s, ps in pk.items():
        if len(ps) < MIN_PKTS:
            continue
        order[s] = sorted(ps, key=lambda p: (ts[(s, p)], p))
        by: dict[str, list[float]] = defaultdict(list)
        for p in order[s][: max(MIN_PKTS // 2, len(order[s]) // 2)]:      # подписът е от първата половина
            for g, v in ps[p].items():
                by[g].append(v)
        prof[s] = {g: median(v) for g, v in by.items() if len(v) >= MIN_PER_GW // 2}
    # отместване на гейта за деня, общо за много податели (антена, шум) → изважда се
    day_res: dict[tuple[str, int], dict[int, list[float]]] = defaultdict(lambda: defaultdict(list))
    for s, pr in prof.items():
        for p in order[s]:
            d = int(ts[(s, p)] // 86400)
            for g, v in pk[s][p].items():
                if g in pr:
                    day_res[(g, d)][s].append(v - pr[g])
    off = {k: median([median(v) for v in by.values()]) for k, by in day_res.items() if len(by) >= 3}

    out = []
    for s, pr in prof.items():
        n = len(order[s])
        cnt: dict[str, int] = defaultdict(int)
        for p in order[s]:
            for g in pk[s][p]:
                cnt[g] += 1
        sig = {g for g in pr if cnt[g] >= MIN_PER_GW}
        base = {"subject": node_hex(s), "packets": n, "gateways": len(sig), "odd": 0, "odd_db": None, "last_odd": None,
                "level": None, "usual_db": None, "judged": 0}
        if len(sig) < MIN_GWS:
            out.append({**base, "verdict": "few", "rank": 0.0})
            continue
        usual = {g for g in sig if cnt[g] >= USUAL * n}
        both: dict[str, int] = defaultdict(int)                       # g заедно с обичаен гейт
        for p in order[s]:
            if usual & set(pk[s][p]):
                for g in pk[s][p]:
                    both[g] += 1
        never = {g for g in cnt if g not in usual and both[g] <= NEVER * cnt[g]}
        dev: dict[int, float] = {}
        foreign: set[int] = set()
        for p in order[s]:
            t = ts[(s, p)]
            res = [v - pr[g] - off.get((g, int(t // 86400)), 0.0) for g, v in pk[s][p].items() if g in sig]
            if len(res) >= MIN_GWS:
                dev[p] = spread(res)
            elif len(usual) >= 2 and not usual & set(pk[s][p]) and len(never & set(pk[s][p])) >= 2 \
                    and all(int(t // 1800) in gw_slots[g] for g in usual):
                foreign.add(p)
        judged = [p for p in order[s] if p in dev or p in foreign]
        if len(dev) < MIN_PKTS // 2:
            out.append({**base, "judged": len(judged), "verdict": "few", "rank": 0.0})
            continue
        half = [dev[p] for p in order[s][: n // 2] if p in dev] or list(dev.values())
        usual_db = median(half)
        base.update(judged=len(judged), usual_db=round(usual_db, 1))
        if usual_db > MOBILE_DB:
            out.append({**base, "verdict": "mobile", "rank": 0.1})
            continue
        lim = max(ODD_DB, ODD_X * usual_db)
        odd = [p in foreign or dev.get(p, 0.0) > lim for p in judged]
        k = sum(odd)
        runs = sum(1 for i, o in enumerate(odd) if o and (i == 0 or not odd[i - 1]))
        v, level = "same", None
        if k >= MIN_ODD and runs >= MIN_RUNS and len(odd) - k >= MIN_ODD:
            v, level = "two", "likely" if k >= 3 * MIN_ODD and runs >= 2 * MIN_RUNS else "suspect"
        elif k >= MIN_ODD:
            v = "moved"
        dbs = [dev[p] for p, o in zip(judged, odd) if o and p in dev]
        base.update(odd=k, odd_db=round(median(dbs), 1) if dbs else None,
                    last_odd=max((ts[(s, p)] for p, o in zip(judged, odd) if o), default=None) if k else None)
        out.append({**base, "verdict": v, "level": level,
                    "rank": {"two": 3.0, "moved": 2.0, "same": 1.0}[v] + (0.5 if level == "likely" else 0) + min(k, 999) / 10_000})
    out.sort(key=lambda i: -i["rank"])
    return out


async def analyze(pool, since: dt.datetime, until: dt.datetime, test: bool = False) -> tuple[list[dict], dict]:
    rows = await fetch_limited(pool, SQL.format(scope=node_scope(test), limit=MAX_ROWS), since, until, timeout="300s")
    items = await asyncio.to_thread(analyze_rows, rows)
    return items, {"window_days": WINDOW.days, "direct": len(rows), "min_gateways": MIN_GWS, "min_packets": MIN_PKTS,
                   "truncated": len(rows) >= MAX_ROWS}


async def compute(pool, now: dt.datetime | None = None) -> int:
    now = now or dt.datetime.now(dt.timezone.utc)
    items, meta = await analyze(pool, now - WINDOW, now)
    return await save(pool, "fingerprint", items, meta)
