"""Идея 8 — изливане от интернет в ефира: кой гейт излъчва по радиото пакети, дошли през MQTT.

Такъв пакет носи знак „минал е през MQTT“ и се брои само ако е чут по радиото (има ниво на сигнала). Излял го е
ретранслаторът на копието с НАЙ-МАЛКО скокове, но само ако скокът е първият (най-много MAX_HOP): гейтът намалява
оставащите скокове с един, когато го пуска в ефира. По-далечно копие минава през невинен препредаващ → „неизвестен“.
  ефир — времето на самото изливане (едно предаване на пакет) спрямо всичко, което същите гейтове са чули.
Ограничение: обикновеният фърмуер не качва такива пакети обратно (MQTT::onSend връща веднага при via_mqtt), затова ги
докладват само приемници, които пращат всичко чуто. Нула не значи, че няма изливане."""
from __future__ import annotations

import asyncio
import datetime as dt
from collections import defaultdict
from typing import Iterable, Mapping

from ..analytics.airtime import mesh_airtime_ms
from .common import fetch_limited, node_hex
from .findings import node_scope, roles_of, save
from .relays import Resolver

WINDOW = dt.timedelta(days=7)
MIN_PKTS = 20
MAX_HOP = 1
MAX_ROWS = 300_000

SQL = """
SELECT mesh_from, packet_id, gateway_id, relay_node, max(channel) AS channel, max(size)::int AS size,
       min(hop_start - coalesce(hop_limit, 0))::int AS hops, extract(epoch FROM min(first_ts))::float8 AS ts
  FROM packet_obs
 WHERE day >= (($1::timestamptz) AT TIME ZONE 'UTC')::date AND first_ts >= $1 AND first_ts < $2
   AND hop_start > 0 AND hop_start >= coalesce(hop_limit, 0) AND via_mqtt AND rx_snr IS NOT NULL AND gateway_id <> '!' || lpad(to_hex(mesh_from), 8, '0') AND {scope}
 GROUP BY 1, 2, 3, 4 LIMIT {limit}
"""
# пряко чутите двойки (за името зад байта), всички възли и целият ефир на гейтовете, които виждат изливане
DIRECT_SQL = """
SELECT DISTINCT gateway_id, mesh_from, (hop_start > 0 AND hop_start = hop_limit) IS TRUE AS direct FROM packet_obs
 WHERE day >= (($1::timestamptz) AT TIME ZONE 'UTC')::date AND first_ts >= $1 AND first_ts < $2
   AND via_mqtt IS NOT TRUE AND gateway_id <> '!' || lpad(to_hex(mesh_from), 8, '0') AND {scope}
"""
AIR_SQL = """
SELECT gateway_id, coalesce(channel, '') AS channel, coalesce(size, 0) AS size, count(*)::int AS n FROM packet_obs
 WHERE day >= (($1::timestamptz) AT TIME ZONE 'UTC')::date AND first_ts >= $1 AND first_ts < $2
   AND gateway_id = ANY($3::text[]) AND gateway_id <> '!' || lpad(to_hex(mesh_from), 8, '0') GROUP BY 1, 2, 3
"""


def judge(ears: Iterable[Mapping], direct: Iterable[tuple[str, int]], nodes: Iterable[int],
          roles: Mapping[int, int | None], air_ms: Mapping[str, float]) -> list[dict]:
    """ears: mesh_from, packet_id, gateway_id, relay_node, channel, size, hops, ts."""
    res = Resolver(direct, nodes, roles)
    pk: dict[tuple, list[Mapping]] = defaultdict(list)
    for e in ears:
        pk[(e["mesh_from"], e["packet_id"])].append(e)
    st: dict[str, dict] = defaultdict(lambda: {"packets": 0, "sources": set(), "gws": set(), "ms": 0.0, "first": None, "last": None})
    for (src, _), es in pk.items():
        low = min(e["hops"] for e in es)
        who: dict[str, Mapping] = {}
        for e in es:
            if e["hops"] == low:
                known = e["relay_node"] and low <= MAX_HOP
                who.setdefault(res.subject(e["gateway_id"], e["relay_node"]) if known else "unknown", e)
        if len(who) > 1:
            who.pop("unknown", None)
        for x, e in who.items():
            s = st[x]
            s["packets"] += 1
            s["sources"].add(src)
            s["gws"].update(o["gateway_id"] for o in es)
            s["ms"] += mesh_airtime_ms(int(e["size"] or 0), e["channel"] or None)
            s["first"] = e["ts"] if s["first"] is None else min(s["first"], e["ts"])
            s["last"] = e["ts"] if s["last"] is None else max(s["last"], e["ts"])
    out = []
    for x, s in st.items():
        ident = x.startswith("!")
        total = max((air_ms.get(g, 0.0) for g in s["gws"]), default=0.0)
        hours = max(1.0, (s["last"] - s["first"]) / 3600)
        out.append({"subject": x, "identified": ident, "candidates": [node_hex(n) for n in res.possible(x)] if not ident else [],
                    "packets": s["packets"], "sources": len(s["sources"]), "gateways": sorted(s["gws"]),
                    "per_hour": round(s["packets"] / hours, 1), "air_s": round(s["ms"] / 1000, 1),
                    "share": round(min(1.0, s["ms"] / total), 4) if total else None, "last": s["last"],
                    "verdict": "spills" if s["packets"] >= MIN_PKTS else "few",
                    "rank": (1.0 if s["packets"] >= MIN_PKTS else 0.0) + min(s["ms"], 1e9) / 1e10})
    out.sort(key=lambda i: -i["rank"])
    return out


async def analyze(pool, since: dt.datetime, until: dt.datetime, test: bool = False) -> tuple[list[dict], dict]:
    sc = node_scope(test)
    ears = await fetch_limited(pool, SQL.format(scope=sc, limit=MAX_ROWS), since, until, timeout="300s")
    meta = {"window_days": WINDOW.days, "min_packets": MIN_PKTS, "ears": len(ears), "reporters": len({e["gateway_id"] for e in ears})}
    if not ears:
        return [], meta
    near = await fetch_limited(pool, DIRECT_SQL.format(scope=sc), since, until, timeout="300s")
    air: dict[str, float] = defaultdict(float)
    for r in await fetch_limited(pool, AIR_SQL, since, until, sorted({e["gateway_id"] for e in ears}), timeout="300s"):
        air[r["gateway_id"]] += r["n"] * mesh_airtime_ms(int(r["size"]), r["channel"] or None)
    items = await asyncio.to_thread(judge, ears, [(r["gateway_id"], r["mesh_from"]) for r in near if r["direct"]],
                                    {r["mesh_from"] for r in near}, await roles_of(pool), air)
    return items, meta


async def compute(pool, now: dt.datetime | None = None) -> int:
    now = now or dt.datetime.now(dt.timezone.utc)
    items, meta = await analyze(pool, now - WINDOW, now)
    return await save(pool, "spill", items, meta)
