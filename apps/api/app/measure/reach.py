"""Идея 14 — през кой гейт да се изпрати (само съвет, нищо не избира сам).

Обратният път се приема за подобен: възел, когото гейтът чува пряко или с един скок, вероятно чува гейта.
  покрит = чут от гейта на 0–1 скок поне MIN_HEARD пъти и в поне MIN_SHARE от пакетите на възела.
За общо съобщение: най-малкият набор цели на същия канал — първо най-покриващата, после следваща само ако
добавя поне GAIN от възлите. За един възел: гейтовете, подредени по това колко често го чуват пряко."""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from typing import Iterable, Mapping

from .common import fetch_limited, node_hex
from .findings import node_scope, save

WINDOW = dt.timedelta(days=7)
MIN_HEARD = 3
MIN_SHARE = 0.2
GAIN = 0.05
CLEAR = 1.5              # толкова пъти по-често от втория = ясен избор
MAX_ROWS = 200_000

SQL = """
WITH e AS (
  SELECT mesh_from, packet_id, gateway_id, min(hop_start - coalesce(hop_limit, 0)) AS h, max(rx_snr) AS snr
    FROM packet_obs
   WHERE day >= (($1::timestamptz) AT TIME ZONE 'UTC')::date AND first_ts >= $1 AND first_ts < $2
     AND hop_start > 0 AND hop_start >= coalesce(hop_limit, 0) AND (hop_limit IS NOT NULL OR relay_node IS NOT NULL)
     AND via_mqtt IS NOT TRUE AND gateway_id <> '!' || lpad(to_hex(mesh_from), 8, '0') AND {scope}
   GROUP BY 1, 2, 3),
t AS (SELECT mesh_from, count(DISTINCT packet_id)::int AS total FROM e GROUP BY 1)
SELECT e.gateway_id, e.mesh_from, t.total, (count(*) FILTER (WHERE h = 0))::int AS direct,
       (count(*) FILTER (WHERE h <= 1))::int AS close,
       (percentile_cont(0.5) WITHIN GROUP (ORDER BY snr) FILTER (WHERE h = 0))::float8 AS snr
  FROM e JOIN t USING (mesh_from) GROUP BY 1, 2, 3 HAVING count(*) FILTER (WHERE h <= 1) > 0 LIMIT {limit}
"""


def per_gateway(rows: Iterable[Mapping]) -> list[dict]:
    """rows: gateway_id, mesh_from, total, direct, close, snr → по гейт: покритите възли и числата за всеки."""
    by: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        if r["close"] >= MIN_HEARD and r["close"] / r["total"] >= MIN_SHARE:
            by[r["gateway_id"]].append({"n": node_hex(r["mesh_from"]), "d": round(r["direct"] / r["total"], 3),
                                        "c": round(r["close"] / r["total"], 3), "k": r["total"],
                                        "s": None if r["snr"] is None else round(r["snr"], 1)})
    return [{"subject": g, "nodes": sorted(v, key=lambda x: x["n"]), "rank": float(len(v))} for g, v in by.items()]


def plan(targets: list[Mapping], cover: Mapping[str, set[str]]) -> dict:
    """targets: {id, name, gateway_id} на ЕДИН канал. → покритието на всяка цел и най-малкият набор."""
    sets = {t["id"]: cover.get(t["gateway_id"], set()) for t in targets}
    union = set().union(*sets.values()) if sets else set()
    if not union:
        return {"nodes": 0, "targets": [{"id": t["id"], "covers": 0, "share": 0.0} for t in targets], "pick": [], "pick_share": 0.0}
    got: set[str] = set()
    pick: list[str] = []
    while len(pick) < len(sets):
        best = max((t["id"] for t in targets if t["id"] not in pick), key=lambda i: len(sets[i] - got))
        if len(sets[best] - got) < max(1, GAIN * len(union)):
            break
        pick.append(best)
        got |= sets[best]
    return {"nodes": len(union), "pick": pick, "pick_share": round(len(got) / len(union), 3),
            "targets": [{"id": i, "covers": len(s), "share": round(len(s) / len(union), 3)} for i, s in sets.items()]}


def for_node(gws: Iterable[tuple[str, Mapping]]) -> tuple[list[dict], bool]:
    """(гейт, запис на възела при него) → подредени гейтове и има ли ясен избор."""
    out = sorted(({"gateway": g, "direct": x["d"], "close": x["c"], "snr": x["s"], "packets": x["k"]} for g, x in gws),
                 key=lambda i: (-i["direct"], -i["close"], -(i["snr"] if i["snr"] is not None else -99), i["gateway"]))
    if not out:
        return out, False
    a = out[0]["direct"] or out[0]["close"]
    b = (out[1]["direct"] if out[0]["direct"] else out[1]["close"]) if len(out) > 1 else 0.0
    return out, a >= CLEAR * b


async def analyze(pool, since: dt.datetime, until: dt.datetime, test: bool = False) -> tuple[list[dict], dict]:
    rows = await fetch_limited(pool, SQL.format(scope=node_scope(test), limit=MAX_ROWS), since, until, timeout="300s")
    return per_gateway(rows), {"window_days": WINDOW.days, "pairs": len(rows)}


async def compute(pool, now: dt.datetime | None = None) -> int:
    now = now or dt.datetime.now(dt.timezone.utc)
    items, meta = await analyze(pool, now - WINDOW, now)
    return await save(pool, "reach", items, meta)
