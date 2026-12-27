"""Идея 1 — скрит брояч: процент доставка за всеки подател.

packet_id & 1023 е брояч във фърмуера. За подател, подреден по време, разликата между
съседни стойности по модул 1024 е:
  0        — повторение на същия пакет (не се брои);
  1..8     — нормален ход на брояча;
  9..64    — дупка: пропуснатите (разлика−1) пакета са излъчени, но никой гейт не ги е чул;
  >64      — прекъсване (рестарт на нода, дълго мълчание, друг канал) — не се брои.

  чути    = pairs  (броят двойки с разлика 1..64: по един чут пакет на двойка)
  нечути  = holes  (сума от разлика−1 за същите двойки)
  доставка = pairs / (pairs + holes)

Горна граница: броячът расте и за пакети, които нодът не качва в MQTT (други канали, лични
съобщения), затова реалният дял е по-малък или равен. Показва се само при поне MIN_PKTS
пакета и дял „брояч“ ≥ MIN_COUNTER (≈0,01 е при случайни ID, 0,97–1,00 на живата мрежа)."""
from __future__ import annotations

import datetime as dt
import logging
from typing import Iterable, Sequence

from .common import WINDOWS, fetch_limited

log = logging.getLogger("meshgate.measure.counter")

MIN_PKTS = 50
MIN_COUNTER = 0.5
NORMAL_MAX = 8
HOLE_MAX = 64
APPROX_NOTE = ("приблизително: горна граница — броячът расте и за пакети, "
               "които нодът праща по други канали и не стигат до гейт")


def gaps_of(counters: Sequence[int]) -> list[int]:
    """Разликите по модул 1024 между съседни стойности на брояча (вече подредени по време)."""
    return [(b - a) % 1024 for a, b in zip(counters, counters[1:])]


def summarize(gaps: Iterable[int], pkts: int | None = None) -> dict:
    g = list(gaps)
    nonzero = [x for x in g if x != 0]
    normal = sum(1 for x in nonzero if x <= NORMAL_MAX)
    pairs = sum(1 for x in nonzero if x <= HOLE_MAX)
    holes = sum(x - 1 for x in nonzero if x <= HOLE_MAX)
    breaks = sum(1 for x in nonzero if x > HOLE_MAX)
    share = normal / len(nonzero) if nonzero else 0.0
    n = pkts if pkts is not None else len(g) + 1
    has = n >= MIN_PKTS and share >= MIN_COUNTER and pairs > 0
    return {"pkts": n, "pairs": pairs, "holes": holes, "breaks": breaks,
            "share_counter": round(share, 4), "has_counter": has,
            "delivery": round(pairs / (pairs + holes), 4) if has else None}


# Подредба по (време, id): равни времена не дават произволен ред. Ограничено до прозореца.
SQL = f"""
WITH p AS (
  SELECT mesh_from, packet_id, min(first_ts) AS t
    FROM packet_obs
   WHERE day >= (($1::timestamptz) AT TIME ZONE 'UTC')::date AND first_ts >= $1 AND first_ts < $2
   GROUP BY 1, 2),
d AS (
  SELECT mesh_from,
         ((packet_id & 1023) - lag(packet_id & 1023) OVER (PARTITION BY mesh_from ORDER BY t, packet_id) + 1024) % 1024 AS gap
    FROM p)
SELECT mesh_from, count(*)::int AS pkts,
       (count(*) FILTER (WHERE gap BETWEEN 1 AND {NORMAL_MAX}))::int AS normal,
       (count(*) FILTER (WHERE gap BETWEEN 1 AND {HOLE_MAX}))::int AS pairs,
       coalesce(sum(gap - 1) FILTER (WHERE gap BETWEEN 1 AND {HOLE_MAX}), 0)::int AS holes,
       (count(*) FILTER (WHERE gap > {HOLE_MAX}))::int AS breaks,
       (count(*) FILTER (WHERE gap >= 1))::int AS nonzero
  FROM d GROUP BY mesh_from HAVING count(*) >= {MIN_PKTS}
"""

UPSERT = ("INSERT INTO measure_delivery (mesh_from, win, pkts, pairs, holes, breaks, share_counter, has_counter, delivery, computed_at)"
          " VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9, now())"
          " ON CONFLICT (mesh_from, win) DO UPDATE SET pkts=EXCLUDED.pkts, pairs=EXCLUDED.pairs, holes=EXCLUDED.holes,"
          " breaks=EXCLUDED.breaks, share_counter=EXCLUDED.share_counter, has_counter=EXCLUDED.has_counter,"
          " delivery=EXCLUDED.delivery, computed_at=now()")


def row_to_stats(r) -> dict:
    """Ред от SQL → същата сметка като summarize(); pkts = всички пакети в прозореца."""
    nonzero = int(r["nonzero"])
    share = int(r["normal"]) / nonzero if nonzero else 0.0
    pairs, holes = int(r["pairs"]), int(r["holes"])
    has = int(r["pkts"]) >= MIN_PKTS and share >= MIN_COUNTER and pairs > 0
    return {"pkts": int(r["pkts"]), "pairs": pairs, "holes": holes, "breaks": int(r["breaks"]),
            "share_counter": round(share, 4), "has_counter": has,
            "delivery": round(pairs / (pairs + holes), 4) if has else None}


async def compute(pool, win: str, now: dt.datetime | None = None) -> int:
    now = now or dt.datetime.now(dt.timezone.utc)
    rows = await fetch_limited(pool, SQL, now - WINDOWS[win], now, timeout="300s")
    stats = [(int(r["mesh_from"]), row_to_stats(r)) for r in rows]
    async with pool.acquire() as conn:
        async with conn.transaction():
            await conn.execute("DELETE FROM measure_delivery WHERE win = $1", win)
            await conn.executemany(UPSERT, [
                (n, win, s["pkts"], s["pairs"], s["holes"], s["breaks"], s["share_counter"],
                 s["has_counter"], s["delivery"]) for n, s in stats])
    return len(stats)
