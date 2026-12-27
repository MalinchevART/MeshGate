"""Ф5: строги анализи на СОБСТВЕН гейт (само mode=own). „Строги“, защото данните
са от собствен, доверен източник: SNR/RSSI само на хоп 0 (hop_start==hop_limit,
не през MQTT), собствена телеметрия, наличност по ритъма на гейта и сравнение
„брокерен изглед срещу собствен“. Чистите функции са отделени за unit тестове."""
from __future__ import annotations

import datetime as dt
import math
import statistics

from .gw_analytics import _now, bname, bridge_names, clamp_hours

MAX_STRICT_H = 24 * 14
SNR_BIN = 2.0
RSSI_BIN = 5.0


def histogram(values: list[float], width: float) -> list[dict]:
    """Хистограма с фиксирана ширина на кошница: [{lo, hi, n}] (само непразните, по lo)."""
    bins: dict[float, int] = {}
    for v in values:
        lo = math.floor(v / width) * width
        bins[lo] = bins.get(lo, 0) + 1
    return [{"lo": lo, "hi": lo + width, "n": n} for lo, n in sorted(bins.items())]


def stats(values: list[float]) -> dict | None:
    if not values:
        return None
    return {"n": len(values), "min": min(values), "max": max(values),
            "mean": round(sum(values) / len(values), 2),
            "p50": round(statistics.median(values), 2)}


def availability(ts: list[float], start: float, end: float, n_times: float = 5.0,
                 min_gap_s: float = 60.0) -> dict:
    """Наличност по ритъма: нормален ритъм = медианата на интервалите между
    последователните съобщения; мълчание = пауза > n_times × ритъм (поне min_gap_s).
    availability_pct = 1 − (общата пауза над прага ÷ прозореца)."""
    ts = sorted(t for t in ts if start <= t <= end)
    window = max(end - start, 1.0)
    if len(ts) < 3:
        return {"rhythm_s": None, "threshold_s": None, "silences": [], "availability_pct": None,
                "messages": len(ts), "note": "твърде малко данни за ритъм (<3 съобщения)"}
    gaps = [b - a for a, b in zip(ts, ts[1:])]
    rhythm = max(statistics.median(gaps), 0.001)
    thr = max(rhythm * n_times, min_gap_s)
    sil = []
    down = 0.0
    pts = [start] + ts + [end]
    for a, b in zip(pts, pts[1:]):
        if b - a > thr:
            sil.append({"from": dt.datetime.fromtimestamp(a, dt.timezone.utc).isoformat(),
                        "to": dt.datetime.fromtimestamp(b, dt.timezone.utc).isoformat(),
                        "seconds": round(b - a)})
            down += b - a
    sil.sort(key=lambda x: -x["seconds"])
    return {"rhythm_s": round(rhythm, 1), "threshold_s": round(thr, 1),
            "silences": sil[:20], "silence_count": len(sil),
            "availability_pct": round(100.0 * max(0.0, 1 - down / window), 1),
            "messages": len(ts)}


def _series_stats(vals: list[float]) -> dict | None:
    if not vals:
        return None
    return {"n": len(vals), "avg": round(sum(vals) / len(vals), 2), "max": round(max(vals), 2),
            "last": round(vals[-1], 2)}


async def strict(pool, names_res, gw: str, hours: int, n_times: float = 5.0) -> dict:
    hours = min(clamp_hours(hours), MAX_STRICT_H)
    end = _now()
    start = end - dt.timedelta(hours=hours)
    day0 = start.date()
    base = " FROM packet_obs WHERE gateway_id = $1 AND bridge_id IS NULL AND day >= $2 AND first_ts >= $3"
    # хоп 0: чут директно по радио (не през MQTT), hop_start известен и = hop_limit
    h0 = await pool.fetch(
        "SELECT rx_snr, rx_rssi" + base +
        " AND hop_start > 0 AND hop_start = hop_limit AND via_mqtt IS NOT TRUE", gw, day0, start)
    snr = [float(r["rx_snr"]) for r in h0 if r["rx_snr"] is not None]
    rssi = [float(r["rx_rssi"]) for r in h0 if r["rx_rssi"] is not None]
    hops = await pool.fetch(
        "SELECT (hop_start - hop_limit) AS hops, count(*)::int AS n" + base +
        " AND hop_start > 0 AND hop_limit <= hop_start AND via_mqtt IS NOT TRUE GROUP BY 1 ORDER BY 1",
        gw, day0, start)
    unknown = await pool.fetchval(
        "SELECT count(*)::int" + base + " AND (hop_start IS NULL OR hop_start = 0)", gw, day0, start)
    # собствена телеметрия: пакети, ПОДАДЕНИ от самия гейт И качени от него
    tele = await pool.fetch(
        "SELECT p.ts, e.payload->'decoded'->>'channel_util' AS cu, e.payload->'decoded'->>'air_util_tx' AS au,"
        " e.payload->'decoded'->>'battery' AS bat"
        " FROM packets p JOIN events e ON e.packet_id = p.id"
        " WHERE p.from_node = $1 AND p.gateway_node = $1 AND p.packet_type = 'meshtastic-telemetry'"
        " AND p.ts >= $2 ORDER BY p.ts", gw, start)

    def _f(x):
        try:
            return float(x) if x is not None else None
        except ValueError:
            return None
    cu = [(r["ts"], _f(r["cu"])) for r in tele if _f(r["cu"]) is not None]
    au = [(r["ts"], _f(r["au"])) for r in tele if _f(r["au"]) is not None]
    step = max(1, len(tele) // 120)
    points = [{"ts": r["ts"].isoformat(), "channel_utilization": _f(r["cu"]),
               "air_util_tx": _f(r["au"])} for r in tele[::step]]
    # наличност: всички уши на гейта (директни) по минути
    rows = await pool.fetch(
        "SELECT extract(epoch FROM date_trunc('minute', first_ts)) AS m" + base +
        " GROUP BY 1 ORDER BY 1", gw, day0, start)
    avail = availability([float(r["m"]) for r in rows], start.timestamp(), end.timestamp(), n_times)
    # брокерен изглед срещу собствен
    bv = await pool.fetch(
        "WITH own AS (SELECT DISTINCT mesh_from, packet_id" + base + ")"
        " SELECT b.bridge_id::text AS bridge_id, count(DISTINCT (o.mesh_from, o.packet_id))::int AS n"
        "   FROM own o JOIN packet_obs b ON b.packet_id = o.packet_id AND b.mesh_from = o.mesh_from"
        "  WHERE b.bridge_id IS NOT NULL AND b.day >= $2 - 1 GROUP BY 1", gw, day0, start)
    own_n = await pool.fetchval(
        "SELECT count(DISTINCT (mesh_from, packet_id))::int" + base, gw, day0, start)
    any_n = await pool.fetchval(
        "WITH own AS (SELECT DISTINCT mesh_from, packet_id" + base + ")"
        " SELECT count(*)::int FROM own o WHERE EXISTS (SELECT 1 FROM packet_obs b"
        " WHERE b.packet_id = o.packet_id AND b.mesh_from = o.mesh_from AND b.bridge_id IS NOT NULL"
        " AND b.day >= $2 - 1)", gw, day0, start)
    bn = await bridge_names(pool)
    info = (await names_res.many([gw])).get(gw) if names_res else None
    reg = await pool.fetchrow(
        "SELECT trust, notes, last_heard FROM gateways WHERE gateway_id = $1", gw)
    return {
        "gateway_id": gw, "name": (info or {}).get("title") or gw, "hours": hours,
        "window": {"from": start.isoformat(), "to": end.isoformat()},
        "last_heard": reg["last_heard"].isoformat() if reg else None,
        "hop0": {
            "n": len(h0),
            "rule": "hop_start == hop_limit, hop_start > 0, не през MQTT (via_mqtt≠true)",
            "snr": {"stats": stats(snr), "histogram": histogram(snr, SNR_BIN), "bin_db": SNR_BIN},
            "rssi": {"stats": stats(rssi), "histogram": histogram(rssi, RSSI_BIN), "bin_db": RSSI_BIN},
        },
        "hops": {"distribution": [{"hops": int(r["hops"]), "n": r["n"]} for r in hops],
                 "unknown": unknown or 0},
        "telemetry": {
            "n": len(tele),
            "channel_utilization": _series_stats([v for _, v in cu]),
            "air_util_tx": _series_stats([v for _, v in au]),
            "points": points,
            "note": "само пакети с from=гейта, качени от същия гейт (собствен изглед)",
        },
        "availability": avail,
        "broker_view": {
            "own_heard": own_n or 0, "also_via_bridges": any_n or 0,
            "pct": round(100.0 * (any_n or 0) / own_n, 1) if own_n else None,
            "by_bridge": sorted(
                [{"bridge_id": r["bridge_id"], "bridge": bname(bn, r["bridge_id"]), "n": r["n"]}
                 for r in bv], key=lambda x: -x["n"]),
            "note": "дял от пакетите, чути от гейта директно, които се появяват и през публичен мост",
        },
    }
