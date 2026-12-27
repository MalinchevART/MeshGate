"""Идея 4 — диференциална фотометрия: „гейтът оглушал“.

За ЕДИН И СЪЩ пакет, чут от два гейта на хоп 0 (hop_start = hop_limit > 0, не през MQTT), разликата
SNR(A) − SNR(B) не зависи от подателя (мощност и антена се съкращават). Дневната медиана по
двойка е нормата (на живо ±1 dB). Гейт G е оглушал, когато спрямо НЯКОЛКО партньора едновременно
най-новият ден се отклонява от нормата им (медиана на предходните ≤14 дни, поне 3) надолу с
повече от THRESH_DB. Само един партньор не стига — не се знае кой от двамата се е променил."""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from typing import Iterable

from .common import fetch_limited, median

MIN_N = 5            # общи пакета на ден, за да се брои дневната медиана
BASE_DAYS = 14
BASE_MIN = 3
THRESH_DB = 5.0
MIN_PARTNERS = 2
MIN_SHARE = 0.6      # дял от партньорите с отклонение
BACKFILL_DAYS = 14

SQL = """
WITH ear AS (
  SELECT mesh_from, packet_id, gateway_id, day, max(rx_snr) AS snr
    FROM packet_obs
   WHERE day >= $1::date AND day <= $2::date
     AND hop_start > 0 AND hop_start = hop_limit AND via_mqtt IS NOT TRUE AND rx_snr IS NOT NULL
   GROUP BY 1, 2, 3, 4)
SELECT a.day, a.gateway_id AS gw_a, b.gateway_id AS gw_b, count(*)::int AS n,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY a.snr - b.snr) AS med
  FROM ear a JOIN ear b ON a.mesh_from = b.mesh_from AND a.packet_id = b.packet_id
                        AND a.day = b.day AND a.gateway_id < b.gateway_id
 GROUP BY 1, 2, 3 HAVING count(*) >= %d
""" % MIN_N


async def compute(pool, today: dt.date | None = None) -> int:
    today = today or dt.datetime.now(dt.timezone.utc).date()
    empty = not await pool.fetchval("SELECT EXISTS (SELECT 1 FROM measure_gw_diff_1d)")
    d0 = today - dt.timedelta(days=BACKFILL_DAYS if empty else 1)
    rows = await fetch_limited(pool, SQL, d0, today, timeout="300s")
    async with pool.acquire() as conn:
        async with conn.transaction():
            await conn.execute("DELETE FROM measure_gw_diff_1d WHERE day >= $1 AND day <= $2", d0, today)
            await conn.executemany(
                "INSERT INTO measure_gw_diff_1d (day, gw_a, gw_b, n, median_db) VALUES ($1,$2,$3,$4,$5)",
                [(r["day"], r["gw_a"], r["gw_b"], r["n"], float(r["med"])) for r in rows])
    return len(rows)


def pair_deviation(days: dict[dt.date, tuple[int, float]], ref: dt.date) -> dict | None:
    """days: {ден: (n, медиана A−B)} за ЕДНА двойка. → {latest_day, latest, baseline, dev} (за A−B)
    или None, ако няма достатъчно данни или последният ден е остарял (повече от 1 ден преди ref)."""
    good = sorted((d, v[1]) for d, v in days.items() if v[0] >= MIN_N)
    if not good:
        return None
    latest_day, latest = good[-1]
    if (ref - latest_day).days > 1:
        return None
    base = [m for d, m in good[:-1] if 0 < (latest_day - d).days <= BASE_DAYS]
    if len(base) < BASE_MIN:
        return None
    b = median(base)
    return {"latest_day": latest_day, "latest": latest, "baseline": b, "dev": latest - b}


def evaluate(series: dict[tuple[str, str], dict[dt.date, tuple[int, float]]], ref: dt.date) -> dict:
    """series: {(gw_a, gw_b): {ден: (n, медиана A−B)}} с gw_a < gw_b.
    → {"gateways": {gw: {"partners": [{partner, dev, baseline, latest, day}], "deaf": bool, "deaf_db": float|None,
                           "n_partners": int, "n_dev": int}}, "pairs": {(a,b): dev-dict}}"""
    per_gw: dict[str, list[dict]] = defaultdict(list)
    pairs = {}
    for (a, b), days in series.items():
        pd = pair_deviation(days, ref)
        if pd is None:
            continue
        pairs[(a, b)] = pd
        # от гледната точка на a: разлика a−b; от гледната точка на b: b−a (обърнат знак)
        per_gw[a].append({"partner": b, "dev": pd["dev"], "baseline": pd["baseline"], "latest": pd["latest"],
                          "day": pd["latest_day"]})
        per_gw[b].append({"partner": a, "dev": -pd["dev"], "baseline": -pd["baseline"], "latest": -pd["latest"],
                          "day": pd["latest_day"]})
    out = {}
    for g, ps in per_gw.items():
        neg = [p for p in ps if p["dev"] <= -THRESH_DB]
        deaf = len(neg) >= MIN_PARTNERS and len(neg) / len(ps) >= MIN_SHARE
        out[g] = {"partners": sorted(ps, key=lambda p: p["dev"]), "n_partners": len(ps), "n_dev": len(neg),
                  "deaf": deaf, "deaf_db": round(-median([p["dev"] for p in neg]), 1) if deaf else None}
    return {"gateways": out, "pairs": pairs}


async def load_series(pool, days: int = BACKFILL_DAYS + 1, gw: str | None = None):
    rows = await pool.fetch(
        "SELECT day, gw_a, gw_b, n, median_db FROM measure_gw_diff_1d WHERE day >= current_date - $1::int"
        " AND ($2::text IS NULL OR gw_a = $2 OR gw_b = $2) ORDER BY day", days, gw)
    s: dict = defaultdict(dict)
    for r in rows:
        s[(r["gw_a"], r["gw_b"])][r["day"]] = (r["n"], float(r["median_db"]))
    return s


def findings_from(ev: dict) -> list[dict]:
    """Гейтовете с deaf=True → записи за аномалия (без имена; имената се слагат от викащия)."""
    out = []
    for g, d in ev["gateways"].items():
        if d["deaf"]:
            out.append({"gateway": g, "db": d["deaf_db"], "partners": d["n_dev"], "of": d["n_partners"],
                        "details": [p for p in d["partners"] if p["dev"] <= -THRESH_DB]})
    return out


async def run(ctx, recompute: bool = True) -> int:
    """Задача: дневните медиани → оценка → аномалия „гейт оглушал“ (жизнен цикъл в anomalies.apply)."""
    from ..analytics import detectors as D
    from . import anomalies
    pool, names = ctx["pool"], ctx.get("names")
    n = await compute(pool) if recompute else 0
    ref = dt.datetime.now(dt.timezone.utc).date()
    ev = evaluate(await load_series(pool), ref)
    fs = []
    for f in findings_from(ev):
        g = f["gateway"]
        who = (await names.title(g)) if names is not None else g
        fs.append(D.Finding(
            "gateway_deaf", g, round(float(f["db"]), 1), 86400,
            f"Гейтът {who} чува с около {f['db']:.0f} dB по-слабо от съседите си "
            f"(спрямо {f['partners']} от {f['of']} гейта, в сравнение с обичайното за него). "
            "Провери антената, конектора и околния шум.",
            {"type": "gateway", "id": g, "name": who},
            {"db": f["db"], "partners": [{"gateway": p["partner"], "dev_db": round(p["dev"], 1),
                                          "baseline_db": round(p["baseline"], 1), "latest_db": round(p["latest"], 1),
                                          "day": str(p["day"])} for p in f["details"]],
             "approx": False}))
    await anomalies.apply(pool, fs, ctx.get("on_anomaly"))
    return n
