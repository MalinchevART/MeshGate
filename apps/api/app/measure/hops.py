"""Идея 7 — пределна полза от скок („епидемиология на наводнението“).

За всеки пакет и всеки гейт се взема най-малкият брой изминати скокове (hop_start − hop_limit,
само уши с известни hop-ове и не през MQTT). Тогава:
  new_ears[h]      — гейтове, чули пакета ПЪРВИ път на скок h (нови слушатели на този скок);
  pkts_reaching[h] — пакети, видени поне на скок h (т.е. препратени h пъти);
  airtime_ms[h]    — оценка на ефира: пакетите на скок h × време на пакет (Semtech, по канала).
Препоръка: най-малкият hop_limit L, при който натрупаният дял нови уши е ≥ THRESHOLD.

Приблизително: „слушател“ е гейт, не всеки нод; ефирът на скок ≥1 е долна граница (едно препредаване
на пакет, макар релетата да са няколко); размерът е от packet_obs.size, каналът → preset по името."""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from typing import Iterable, Mapping

from ..analytics.airtime import mesh_airtime_ms
from .common import WINDOWS, fetch_limited

MAX_HOP = 7
THRESHOLD = 0.999
MIN_EARS = 200

_E = ", ".join(f"(count(*) FILTER (WHERE h = {i}))::int AS e{i}" for i in range(MAX_HOP + 1))
SQL = f"""
WITH ear AS (
  SELECT mesh_from, packet_id, gateway_id, least(min(hop_start - hop_limit), {MAX_HOP})::int AS h,
         max(size) AS size, max(channel) AS channel
    FROM packet_obs
   WHERE day >= (($1::timestamptz) AT TIME ZONE 'UTC')::date AND first_ts >= $1 AND first_ts < $2
     AND hop_start > 0 AND hop_limit IS NOT NULL AND hop_start >= hop_limit AND via_mqtt IS NOT TRUE
   GROUP BY mesh_from, packet_id, gateway_id),
pk AS (
  SELECT mesh_from, packet_id, max(h) AS maxh, max(size) AS size, max(channel) AS channel, {_E}
    FROM ear GROUP BY mesh_from, packet_id)
SELECT coalesce(channel, '') AS channel, coalesce(size, 0) AS size, maxh, count(*)::int AS pkts,
       {", ".join(f"sum(e{i})::int AS e{i}" for i in range(MAX_HOP + 1))}
  FROM pk GROUP BY 1, 2, 3
"""


def tally(rows: Iterable[Mapping]) -> list[dict]:
    """Редове (канал, размер, най-голям скок, пакети, e0..e7) → таблица по скок. Чиста функция."""
    new = [0] * (MAX_HOP + 1)
    reach = [0] * (MAX_HOP + 1)
    air = [0.0] * (MAX_HOP + 1)
    for r in rows:
        at = mesh_airtime_ms(int(r["size"] or 0), r["channel"] or None)
        for h in range(MAX_HOP + 1):
            new[h] += int(r[f"e{h}"])
            if h <= int(r["maxh"]):
                reach[h] += int(r["pkts"])
                air[h] += int(r["pkts"]) * at
    top = max((h for h in range(MAX_HOP + 1) if reach[h] or new[h]), default=-1)
    return [{"hop": h, "new_ears": new[h], "pkts_reaching": reach[h], "airtime_ms": round(air[h], 1)}
            for h in range(top + 1)]


def recommend(table: list[dict], threshold: float = THRESHOLD) -> dict | None:
    """→ {hop_limit, covered, listeners_beyond, airtime_beyond, ...} или None при малко данни."""
    total = sum(t["new_ears"] for t in table)
    if total < MIN_EARS:
        return None
    cum = 0
    chosen = table[-1]["hop"]
    for t in table:
        cum += t["new_ears"]
        if cum / total >= threshold:
            chosen = t["hop"]
            break
    limit = max(chosen, 1)
    covered = sum(t["new_ears"] for t in table if t["hop"] <= limit) / total
    air_all = sum(t["airtime_ms"] for t in table)
    air_beyond = sum(t["airtime_ms"] for t in table if t["hop"] > limit)
    return {"hop_limit": limit, "covered": covered, "listeners_beyond": 1 - covered,
            "airtime_beyond": air_beyond / air_all if air_all else 0.0, "total_ears": total,
            "threshold": threshold}


def sentence(rec: dict | None, window_label: str = "") -> str:
    if rec is None:
        return f"Малко данни за препоръка (под {MIN_EARS} първи чувания с известни скокове)."
    pc = lambda x: f"{x * 100:.1f}".replace(".", ",")
    s = (f"За твоята мрежа{window_label} hop_limit {rec['hop_limit']} носи {pc(rec['covered'])} % от слушателите (гейтовете)")
    if rec["airtime_beyond"] > 0.0005:
        s += (f"; скоковете над него добавят {pc(rec['listeners_beyond'])} % нови слушатели, но струват "
              f"около {pc(rec['airtime_beyond'])} % от оценения ефир")
    return s + ". Приблизително."


async def compute(pool, win: str, now: dt.datetime | None = None) -> int:
    now = now or dt.datetime.now(dt.timezone.utc)
    rows = await fetch_limited(pool, SQL, now - WINDOWS[win], now, timeout="300s")
    table = tally(rows)
    async with pool.acquire() as conn:
        async with conn.transaction():
            await conn.execute("DELETE FROM measure_hops WHERE win = $1", win)
            await conn.executemany(
                "INSERT INTO measure_hops (win, hop, new_ears, pkts_reaching, airtime_ms) VALUES ($1,$2,$3,$4,$5)",
                [(win, t["hop"], t["new_ears"], t["pkts_reaching"], t["airtime_ms"]) for t in table])
    return len(table)
