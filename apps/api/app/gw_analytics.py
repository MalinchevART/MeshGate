"""Ф3: изчисления за матрицата гейт × мост, припокриването и сравнението на
мостове. Прозорец ≤ 48 ч → от packet_obs (точно, по ухо); по-дълъг → от
gw_bridge_1h (само агрегатите; комбинации/латентност/пакетни множества не са
налични и се връщат като null)."""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import logging
import time
from collections import defaultdict

from .ingest.gw_rollup import ZERO_UUID, fetch_ears_rollup

log = logging.getLogger("meshgate.gw_analytics")

LIVE_MAX_H = 48
MAX_H = 24 * 365
DIRECT = "direct"


def clamp_hours(h: int) -> int:
    return min(max(int(h), 1), MAX_H)


def bkey(bridge_id) -> str:
    """Ключ на моста в отговорите: uuid или "direct"."""
    s = str(bridge_id) if bridge_id is not None else ZERO_UUID
    return DIRECT if s == ZERO_UUID else s


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


async def bridge_names(pool) -> dict[str, str]:
    rows = await pool.fetch("SELECT id::text AS id, name FROM bridge_configs ORDER BY name")
    out = {r["id"]: r["name"] for r in rows}
    out[DIRECT] = DIRECT
    return out


def bname(names: dict[str, str], key: str) -> str:
    return names.get(key) or f"изтрит мост {key[:8]}"


def _cell(packets=0, unique=0, wins=0, dups=0) -> dict:
    return {"packets": packets, "unique_pkts": unique, "first_wins": wins, "dup_copies": dups,
            "first_win_pct": round(100.0 * wins / packets, 1) if packets else None}


def _add(a: dict, b: dict) -> dict:
    return _cell(a["packets"] + b["packets"], a["unique_pkts"] + b["unique_pkts"],
                 a["first_wins"] + b["first_wins"], a["dup_copies"] + b["dup_copies"])


async def cells(pool, hours: int, gateway: str | None = None):
    """→ (source, {(gateway, bkey): cell})"""
    out: dict[tuple, dict] = {}
    if hours <= LIVE_MAX_H:
        now = _now()
        start = now - dt.timedelta(hours=hours)
        rows = await fetch_ears_rollup(pool, start, now + dt.timedelta(minutes=1), start)
        for r in rows:
            if gateway and r["gateway_id"] != gateway:
                continue
            k = (r["gateway_id"], bkey(r["bridge_id"]))
            c = _cell(r["packets"], r["unique_pkts"], r["first_wins"], r["dup_copies"])
            out[k] = _add(out[k], c) if k in out else c
        return "packet_obs", out
    rows = await pool.fetch(
        "SELECT gateway_id, bridge_id, sum(packets)::int AS packets, sum(unique_pkts)::int AS u,"
        " sum(first_wins)::int AS w, sum(dup_copies)::int AS d FROM gw_bridge_1h"
        " WHERE hour >= date_trunc('hour', now() - make_interval(hours => $1))"
        "   AND ($2::text IS NULL OR gateway_id = $2)"
        " GROUP BY gateway_id, bridge_id", hours, gateway)
    for r in rows:
        k = (r["gateway_id"], bkey(r["bridge_id"]))
        c = _cell(r["packets"], r["u"], r["w"], r["d"])
        out[k] = _add(out[k], c) if k in out else c
    return "gw_bridge_1h", out


def bridge_count_summary(cell_map: dict) -> dict:
    """Колко гейта са чути през 1, 2, ≥3 моста (директното не е мост)."""
    per_gw: dict[str, set] = defaultdict(set)
    for (gw, bk), c in cell_map.items():
        if c["packets"] > 0:
            if bk != DIRECT:
                per_gw[gw].add(bk)
            else:
                per_gw[gw]
    s = {"via_1": 0, "via_2": 0, "via_3plus": 0, "direct_only": 0, "gateways": len(per_gw)}
    for brs in per_gw.values():
        n = len(brs)
        if n == 0:
            s["direct_only"] += 1
        elif n == 1:
            s["via_1"] += 1
        elif n == 2:
            s["via_2"] += 1
        else:
            s["via_3plus"] += 1
    return s


async def _gw_info(names_res, pool, gids) -> dict[str, dict]:
    rows = await pool.fetch(
        "SELECT gateway_id, kind, trust, notes, node_num, credential_id::text AS credential_id,"
        " first_seen, last_heard, quarantine_state, quarantine_until FROM gateways WHERE gateway_id = ANY($1::text[])", list(gids))
    reg = {r["gateway_id"]: r for r in rows}
    st = {r["node_id"]: r["status"] for r in await pool.fetch(
        "SELECT node_id, status FROM node_registry WHERE node_id = ANY($1::text[])", [x.lower() for x in gids])}
    nm = await names_res.many(list(gids)) if names_res else {}
    out = {}
    for g in gids:
        i = nm.get(g) or {}
        r = reg.get(g)
        out[g] = {
            "gateway_id": g,
            "name": i.get("title") or g, "badge": i.get("badge"),
            "quality": i.get("quality"),
            "node_status": st.get(g.lower(), "unknown"),   # Ф6: unknown|partial|known
            "kind": r["kind"] if r else None,
            "trust": r["trust"] if r else "observed",
            "last_heard": r["last_heard"].isoformat() if r else None,
            "quarantine": r["quarantine_state"] if r else None,        # №9
            "quarantine_until": r["quarantine_until"].isoformat() if r and r["quarantine_until"] else None,
        }
    return out


# Тежките заявки (24 ч върху милиони уши ≈ секунди) се кешират за кратко, за да не
# ги натоварва полингът на страницата; ?fresh=1 заобикаля кеша (тестове, ръчна проверка).
CACHE_TTL_S = 10.0
_cache: dict[tuple, tuple[float, dict]] = {}


async def cached(key: tuple, fresh: bool, fn):
    now = time.monotonic()
    hit = _cache.get(key)
    if hit and not fresh and now - hit[0] < CACHE_TTL_S:
        return hit[1]
    val = await fn()
    if len(_cache) > 64:
        _cache.clear()
    _cache[key] = (time.monotonic(), val)
    return val


async def matrix(pool, names_res, hours: int, bridge: str | None = None, only: set[str] | None = None) -> dict:
    hours = clamp_hours(hours)
    source, cm = await cells(pool, hours)
    if only is not None:      # „Моята мрежа“: само моите гейтове и радиата зад MeshControl
        cm = {k: v for k, v in cm.items() if k[0].lower() in only}
    bn = await bridge_names(pool)
    seen = {bk for (_, bk) in cm}
    col_keys = [k for k in bn if k != DIRECT] + sorted(k for k in seen if k not in bn)
    col_keys.append(DIRECT)
    gws = sorted({g for (g, _) in cm})
    info = await _gw_info(names_res, pool, gws)
    sc = await load_scores(pool)
    zero = _cell()
    rows = []
    col_tot = {k: zero for k in col_keys}
    for g in gws:
        row_tot = zero
        cmap = {}
        for k in col_keys:
            c = cm.get((g, k))
            if c:
                cmap[k] = c
                row_tot = _add(row_tot, c)
                col_tot[k] = _add(col_tot[k], c)
        rows.append({**info[g], **score_view(sc.get(g)), "cells": cmap, "total": row_tot,
                     "uniqueness": round(row_tot["unique_pkts"] / row_tot["packets"], 3)
                     if row_tot["packets"] else None,
                     "bridges_heard": sorted(k for k in cmap if k != DIRECT)})
    rows.sort(key=lambda r: -r["total"]["packets"])
    # „само тук": гейтове, чути единствено през този мост/директно
    cols = []
    for k in col_keys:
        heard = [r for r in rows if k in r["cells"]]
        only = [r for r in heard if set(r["cells"]) == {k}]
        cols.append({"id": k, "name": bname(bn, k), "direct": k == DIRECT,
                     **(score_view(sc.get(k)) if k != DIRECT else {"score": None, "score_info": None}),
                     "gateways": len(heard), "only_here": len(only), "total": col_tot[k]})
    if bridge:   # филтър по мост: само гейтове, чути през него
        rows = [r for r in rows if bridge in r["cells"]]
    return {"hours": hours, "source": source, "bridges": cols, "gateways": rows,
            "totals": _add_all(col_tot.values()),
            "summary": bridge_count_summary(cm), "bridge_filter": bridge}


def _add_all(cs):
    t = _cell()
    for c in cs:
        t = _add(t, c)
    return t


# ---- припокриване (само packet_obs, ≤48 ч) ----

def _window(hours):
    now = _now()
    return now - dt.timedelta(hours=hours), now + dt.timedelta(minutes=1)


COMBOS_GW_SQL = f"""
SELECT gateway_id, bks, count(*)::int AS n FROM (
  SELECT gateway_id, mesh_from, packet_id,
         array_agg(DISTINCT coalesce(bridge_id, '{ZERO_UUID}'::uuid)::text) AS bks
    FROM packet_obs
   WHERE day >= (($1::timestamptz) AT TIME ZONE 'UTC')::date AND first_ts >= $1 AND first_ts < $2
   GROUP BY gateway_id, mesh_from, packet_id) t
 GROUP BY gateway_id, bks
"""
COMBOS_ALL_SQL = f"""
SELECT bks, count(*)::int AS n FROM (
  SELECT array_agg(DISTINCT coalesce(bridge_id, '{ZERO_UUID}'::uuid)::text) AS bks
    FROM packet_obs
   WHERE day >= (($1::timestamptz) AT TIME ZONE 'UTC')::date AND first_ts >= $1 AND first_ts < $2
   GROUP BY mesh_from, packet_id) t
 GROUP BY bks
"""
# латентност между мостове за един пакет ПРЕЗ ЕДИН ГЕЙТ (подредба по uuid; delta = b − a)
LAT_SQL = f"""
WITH e AS (
  SELECT mesh_from, packet_id, gateway_id, coalesce(bridge_id, '{ZERO_UUID}'::uuid) AS bk, first_ts
    FROM packet_obs
   WHERE day >= (($1::timestamptz) AT TIME ZONE 'UTC')::date AND first_ts >= $1 AND first_ts < $2
), pr AS (
  SELECT a.gateway_id, a.bk::text AS a, b.bk::text AS b,
         extract(epoch FROM (b.first_ts - a.first_ts)) * 1000 AS ms
    FROM e a JOIN e b ON a.mesh_from = b.mesh_from AND a.packet_id = b.packet_id
                     AND a.gateway_id = b.gateway_id AND a.bk < b.bk
)
SELECT gateway_id, a, b, count(*)::int AS n,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY abs(ms)) AS p50,
       percentile_cont(0.95) WITHIN GROUP (ORDER BY abs(ms)) AS p95,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY ms) AS p50_signed,
       100.0 * count(*) FILTER (WHERE ms > 0) / count(*) AS a_first_pct
  FROM pr GROUP BY GROUPING SETS ((gateway_id, a, b), (a, b))
"""


def _lat_row(r, bn) -> dict:
    a, b = bkey(r["a"]), bkey(r["b"])
    p = r["p50_signed"] or 0.0
    return {"a": bname(bn, a), "b": bname(bn, b), "a_id": a, "b_id": b, "n": r["n"],
            "p50_ms": round(r["p50"], 1), "p95_ms": round(r["p95"], 1),
            "p50_signed_ms": round(p, 1),   # >0: a е пред b
            "faster": bname(bn, a) if p > 0 else bname(bn, b) if p < 0 else None,
            "a_first_pct": round(r["a_first_pct"], 1)}


def _combo_list(rows, bn) -> list[dict]:
    out = [{"bridges": sorted(bname(bn, bkey(x)) for x in r["bks"]),
            "ids": sorted(bkey(x) for x in r["bks"]), "n": r["n"]} for r in rows]
    out.sort(key=lambda c: (-c["n"], c["bridges"]))
    return out


async def overlap(pool, names_res, hours: int) -> dict:
    hours = clamp_hours(hours)
    bn = await bridge_names(pool)
    source, cm = await cells(pool, hours)
    summary = bridge_count_summary(cm)
    if hours > LIVE_MAX_H:
        return {"hours": hours, "source": source, "gateways": [], "combos": None,
                "latency": None, "summary": summary,
                "note": "комбинации и латентност са налични само за прозорец ≤ 48 ч"}
    start, end = _window(hours)
    gw_rows = await pool.fetch(COMBOS_GW_SQL, start, end)
    all_rows = await pool.fetch(COMBOS_ALL_SQL, start, end)
    lat_rows = await pool.fetch(LAT_SQL, start, end)
    by_gw: dict[str, list] = defaultdict(list)
    for r in gw_rows:
        by_gw[r["gateway_id"]].append(r)
    lat_gw: dict[str, list] = defaultdict(list)
    lat_all = []
    for r in lat_rows:
        (lat_gw[r["gateway_id"]] if r["gateway_id"] is not None else lat_all).append(_lat_row(r, bn))
    gids = sorted(by_gw)
    info = await _gw_info(names_res, pool, gids)
    gws = []
    for g in gids:
        combos = _combo_list(by_gw[g], bn)
        gws.append({**info[g],
                    "only": {c["bridges"][0]: c["n"] for c in combos if len(c["bridges"]) == 1},
                    "combos": combos,
                    "latency": sorted(lat_gw.get(g, []), key=lambda x: -x["n"]),
                    "packets": sum(c["n"] for c in combos),
                    "bridges_heard": len({i for c in combos for i in c["ids"] if i != DIRECT})})
    gws.sort(key=lambda x: -x["packets"])
    return {"hours": hours, "source": source, "gateways": gws,
            "combos": _combo_list(all_rows, bn),
            "latency": sorted(lat_all, key=lambda x: -x["n"]),
            "summary": summary}


# ---- профил на гейт ----

async def profile(pool, names_res, gw: str, hours: int) -> dict | None:
    hours = clamp_hours(hours)
    bn = await bridge_names(pool)
    source, cm = await cells(pool, hours, gateway=gw)
    reg = await pool.fetchrow(
        "SELECT gateway_id, kind, trust, notes, node_num, credential_id::text AS credential_id,"
        " first_seen, last_heard FROM gateways WHERE gateway_id = $1", gw)
    if not reg and not cm:
        return None
    info = (await _gw_info(names_res, pool, [gw]))[gw]
    tot = _cell()
    via = []
    for (g, k), c in sorted(cm.items(), key=lambda kv: -kv[1]["packets"]):
        tot = _add(tot, c)
        via.append({"bridge_id": k, "bridge": bname(bn, k), **c})
    if hours <= LIVE_MAX_H:
        start, end = _window(hours)
        ch = await pool.fetch(
            "SELECT coalesce(channel, '?') AS channel, count(*)::int AS ears, sum(copies)::int AS copies"
            " FROM packet_obs WHERE gateway_id = $3 AND day >= (($1::timestamptz) AT TIME ZONE 'UTC')::date"
            " AND first_ts >= $1 AND first_ts < $2 GROUP BY 1 ORDER BY 2 DESC", start, end, gw)
        pn = await pool.fetch(
            "SELECT portnum, count(*)::int AS ears FROM packet_obs WHERE gateway_id = $3"
            " AND day >= (($1::timestamptz) AT TIME ZONE 'UTC')::date AND first_ts >= $1 AND first_ts < $2"
            " GROUP BY 1 ORDER BY 2 DESC", start, end, gw)
        channels = [{"channel": r["channel"], "packets": r["ears"], "copies": r["copies"]} for r in ch]
        portnums = [{"portnum": r["portnum"], "packets": r["ears"]} for r in pn]
    else:
        ch = await pool.fetch(
            "SELECT channel, packets FROM gateway_channels WHERE gateway_id = $1"
            " AND last_ts > now() - make_interval(hours => $2) ORDER BY packets DESC", gw, hours)
        channels = [{"channel": r["channel"], "packets": int(r["packets"])} for r in ch]
        portnums = None
    trend = await pool.fetch(
        "SELECT s.h AS hour, coalesce(sum(g.packets), 0)::int AS packets,"
        " coalesce(sum(g.unique_pkts), 0)::int AS unique_pkts, coalesce(sum(g.first_wins), 0)::int AS first_wins,"
        " coalesce(sum(g.dup_copies), 0)::int AS dup_copies"
        " FROM generate_series(date_trunc('hour', now()) - interval '23 hours',"
        "                      date_trunc('hour', now()), interval '1 hour') AS s(h)"
        " LEFT JOIN gw_bridge_1h g ON g.hour = s.h AND g.gateway_id = $1 GROUP BY s.h ORDER BY s.h", gw)
    return {
        **info, "hours": hours, "source": source,
        "first_seen": reg["first_seen"].isoformat() if reg else None,
        "node_num": reg["node_num"] if reg else None,
        "credential_id": reg["credential_id"] if reg else None,
        "notes": reg["notes"] if reg else None,
        "bridges": via, "total": tot,
        "uniqueness": round(tot["unique_pkts"] / tot["packets"], 3) if tot["packets"] else None,
        "channels": channels, "portnums": portnums,
        "trend_24h": [{"hour": r["hour"].isoformat(), "packets": r["packets"],
                       "unique_pkts": r["unique_pkts"], "first_wins": r["first_wins"],
                       "dup_copies": r["dup_copies"]} for r in trend],
    }


# ---- сравнение на два моста ----

def jaccard(a_only: int, b_only: int, both: int):
    d = a_only + b_only + both
    return round(both / d, 4) if d else None


async def compare(pool, a: str, b: str, hours: int) -> dict:
    """a, b — ключове (uuid или "direct"), вече валидирани."""
    hours = clamp_hours(hours)
    bn = await bridge_names(pool)
    ka = ZERO_UUID if a == DIRECT else a
    kb = ZERO_UUID if b == DIRECT else b
    out = {"hours": hours, "a": {"id": a, "name": bname(bn, a)}, "b": {"id": b, "name": bname(bn, b)}}
    if hours <= LIVE_MAX_H:
        start, end = _window(hours)
        base = ("FROM packet_obs WHERE day >= (($1::timestamptz) AT TIME ZONE 'UTC')::date"
                " AND first_ts >= $1 AND first_ts < $2"
                f" AND coalesce(bridge_id, '{ZERO_UUID}'::uuid) IN ($3::uuid, $4::uuid)")
        g = await pool.fetchrow(
            "SELECT count(*) FILTER (WHERE ina AND NOT inb)::int AS ao,"
            " count(*) FILTER (WHERE inb AND NOT ina)::int AS bo,"
            " count(*) FILTER (WHERE ina AND inb)::int AS both FROM ("
            f" SELECT gateway_id, bool_or(coalesce(bridge_id, '{ZERO_UUID}'::uuid) = $3::uuid) AS ina,"
            f" bool_or(coalesce(bridge_id, '{ZERO_UUID}'::uuid) = $4::uuid) AS inb {base}"
            " GROUP BY gateway_id) t", start, end, ka, kb)
        p = await pool.fetchrow(
            "SELECT count(*) FILTER (WHERE ina AND NOT inb)::int AS ao,"
            " count(*) FILTER (WHERE inb AND NOT ina)::int AS bo,"
            " count(*) FILTER (WHERE ina AND inb)::int AS both,"
            " percentile_cont(0.5) WITHIN GROUP (ORDER BY ms) FILTER (WHERE ina AND inb) AS p50,"
            " percentile_cont(0.95) WITHIN GROUP (ORDER BY abs(ms)) FILTER (WHERE ina AND inb) AS p95,"
            " 100.0 * count(*) FILTER (WHERE ina AND inb AND ms > 0) /"
            "   nullif(count(*) FILTER (WHERE ina AND inb), 0) AS a_first_pct FROM ("
            f" SELECT bool_or(coalesce(bridge_id, '{ZERO_UUID}'::uuid) = $3::uuid) AS ina,"
            f" bool_or(coalesce(bridge_id, '{ZERO_UUID}'::uuid) = $4::uuid) AS inb,"
            f" extract(epoch FROM (min(first_ts) FILTER (WHERE coalesce(bridge_id, '{ZERO_UUID}'::uuid) = $4::uuid)"
            f"  - min(first_ts) FILTER (WHERE coalesce(bridge_id, '{ZERO_UUID}'::uuid) = $3::uuid))) * 1000 AS ms"
            f" {base} GROUP BY mesh_from, packet_id) t", start, end, ka, kb)
        p50 = p["p50"]
        out.update({
            "source": "packet_obs",
            "gateways": {"only_a": g["ao"], "only_b": g["bo"], "both": g["both"],
                         "jaccard": jaccard(g["ao"], g["bo"], g["both"])},
            "packets": {"only_a": p["ao"], "only_b": p["bo"], "both": p["both"],
                        "jaccard": jaccard(p["ao"], p["bo"], p["both"])},
            "latency": {"n": p["both"],
                        "p50_signed_ms": round(p50, 1) if p50 is not None else None,  # >0: a е пред b
                        "p95_ms": round(p["p95"], 1) if p["p95"] is not None else None,
                        "a_first_pct": round(p["a_first_pct"], 1) if p["a_first_pct"] is not None else None,
                        "faster": (bname(bn, a) if p50 > 0 else bname(bn, b) if p50 < 0 else None)
                        if p50 is not None else None},
        })
        return out
    g = await pool.fetchrow(
        "SELECT count(*) FILTER (WHERE ina AND NOT inb)::int AS ao,"
        " count(*) FILTER (WHERE inb AND NOT ina)::int AS bo,"
        " count(*) FILTER (WHERE ina AND inb)::int AS both FROM ("
        " SELECT gateway_id, bool_or(bridge_key = $1::uuid) AS ina, bool_or(bridge_key = $2::uuid) AS inb"
        " FROM gw_bridge_1h WHERE hour >= date_trunc('hour', now() - make_interval(hours => $3))"
        "  AND bridge_key IN ($1::uuid, $2::uuid) AND packets > 0 GROUP BY gateway_id) t", ka, kb, hours)
    out.update({"source": "gw_bridge_1h",
                "gateways": {"only_a": g["ao"], "only_b": g["bo"], "both": g["both"],
                             "jaccard": jaccard(g["ao"], g["bo"], g["both"])},
                "packets": None, "latency": None,
                "note": "пакетните множества и латентността са налични само за прозорец ≤ 48 ч"})
    return out


# ---- №10: оценка на гейт и мост (0–100) ----
SCORE_WINDOW_H = 24
SCORE_MIN_PACKETS = 30
SCORE_EVERY_S = 3600
WEIGHTS = {"uniqueness": 30, "duplicates": 15, "latency": 15, "first_pct": 15, "anomalies": 25}
# кога съставката е с пълни точки (скалите са в SCALE; виж score_parts)
SCALE = {"uniqueness_full": 0.25, "dup_zero": 0.5, "latency_zero_ms": 2000.0, "first_full": 50.0,
         "anomaly_penalty": 50}


def score_parts(st: dict) -> list[dict]:
    """Чиста: статистика → съставки. st: packets, unique_pkts, first_wins, dup_copies,
    latency_p50_ms (None = няма многократно чути пакети), anomalies (брой отворени).
    value = суровата стойност, score = 0..100 за съставката, weight = дял в общата оценка."""
    pk = st.get("packets") or 0
    parts: list[dict] = []

    def add(key, value, score):
        parts.append({"key": key, "value": value, "score": None if score is None else round(score, 1),
                      "weight": WEIGHTS[key]})

    if pk > 0:
        u = st.get("unique_pkts", 0) / pk
        add("uniqueness", round(u, 4), min(1.0, u / SCALE["uniqueness_full"]) * 100)
        d = st.get("dup_copies", 0) / (pk + st.get("dup_copies", 0))
        add("duplicates", round(d, 4), (1 - min(1.0, d / SCALE["dup_zero"])) * 100)
        f = 100.0 * st.get("first_wins", 0) / pk
        add("first_pct", round(f, 1), min(1.0, f / SCALE["first_full"]) * 100)
    else:
        for k in ("uniqueness", "duplicates", "first_pct"):
            add(k, None, None)
    lat = st.get("latency_p50_ms")
    add("latency", None if lat is None else round(lat, 1),
        None if lat is None else (1 - min(1.0, lat / SCALE["latency_zero_ms"])) * 100)
    an = int(st.get("anomalies") or 0)
    add("anomalies", an, max(0.0, 100.0 - SCALE["anomaly_penalty"] * an))
    return parts


def score_total(parts: list[dict], packets: int) -> int | None:
    """Претеглена средна по наличните съставки; NULL при малко данни."""
    if packets < SCORE_MIN_PACKETS:
        return None
    have = [p for p in parts if p["score"] is not None]
    wsum = sum(p["weight"] for p in have)
    if wsum <= 0:
        return None
    for p in have:
        p["contrib"] = round(p["weight"] / wsum * p["score"], 1)
    return int(round(sum(p["weight"] * p["score"] for p in have) / wsum))


LAT_GW_SQL = """
WITH e AS (
  SELECT mesh_from, packet_id, gateway_id, min(first_ts) AS ts
    FROM packet_obs
   WHERE day >= (($1::timestamptz) AT TIME ZONE 'UTC')::date AND first_ts >= $1 AND first_ts < $2
   GROUP BY 1, 2, 3
), f AS (
  SELECT gateway_id, ts, min(ts) OVER w AS t0, count(*) OVER w AS n
    FROM e WINDOW w AS (PARTITION BY mesh_from, packet_id)
)
SELECT gateway_id, percentile_cont(0.5) WITHIN GROUP (ORDER BY extract(epoch FROM ts - t0) * 1000) AS p50
  FROM f WHERE n > 1 GROUP BY gateway_id
"""


async def compute_scores(pool, hours: int = SCORE_WINDOW_H) -> dict:
    """Смята оценките на всички гейтове и мостове за последните `hours` (≤48) и ги
    записва в gw_scores. → {"gateways": n, "bridges": n, "scores": {(type, id): score}}."""
    hours = min(clamp_hours(hours), LIVE_MAX_H)
    _, cm = await cells(pool, hours)
    now = _now()
    start = now - dt.timedelta(hours=hours)
    lat = {r["gateway_id"]: float(r["p50"]) for r in
           await pool.fetch(LAT_GW_SQL, start, now + dt.timedelta(minutes=1))}
    an: dict[tuple[str, str], int] = defaultdict(int)
    for r in await pool.fetch(
            "SELECT culprit->>'type' AS t, culprit->>'id' AS id, count(*)::int AS n FROM net_anomalies"
            " WHERE status <> 'resolved' AND culprit IS NOT NULL GROUP BY 1, 2"):
        an[(r["t"], (r["id"] or "").lower())] = r["n"]
    per_gw: dict[str, dict] = {}
    per_br: dict[str, dict] = {}
    for (g, bk), c in cm.items():
        per_gw[g] = _add(per_gw[g], c) if g in per_gw else c
        if bk != DIRECT:
            per_br[bk] = _add(per_br[bk], c) if bk in per_br else c
    out: dict[tuple, int | None] = {}
    rows = []
    for typ, src in (("gateway", per_gw), ("bridge", per_br)):
        for sid, c in src.items():
            st = {"packets": c["packets"], "unique_pkts": c["unique_pkts"],
                  "first_wins": c["first_wins"], "dup_copies": c["dup_copies"],
                  "latency_p50_ms": lat.get(sid) if typ == "gateway" else None,
                  "anomalies": an.get((typ, sid.lower()), 0)}
            parts = score_parts(st)
            sc = score_total(parts, c["packets"])
            out[(typ, sid)] = sc
            rows.append((typ, sid, sc, json.dumps(parts), hours, c["packets"]))
    if rows:
        await pool.executemany(
            "INSERT INTO gw_scores (subject_type, subject, score, components, window_h, packets, computed_at)"
            " VALUES ($1,$2,$3,$4::jsonb,$5,$6, now())"
            " ON CONFLICT (subject_type, subject) DO UPDATE SET score = EXCLUDED.score,"
            " components = EXCLUDED.components, window_h = EXCLUDED.window_h,"
            " packets = EXCLUDED.packets, computed_at = now()", rows)
    await pool.execute("DELETE FROM gw_scores WHERE computed_at < now() - interval '7 days'")
    return {"gateways": len(per_gw), "bridges": len(per_br), "scores": out}


def _jsonb_list(v):
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except ValueError:
            return []
    return v if isinstance(v, list) else []


async def load_scores(pool, subject_type: str | None = None) -> dict[str, dict]:
    """Готовите оценки от gw_scores: id → {score, parts, computed_at, packets, window_h}."""
    rows = await pool.fetch(
        "SELECT subject_type, subject, score, components, window_h, packets, computed_at FROM gw_scores"
        " WHERE ($1::text IS NULL OR subject_type = $1)", subject_type)
    return {r["subject"]: {"type": r["subject_type"], "score": r["score"],
                           "parts": _jsonb_list(r["components"]), "window_h": r["window_h"],
                           "packets": r["packets"], "computed_at": r["computed_at"].isoformat()}
            for r in rows}


def score_view(s: dict | None) -> dict:
    """Полетата за API отговорите: score (int|None) + score_info (разбивка)."""
    if not s:
        return {"score": None, "score_info": None}
    return {"score": s["score"], "score_info": {
        "parts": s["parts"], "computed_at": s["computed_at"], "packets": s["packets"],
        "window_h": s["window_h"], "min_packets": SCORE_MIN_PACKETS}}


class ScoreRunner:
    """Фонов цикъл: почасово смята оценките; после подава картата на policy engine-а."""

    def __init__(self, pool, policy=None, every_s: float = SCORE_EVERY_S):
        self.pool, self.policy, self.every_s = pool, policy, every_s
        self.last_run_at = None
        self.last_error: str | None = None
        self._task = None
        self._stop = asyncio.Event()

    async def run_once(self) -> dict:
        res = await compute_scores(self.pool)
        if self.policy is not None:
            await self.policy.refresh_scores()
        self.last_run_at = _now()
        self.last_error = None
        return {"gateways": res["gateways"], "bridges": res["bridges"]}

    def start(self, first_delay_s: float = 30.0) -> None:
        self._task = asyncio.create_task(self._loop(first_delay_s), name="gw-scores")

    async def _loop(self, first_delay_s: float) -> None:
        delay = first_delay_s
        while not self._stop.is_set():
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=delay)
                return
            except asyncio.TimeoutError:
                pass
            try:
                await self.run_once()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.last_error = f"{type(exc).__name__}: {exc}"
                log.exception("gw-scores: цикъл")
            delay = self.every_s

    async def stop(self) -> None:
        self._stop.set()
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass
