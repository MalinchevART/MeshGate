"""Идея 10 — спрян ток: възли от един район, които са се включили в една и съща минута.

Телеметрията носи „от колко време работя“. Включване = време на пакета − това число. Рестарт е само когато новото
число е по-малко от времето от предишната телеметрия на възела (закъснял пакет не минава). Поне MIN_NODES рестарта в
рамките на JOIN_S, чувани от един и същ гейт = вероятно спиране на тока около него.
Не се броят възли, които се рестартират често (над MAX_OWN за периода), и групи, каквито при този брой рестарти се
събират и случайно (by_chance). „Около“ значи: гейтът ги чува пряко. Гейт, който и сам е спрял, не се назовава.
Показва се само броят и гейтът, около който е станало: кой точно възел е останал без ток издава нечий дом."""
from __future__ import annotations

import asyncio
import datetime as dt
import math
from collections import defaultdict
from typing import Iterable, Mapping

from ..testnet.catalog import ID_PREFIX
from .common import fetch_limited, node_int
from .findings import node_scope, save

WINDOW = dt.timedelta(days=7)
MIN_SHIFT_S = 120.0
JOIN_S = 120.0
MAX_SPAN_S = 300.0
MIN_NODES = 3
LIKELY = 5
MAX_OWN = 14              # над два рестарта на ден = повреден възел; спиранията на тока са по-редки
CHANCE = 0.05
MAX_ROWS = 300_000

SQL = """
SELECT payload->'decoded'->>'node' AS node, payload->'decoded'->>'packet_id' AS pid,
       extract(epoch FROM min(ts))::float8 AS ts, max((payload->'decoded'->>'uptime')::float8) AS uptime,
       coalesce(array_agg(DISTINCT payload->'decoded'->>'gateway') FILTER (
         WHERE payload->'decoded'->>'hop_start' <> '0' AND payload->'decoded'->>'hop_start' = payload->'decoded'->>'hop_limit'
           AND payload->'decoded'->>'gateway' <> payload->'decoded'->>'node'), '{{}}') AS gws
  FROM events
 WHERE ts >= $1 AND ts < $2 AND payload->'decoded'->>'uptime' ~ '^[0-9]+([.][0-9]+)?$'
   AND payload->'decoded'->>'node' {like} '{prefix}%' AND payload->'decoded'->>'gateway' {like} '{prefix}%'
 GROUP BY 1, 2 ORDER BY 3 DESC LIMIT {limit}
"""
# последното чуване преди включването, от всички пакети на възела
LAST_SQL = """
SELECT v.k, extract(epoch FROM max(o.first_ts))::float8 AS ts
  FROM unnest($1::int[], $2::bigint[], $3::timestamptz[]) AS v(k, n, boot)
  JOIN packet_obs o ON o.mesh_from = v.n AND o.first_ts < v.boot AND o.first_ts >= v.boot - interval '2 days'
   AND o.day >= ((v.boot - interval '2 days') AT TIME ZONE 'UTC')::date
 WHERE {scope} GROUP BY 1
"""


def restarts(rows: Iterable[Mapping]) -> tuple[list[dict], dict[str, list[dict]]]:
    """rows: node, ts, uptime, gws (само чулите го пряко) → (рестарти, историята на всеки възел)."""
    by: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by[r["node"]].append({"ts": r["ts"], "up": r["uptime"], "boot": r["ts"] - r["uptime"], "gws": frozenset(g for g in r["gws"] if g)})
    out = []
    for n, h in by.items():
        h.sort(key=lambda x: x["ts"])
        for a, b in zip(h, h[1:]):
            if b["boot"] - a["boot"] > MIN_SHIFT_S and b["boot"] >= a["ts"] - 5:
                near = [x["gws"] for x in h if abs(x["ts"] - b["ts"]) <= 86400]
                out.append({"node": n, "boot": b["boot"], "prev": a["ts"], "gws": frozenset().union(*near)})
    own: dict[str, int] = defaultdict(int)
    for r in out:
        own[r["node"]] += 1
    out = [r for r in out if own[r["node"]] <= MAX_OWN]
    out.sort(key=lambda r: r["boot"])
    return out, by


def by_chance(rate: float, size: int, span: float) -> float:
    """rate — рестарти в секунда около гейта. Колко групи от size в рамките на span се очакват случайно за WINDOW."""
    return rate * WINDOW.total_seconds() * (rate * max(span, 30.0)) ** (size - 1) / math.factorial(size - 1)


def outages(rows: Iterable[Mapping]) -> tuple[list[dict], dict]:
    rs, by = restarts(rows)
    out, i = [], 0
    rate: dict[str, float] = defaultdict(float)
    for r in rs:
        for g in r["gws"]:
            rate[g] += 1 / WINDOW.total_seconds()
    while i < len(rs):
        j = i + 1
        while j < len(rs) and rs[j]["boot"] - rs[j - 1]["boot"] <= JOIN_S and rs[j]["boot"] - rs[i]["boot"] <= MAX_SPAN_S:
            j += 1
        left = rs[i:j]
        while True:                                          # по район: гейтът, който чува най-много от тях
            cnt: dict[str, set[str]] = defaultdict(set)
            for r in left:
                for g in r["gws"]:
                    cnt[g].add(r["node"])
            if not cnt:
                break
            g = max(sorted(cnt), key=lambda k: len(cnt[k]))
            if len(cnt[g]) < MIN_NODES:
                break
            hit = [r for r in left if r["node"] in cnt[g]]
            left = [r for r in left if r["node"] not in cnt[g]]
            t = min(r["boot"] for r in hit)
            if by_chance(rate[g], len(cnt[g]), max(r["boot"] for r in hit) - t) >= CHANCE:
                continue
            down = {r["node"] for r in rs[i:j]}
            near = [k for k in sorted(cnt) if cnt[k] == cnt[g] and k not in down]     # еднакво близките гейтове, които сами са работили
            kept = sum(1 for n, h in by.items() if n not in cnt[g] and any(g in x["gws"] for x in h)
                       and any(x["boot"] < t - 600 and x["ts"] > t for x in h))
            out.append({"gateways": near[:3], "back": t, "nodes": len(cnt[g]), "kept": kept, "hit": hit,
                        "span_s": round(max(r["boot"] for r in hit) - t, 1),
                        "level": "likely" if len(cnt[g]) >= LIKELY else "suspect"})
        i = j
    return out, {"nodes": len(by), "restarts": len(rs)}


def finish(o: Mapping, last: Mapping[str, float], n: int = 0) -> dict:
    """Токът е спрял след последния чут пакет на който и да е от засегнатите → горна граница за траенето."""
    seen = max(max(r["prev"], last.get(r["node"], 0.0)) for r in o["hit"])
    d = {k: v for k, v in o.items() if k != "hit"}           # кои възли са били — не се пази
    return {**d, "subject": f"{(o['gateways'] or ['?'])[0]}@{int(o['back'])}#{n}", "max_min": round(max(0.0, o["back"] - seen) / 60, 1),
            "rank": o["back"]}


async def analyze(pool, since: dt.datetime, until: dt.datetime, test: bool = False) -> tuple[list[dict], dict]:
    rows = await fetch_limited(pool, SQL.format(like="LIKE" if test else "NOT LIKE", prefix=ID_PREFIX, limit=MAX_ROWS),
                               since, until, timeout="300s")
    found, meta = await asyncio.to_thread(outages, rows)
    items = []
    for n, o in enumerate(found):              # два района може да се върнат в една и съща секунда
        hs = []
        for r in o["hit"]:
            try:
                hs.append((r["node"], node_int(r["node"]), dt.datetime.fromtimestamp(r["boot"], dt.timezone.utc)))
            except ValueError:
                continue
        got = await fetch_limited(pool, LAST_SQL.format(scope=node_scope(test)),
                                  list(range(len(hs))), [h[1] for h in hs], [h[2] for h in hs]) if hs else []
        items.append(finish(o, {hs[g["k"]][0]: g["ts"] for g in got}, n))
    items.sort(key=lambda i: -i["rank"])
    return items, {**meta, "window_days": WINDOW.days, "min_nodes": MIN_NODES}


async def compute(pool, now: dt.datetime | None = None) -> int:
    now = now or dt.datetime.now(dt.timezone.utc)
    items, meta = await analyze(pool, now - WINDOW, now)
    return await save(pool, "power", items, meta)
