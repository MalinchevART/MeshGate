"""Идея 2 — улов и повторен улов: колко НЕ сме чули.

Два гейта са два „улова“ на едни и същи пакети (само хоп 0, не през MQTT). За двойка (А, Б):
  only_a, only_b, both = чути само от А, само от Б и от двата; seen = само_А + само_Б + и_двата.
  Чао (долна граница при различна „чуваемост“ на пакетите, bias-corrected, 2 улова):
      N_chao = seen + (1/2) · f1·(f1−1) / (2·(f2+1)),   f1 = only_a + only_b,   f2 = both
  Chapman (консервативна оценка при равна чуваемост):
      N_chap = (nA+1)(nB+1)/(both+1) − 1,   nA = only_a + both,  nB = only_b + both
  нечути ≈ N − seen. „Трети гейт“: със средна вероятност за улов p = (nA+nB)/(2·N_chap) очакваме
  поне p·(N_chap − seen) нови пакета → дял от seen (third_gain).
Приблизително: при много различни гейтове Чао е силно над Chapman — показват се и двете.
Само при поне MIN_BOTH общи (20 пакета / 10 нода)."""
from __future__ import annotations

import datetime as dt

from .common import fetch_limited

MIN_BOTH = {"packets": 20, "nodes": 10}
WINDOW = {"packets": dt.timedelta(hours=24), "nodes": dt.timedelta(days=7)}
KEEP = 100


def estimate(only_a: int, only_b: int, both: int) -> dict | None:
    seen = only_a + only_b + both
    if both <= 0 or seen <= 0:
        return None
    f1, f2 = only_a + only_b, both
    chao = seen + 0.5 * f1 * (f1 - 1) / (2 * (f2 + 1))
    na, nb = only_a + both, only_b + both
    chap = (na + 1) * (nb + 1) / (both + 1) - 1
    chap = max(chap, seen)
    unseen_cons = chap - seen
    p = (na + nb) / (2 * chap)
    return {"seen": seen, "chao": chao, "unseen": chao - seen, "chapman": chap,
            "unseen_conservative": unseen_cons, "third_gain": p * unseen_cons / seen}


_KEY = {"packets": ("mesh_from, packet_id", "mesh_from, packet_id, gateway_id"),
        "nodes": ("mesh_from", "mesh_from, gateway_id")}


def sql(unit: str) -> str:
    key, cols = _KEY[unit]
    return f"""
WITH e AS (
  SELECT DISTINCT {cols} FROM packet_obs
   WHERE day >= (($1::timestamptz) AT TIME ZONE 'UTC')::date AND first_ts >= $1 AND first_ts < $2
     AND hop_start > 0 AND hop_start = hop_limit AND via_mqtt IS NOT TRUE),
g AS (SELECT gateway_id, count(*)::int AS n FROM e GROUP BY 1),
c AS (
  SELECT a.gateway_id AS ga, b.gateway_id AS gb, count(*)::int AS nab
    FROM e a JOIN e b USING ({key}) WHERE a.gateway_id < b.gateway_id
   GROUP BY 1, 2 HAVING count(*) >= {MIN_BOTH[unit]})
SELECT c.ga, c.gb, x.n AS na, y.n AS nb, c.nab FROM c
  JOIN g x ON x.gateway_id = c.ga JOIN g y ON y.gateway_id = c.gb
 ORDER BY c.nab DESC LIMIT {KEEP}
"""


async def compute(pool, unit: str, now: dt.datetime | None = None) -> int:
    now = now or dt.datetime.now(dt.timezone.utc)
    rows = await fetch_limited(pool, sql(unit), now - WINDOW[unit], now, timeout="300s")
    out = []
    for r in rows:
        oa, ob, both = r["na"] - r["nab"], r["nb"] - r["nab"], r["nab"]
        e = estimate(oa, ob, both)
        if e:
            out.append((unit, r["ga"], r["gb"], oa, ob, both, e["seen"], e["chao"], e["unseen"], e["chapman"], e["third_gain"]))
    async with pool.acquire() as conn:
        async with conn.transaction():
            await conn.execute("DELETE FROM measure_capture WHERE unit = $1", unit)
            await conn.executemany(
                "INSERT INTO measure_capture (unit, gw_a, gw_b, only_a, only_b, in_both, seen, chao, unseen, chapman, third_gain)"
                " VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11)", out)
    return len(out)
