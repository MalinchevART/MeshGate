"""Идея 13 — гейтовете се проверяват един друг.

Един пакет, чут от поне 3 гейта, трябва да изглежда еднакво: началният брой скокове (hop_start) и размерът не се
менят по пътя, а времето на пристигане е почти едно и също. Гейт, който често е сам срещу мнозинството, сочи
възел по пътя му, който пренаписва скоковете, или гейт, който праща стари пакети.
  скокове — hop_start, различен от мнозинството, или повече оставащи скокове от началните;
  размер  — разлика над SIZE_SLACK байта. По-малка разлика е само от начина на качване: едни гейтове пращат пакета
            шифрован, други отворен, и декодерът тогава мери само съдържанието (mesh_decode: len(encrypted) срещу
            len(inner)). Брои се отделно и не е обвинение;
  късно   — пристига с повече от LATE_S след първия (стар пакет или гейт, който е бил без интернет).
Без строго мнозинство няма виновен."""
from __future__ import annotations

import asyncio
import datetime as dt
from collections import Counter, defaultdict
from statistics import median
from typing import Iterable, Mapping

from .common import fetch_limited
from .findings import node_scope, save

WINDOW = dt.timedelta(days=7)
MIN_EARS = 3
MIN_SHARED = 30
MIN_BAD = 5
SHARE = 0.05
SIZE_SLACK = 16
LATE_S = 600.0
MAX_ROWS = 600_000

SQL = """
SELECT mesh_from, packet_id, gateway_id, max(hop_start)::int AS hop_start, max(hop_limit)::int AS hop_limit,
       max(size)::int AS size, extract(epoch FROM min(first_ts))::float8 AS ts
  FROM packet_obs
 WHERE day >= (($1::timestamptz) AT TIME ZONE 'UTC')::date AND first_ts >= $1 AND first_ts < $2
   AND via_mqtt IS NOT TRUE AND gateway_id <> '!' || lpad(to_hex(mesh_from), 8, '0') AND {scope}
 GROUP BY 1, 2, 3 LIMIT {limit}
"""


def majority(vals: list) -> object | None:
    """Стойността на строгото мнозинство (над половината, поне двама) или None."""
    if not vals:
        return None
    v, n = Counter(vals).most_common(1)[0]
    return v if n >= 2 and n * 2 > len(vals) else None


def analyze_rows(rows: Iterable[Mapping]) -> tuple[list[dict], dict]:
    pk: dict[tuple, list[Mapping]] = defaultdict(list)
    for r in rows:
        pk[(r["mesh_from"], r["packet_id"])].append(r)
    st: dict[str, dict[str, int]] = defaultdict(lambda: {"shared": 0, "hops": 0, "size": 0, "late": 0, "form": 0})
    shared = 0
    for ears in pk.values():
        if len({e["gateway_id"] for e in ears}) < MIN_EARS:
            continue
        shared += 1
        hs = majority([e["hop_start"] for e in ears if e["hop_start"]])
        sizes = [e["size"] for e in ears if e["size"]]
        sz = median(sizes) if len(sizes) >= MIN_EARS else None
        near = sum(1 for s in sizes if sz is not None and abs(s - sz) <= SIZE_SLACK)
        t0 = sorted(e["ts"] for e in ears)
        # „късно“ само ако повечето са дошли заедно с първия
        on_time = sum(1 for t in t0 if t - t0[0] <= LATE_S) * 2 > len(t0)
        for e in ears:
            s = st[e["gateway_id"]]
            s["shared"] += 1
            if e["hop_start"] and ((hs is not None and e["hop_start"] != hs) or (e["hop_limit"] or 0) > e["hop_start"]):
                s["hops"] += 1
            if sz is not None and e["size"] and near * 2 > len(sizes):
                d = abs(e["size"] - sz)
                s["size"] += d > SIZE_SLACK
                s["form"] += 0 < d <= SIZE_SLACK
            if on_time and e["ts"] - t0[0] > LATE_S:
                s["late"] += 1
    out = []
    for g, s in st.items():
        bad = [k for k in ("hops", "size", "late") if s[k] >= MIN_BAD and s[k] / s["shared"] >= SHARE]
        v = "few" if s["shared"] < MIN_SHARED else "differs" if bad else "agrees"
        worst = max((s[k] / s["shared"] for k in bad), default=0.0)
        out.append({"subject": g, **s, "why": bad if v == "differs" else [], "verdict": v,
                    "rank": {"differs": 2 + worst, "agrees": 1, "few": 0}[v] + min(s["shared"], 99_999) / 1_000_000})
    out.sort(key=lambda i: -i["rank"])
    return out, {"shared": shared, "form": sum(s["form"] for s in st.values())}


async def analyze(pool, since: dt.datetime, until: dt.datetime, test: bool = False) -> tuple[list[dict], dict]:
    rows = await fetch_limited(pool, SQL.format(scope=node_scope(test), limit=MAX_ROWS), since, until, timeout="300s")
    items, meta = await asyncio.to_thread(analyze_rows, rows)
    return items, {**meta, "window_days": WINDOW.days, "min_shared": MIN_SHARED, "late_min": int(LATE_S // 60)}


async def compute(pool, now: dt.datetime | None = None) -> int:
    now = now or dt.datetime.now(dt.timezone.utc)
    items, meta = await analyze(pool, now - WINDOW, now)
    return await save(pool, "witnesses", items, meta)
