"""Ф7a: метрики върху packet_obs (ухо = подател × пакет × гейт × мост × ден) и
телеметрията в events. Чисти функции (за unit тестове, без БД) + SQL.

Определения (всички „по пакет" са по (mesh_from, packet_id)):
  uniqueness  — пакет, чут САМО през един гейт → „уникален" за него; абсолютен
                принос = брой такива пакети; възли, чути само през гейта
  dup_ratio   — (копия − уши) / копия на същото ухо (повторения от ЕДНО място)
                + дял пакети, чути и от друг гейт (кръстосано припокриване)
  hops        — hop_start − hop_limit по уши; само hop_start>0 и не през MQTT
  snr         — само хоп 0 (hop_start = hop_limit > 0, не през MQTT); останалото е
                отделно и маркирано (SNR на хоп>0 е на последния скок)
  airtime     — телеметрия (channel_util/air_util_tx), иначе оценка (Semtech) —
                винаги маркирана „оценка"
  traffic     — отделни пакети по portnum | канал | зона във времето
Резултатите се кешират 45 s (метриките са тежки SQL върху до 7 дни уши)."""
from __future__ import annotations

import datetime as dt
import math
import time
import uuid
from collections import defaultdict
from typing import Any

from ..gw_analytics import DIRECT, bname, bridge_names
from ..ingest.mesh_decode import PORTNUM_ENUM
from .airtime import mesh_airtime_ms, preset_for_channel

MAX_HOURS = 24 * 30
CACHE_TTL_S = 45.0
METRICS = ("uniqueness", "dup_ratio", "hops", "snr", "airtime", "channel_util", "traffic")
HEX = "'!' || lpad(to_hex(o.mesh_from), 8, '0')"
NUM = "^-?[0-9]+([.][0-9]+)?$"


# ---------------------------------------------------------------- кеш ----
_cache: dict[tuple, tuple[float, Any]] = {}


def cache_get(key: tuple):
    hit = _cache.get(key)
    if hit and time.monotonic() - hit[0] < CACHE_TTL_S:
        return hit[1]
    return None


def cache_put(key: tuple, value) -> None:
    if len(_cache) > 300:
        for k in sorted(_cache, key=lambda k: _cache[k][0])[:100]:
            _cache.pop(k, None)
    _cache[key] = (time.monotonic(), value)


def cache_clear() -> None:
    _cache.clear()


# ---------------------------------------------------------- филтри ------
class BadFilter(ValueError):
    pass


def clamp_h(hours: int | float | None, default: int = 24) -> int:
    try:
        h = int(hours) if hours is not None else default
    except (TypeError, ValueError):
        h = default
    return min(max(h, 1), MAX_HOURS)


def norm_bridge(bridge: str | None) -> str | None:
    if bridge in (None, ""):
        return None
    if bridge == DIRECT:
        return DIRECT
    try:
        return str(uuid.UUID(bridge))
    except ValueError as exc:
        raise BadFilter("bridge трябва да е uuid или 'direct'") from exc


def ears_where(hours: int, gateway: str | None = None, bridge: str | None = None,
               channel: str | None = None, zone: str | None = None,
               use_gateway: bool = True, now: dt.datetime | None = None) -> tuple[str, list]:
    """WHERE върху packet_obs (алиас o). $1 = начален ден, $2 = начален момент."""
    now = now or dt.datetime.now(dt.timezone.utc)
    start = now - dt.timedelta(hours=hours)
    params: list[Any] = [start.date(), start]
    conds = ["o.day >= $1", "o.first_ts >= $2"]

    def add(sql: str, val):
        params.append(val)
        conds.append(sql.replace("%", f"${len(params)}"))

    if gateway and use_gateway:
        add("o.gateway_id = %", gateway.lower())
    b = norm_bridge(bridge)
    if b == DIRECT:
        conds.append("o.bridge_id IS NULL")
    elif b:
        add("o.bridge_id = %::uuid", b)
    if channel:
        add("o.channel = %", channel)
    if zone:
        add("o.zone = %", zone)
    return " AND ".join(conds), params


def _meta(metric: str, hours: int, filters: dict) -> dict:
    return {"metric": metric, "hours": hours,
            "filters": {k: v for k, v in filters.items() if v},
            "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            "cache_ttl_s": CACHE_TTL_S}


async def _titles(names_res, ids: list[str]) -> dict[str, str]:
    if not names_res or not ids:
        return {}
    try:
        info = await names_res.many([i for i in ids if i and i.startswith("!")])
        return {k: (v.get("title") or k) for k, v in info.items()}
    except Exception:
        return {}


# ------------------------------------------------ чисти помощни функции ----
def quantiles(values: list[float], qs=(0.05, 0.25, 0.5, 0.75, 0.95)) -> dict:
    """Линейна интерполация (като percentile_cont). Празно → {}."""
    if not values:
        return {}
    v = sorted(values)
    out = {}
    for q in qs:
        pos = q * (len(v) - 1)
        lo = math.floor(pos)
        hi = min(lo + 1, len(v) - 1)
        out[f"p{int(round(q * 100))}"] = round(v[lo] + (v[hi] - v[lo]) * (pos - lo), 2)
    return out


def histogram(values: list[float], width: float) -> list[dict]:
    bins: dict[float, int] = defaultdict(int)
    for x in values:
        bins[math.floor(x / width) * width] += 1
    return [{"lo": lo, "hi": lo + width, "n": n} for lo, n in sorted(bins.items())]


def uniqueness_from_ears(ears: list[dict]) -> dict:
    """Еталон за SQL: ears = [{mesh_from, packet_id, gateway_id}] →
    {gateway: {total, only_here, only_nodes}} + {packets, nodes}."""
    by_pkt: dict[tuple, set] = defaultdict(set)
    by_node: dict[Any, set] = defaultdict(set)
    per_gw: dict[str, set] = defaultdict(set)
    for e in ears:
        k = (e["mesh_from"], e["packet_id"])
        by_pkt[k].add(e["gateway_id"])
        by_node[e["mesh_from"]].add(e["gateway_id"])
        per_gw[e["gateway_id"]].add(k)
    out = {g: {"total": len(p), "only_here": 0, "only_nodes": 0} for g, p in per_gw.items()}
    for gws in by_pkt.values():
        if len(gws) == 1:
            out[next(iter(gws))]["only_here"] += 1
    for gws in by_node.values():
        if len(gws) == 1:
            out[next(iter(gws))]["only_nodes"] += 1
    return {"gateways": out, "packets": len(by_pkt), "nodes": len(by_node)}


def share(a: int, b: int) -> float | None:
    return round(100.0 * a / b, 1) if b else None


# ------------------------------------------------------------ uniqueness ----
async def uniqueness(pool, names_res, hours=24, gateway=None, bridge=None, channel=None, zone=None) -> dict:
    hours = clamp_h(hours)
    where, params = ears_where(hours, gateway, bridge, channel, zone, use_gateway=False)
    rows = await pool.fetch(
        f"WITH e AS (SELECT o.mesh_from, o.packet_id, o.gateway_id FROM packet_obs o WHERE {where}),"
        " pk AS (SELECT mesh_from, packet_id, count(DISTINCT gateway_id) ng, min(gateway_id) g1"
        "        FROM e GROUP BY 1, 2),"
        " tot AS (SELECT gateway_id, count(DISTINCT (mesh_from, packet_id))::int total FROM e GROUP BY 1),"
        " uq AS (SELECT g1 gateway_id, count(*)::int only_here FROM pk WHERE ng = 1 GROUP BY 1),"
        " nd AS (SELECT mesh_from, count(DISTINCT gateway_id) ng, min(gateway_id) g1 FROM e GROUP BY 1),"
        " nq AS (SELECT g1 gateway_id, count(*)::int only_nodes FROM nd WHERE ng = 1 GROUP BY 1)"
        " SELECT t.gateway_id, t.total, coalesce(u.only_here, 0) only_here,"
        "        coalesce(n.only_nodes, 0) only_nodes,"
        "        (SELECT count(*)::int FROM pk) AS net_packets, (SELECT count(*)::int FROM nd) AS net_nodes"
        "   FROM tot t LEFT JOIN uq u USING (gateway_id) LEFT JOIN nq n USING (gateway_id)"
        "  ORDER BY only_here DESC, t.total DESC", *params)
    if gateway:
        rows = [r for r in rows if r["gateway_id"] == gateway.lower()]
    titles = await _titles(names_res, [r["gateway_id"] for r in rows])
    gws = [{"gateway_id": r["gateway_id"], "name": titles.get(r["gateway_id"]),
            "total_packets": r["total"], "only_here": r["only_here"],
            "unique_share_pct": share(r["only_here"], r["total"]),
            "only_nodes": r["only_nodes"]} for r in rows]
    net_p = rows[0]["net_packets"] if rows else 0
    net_n = rows[0]["net_nodes"] if rows else 0
    for g in gws:
        g["contribution_pct"] = share(g["only_here"], net_p)
    return {**_meta("uniqueness", hours, dict(gateway=gateway, bridge=bridge, channel=channel, zone=zone)),
            "network": {"packets": net_p, "nodes": net_n},
            "definition": "уникален пакет = чут през точно един гейт в прозореца; "
                          "абсолютен принос = само_тук; дял = само_тук / всички на гейта",
            "gateways": gws}


# ------------------------------------------------------------- dup_ratio ----
async def dup_ratio(pool, names_res, hours=24, gateway=None, bridge=None, channel=None, zone=None,
                    by: str = "gateway") -> dict:
    hours = clamp_h(hours)
    if by not in ("gateway", "bridge", "channel"):
        raise BadFilter("by трябва да е gateway|bridge|channel")
    dim = {"gateway": "o.gateway_id", "bridge": "coalesce(o.bridge_id::text, 'direct')",
           "channel": "coalesce(o.channel, '?')"}[by]
    where, params = ears_where(hours, gateway, bridge, channel, zone, use_gateway=False)
    rows = await pool.fetch(
        f"WITH e AS (SELECT o.mesh_from, o.packet_id, o.gateway_id, o.copies, {dim} AS k"
        f"           FROM packet_obs o WHERE {where}),"
        " pk AS (SELECT mesh_from, packet_id, count(DISTINCT gateway_id) ng FROM e GROUP BY 1, 2)"
        " SELECT e.k, count(*)::int ears, sum(e.copies)::int copies,"
        "        count(DISTINCT (e.mesh_from, e.packet_id))::int packets,"
        "        (count(DISTINCT (e.mesh_from, e.packet_id)) FILTER (WHERE pk.ng > 1))::int shared"
        "   FROM e JOIN pk USING (mesh_from, packet_id) GROUP BY e.k ORDER BY copies DESC", *params)
    if gateway and by == "gateway":
        rows = [r for r in rows if r["k"] == gateway.lower()]
    bn = await bridge_names(pool) if by == "bridge" else {}
    titles = await _titles(names_res, [r["k"] for r in rows]) if by == "gateway" else {}
    items = []
    for r in rows:
        dups = r["copies"] - r["ears"]
        items.append({
            "key": r["k"],
            "name": bname(bn, r["k"]) if by == "bridge" else titles.get(r["k"]),
            "ears": r["ears"], "copies": r["copies"], "dup_copies": dups,
            "dup_ratio_pct": share(dups, r["copies"]),
            "packets": r["packets"],
            "also_heard_elsewhere_pct": share(r["shared"], r["packets"]),
        })
    return {**_meta("dup_ratio", hours, dict(gateway=gateway, bridge=bridge, channel=channel, zone=zone)),
            "by": by, "items": items,
            "definition": "dup_ratio = повторени копия от същото ухо / всички копия; "
                          "also_heard_elsewhere = дял пакети, чути и от друг гейт"}


# ------------------------------------------------------------------ hops ----
async def hops(pool, names_res, hours=24, gateway=None, bridge=None, channel=None, zone=None) -> dict:
    hours = clamp_h(hours)
    where, params = ears_where(hours, gateway, bridge, channel, zone)
    ok = "o.hop_start > 0 AND o.hop_limit <= o.hop_start AND o.via_mqtt IS NOT TRUE"
    dist = await pool.fetch(
        f"SELECT (o.hop_start - o.hop_limit)::int h, count(*)::int n FROM packet_obs o"
        f" WHERE {where} AND {ok} GROUP BY 1 ORDER BY 1", *params)
    cnt = await pool.fetchrow(
        f"SELECT count(*) FILTER (WHERE o.via_mqtt IS TRUE)::int via_mqtt,"
        f" count(*) FILTER (WHERE o.hop_start IS NULL OR o.hop_start = 0)::int unknown,"
        f" count(*)::int total FROM packet_obs o WHERE {where}", *params)
    per = await pool.fetch(
        f"SELECT o.gateway_id, count(*)::int n, avg(o.hop_start - o.hop_limit)::float avg_hops,"
        f" (count(*) FILTER (WHERE o.hop_start = o.hop_limit))::int hop0,"
        f" max(o.hop_start - o.hop_limit)::int max_hops FROM packet_obs o"
        f" WHERE {where} AND {ok} GROUP BY 1 ORDER BY n DESC LIMIT 200", *params)
    titles = await _titles(names_res, [r["gateway_id"] for r in per])
    n_ok = sum(r["n"] for r in dist)
    return {**_meta("hops", hours, dict(gateway=gateway, bridge=bridge, channel=channel, zone=zone)),
            "distribution": [{"hops": r["h"], "n": r["n"], "pct": share(r["n"], n_ok)} for r in dist],
            "avg_hops": round(sum(r["h"] * r["n"] for r in dist) / n_ok, 2) if n_ok else None,
            "ears": cnt["total"], "counted": n_ok,
            "excluded": {"via_mqtt": cnt["via_mqtt"], "hop_start_unknown": cnt["unknown"]},
            "per_gateway": [{"gateway_id": r["gateway_id"], "name": titles.get(r["gateway_id"]),
                             "n": r["n"], "avg_hops": round(r["avg_hops"], 2), "hop0_pct": share(r["hop0"], r["n"]),
                             "max_hops": r["max_hops"]} for r in per],
            "definition": "хопове = hop_start − hop_limit по уши; без през-MQTT и без неизвестен hop_start"}


# ------------------------------------------------------------------- snr ----
async def snr(pool, names_res, hours=24, gateway=None, bridge=None, channel=None, zone=None) -> dict:
    hours = clamp_h(hours)
    where, params = ears_where(hours, gateway, bridge, channel, zone)
    h0 = "o.hop_start > 0 AND o.hop_start = o.hop_limit AND o.via_mqtt IS NOT TRUE"
    rows = await pool.fetch(
        f"SELECT o.gateway_id, o.rx_snr::float s FROM packet_obs o"
        f" WHERE {where} AND {h0} AND o.rx_snr IS NOT NULL", *params)
    other = await pool.fetchrow(
        f"SELECT count(*)::int n, percentile_cont(0.5) WITHIN GROUP (ORDER BY o.rx_snr)::float p50"
        f" FROM packet_obs o WHERE {where} AND o.rx_snr IS NOT NULL"
        f" AND NOT ({h0})", *params)
    vals = [r["s"] for r in rows]
    by_gw: dict[str, list[float]] = defaultdict(list)
    for r in rows:
        by_gw[r["gateway_id"]].append(r["s"])
    titles = await _titles(names_res, list(by_gw))
    return {**_meta("snr", hours, dict(gateway=gateway, bridge=bridge, channel=channel, zone=zone)),
            "hop0": {"n": len(vals), "quantiles": quantiles(vals), "histogram": histogram(vals, 2.0), "bin_db": 2.0},
            "per_gateway": sorted(
                [{"gateway_id": g, "name": titles.get(g), "n": len(v), "quantiles": quantiles(v)}
                 for g, v in by_gw.items() if len(v) >= 3], key=lambda x: -x["n"])[:100],
            "non_hop0": {"n": other["n"], "p50": round(other["p50"], 2) if other["p50"] is not None else None,
                         "flag": "SNR на хоп > 0 (или без hop_start / през MQTT) е на последния скок, "
                                 "не от източника — не се смесва с хоп 0"},
            "definition": "хоп 0 = hop_start = hop_limit > 0 и не през MQTT"}


# --------------------------------------------------------------- airtime ----
def _bucket_s(hours: int) -> int:
    return 300 if hours <= 3 else 900 if hours <= 12 else 3600 if hours <= 96 else 6 * 3600


def estimate_airtime(rows: list[dict]) -> dict:
    """rows: [{hour, channel, size, hops, n}] (отделни пакети, сгрупирани) →
    {hour_iso: {channel: airtime_s}} (оценка: всеки пакет се излъчва 1 + hops пъти)."""
    out: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for r in rows:
        ms = mesh_airtime_ms(r.get("size"), r.get("channel"))
        tx = 1 + max(int(r.get("hops") or 0), 0)
        out[r["hour"]][r.get("channel") or "?"] += ms * tx * int(r["n"]) / 1000.0
    return {h: dict(v) for h, v in out.items()}


async def _telemetry_series(pool, hours: int, gateway: str | None, channel: str | None) -> list[dict]:
    b = _bucket_s(hours)
    conds = ["e.ts >= now() - make_interval(hours => $1)", "e.event_type = 'meshtastic-telemetry'",
             f"e.payload->'decoded'->>'channel_util' ~ '{NUM}'"]
    params: list[Any] = [hours, b]
    if gateway:
        params.append(gateway.lower())
        conds.append(f"e.payload->'decoded'->>'gateway' = ${len(params)}")
    if channel:
        params.append(channel)
        conds.append(f"e.payload->'decoded'->>'channel' = ${len(params)}")
    rows = await pool.fetch(
        "SELECT to_timestamp(floor(extract(epoch FROM e.ts) / $2) * $2) AS t,"
        " avg((e.payload->'decoded'->>'channel_util')::float)::float cu_avg,"
        " max((e.payload->'decoded'->>'channel_util')::float)::float cu_max,"
        f" avg(CASE WHEN e.payload->'decoded'->>'air_util_tx' ~ '{NUM}'"
        "      THEN (e.payload->'decoded'->>'air_util_tx')::float END)::float au_avg,"
        " count(*)::int n, count(DISTINCT e.payload->'decoded'->>'node')::int nodes"
        " FROM events e WHERE " + " AND ".join(conds) + " GROUP BY 1 ORDER BY 1", *params)
    return [{"ts": r["t"].isoformat(), "channel_util_avg": round(r["cu_avg"], 2),
             "channel_util_max": round(r["cu_max"], 2),
             "air_util_tx_avg": round(r["au_avg"], 2) if r["au_avg"] is not None else None,
             "samples": r["n"], "nodes": r["nodes"]} for r in rows]


async def airtime(pool, names_res, hours=24, gateway=None, bridge=None, channel=None, zone=None) -> dict:
    hours = clamp_h(hours)
    tele = await _telemetry_series(pool, hours, gateway, channel)
    where, params = ears_where(hours, gateway, bridge, channel, zone)
    rows = await pool.fetch(
        "WITH p AS (SELECT o.mesh_from, o.packet_id, min(o.first_ts) ts, max(o.channel) channel,"
        "  max(o.size) size, greatest(max(CASE WHEN o.hop_start > 0 AND o.hop_limit <= o.hop_start"
        "    THEN o.hop_start - o.hop_limit END), 0) hops"
        f"  FROM packet_obs o WHERE {where} GROUP BY 1, 2)"
        " SELECT to_timestamp(floor(extract(epoch FROM ts) / 3600) * 3600) h, channel,"
        "  coalesce(size, 0)::int size, coalesce(hops, 0)::int hops, count(*)::int n,"
        "  (size IS NULL) AS size_unknown FROM p GROUP BY 1, 2, 3, 4, 6", *params)
    est = estimate_airtime([{"hour": r["h"].isoformat(), "channel": r["channel"], "size": r["size"],
                             "hops": r["hops"], "n": r["n"]} for r in rows])
    unknown = sum(r["n"] for r in rows if r["size_unknown"])
    total_pk = sum(r["n"] for r in rows)
    hours_series = []
    for h in sorted(est):
        per_ch = est[h]
        hours_series.append({"ts": h, "airtime_s": round(sum(per_ch.values()), 2),
                             "util_pct": round(100.0 * sum(per_ch.values()) / 3600.0, 3),
                             "by_channel": {c: round(v, 2) for c, v in sorted(per_ch.items())}})
    chans = sorted({r["channel"] or "?" for r in rows})
    return {**_meta("airtime", hours, dict(gateway=gateway, bridge=bridge, channel=channel, zone=zone)),
            "primary": "telemetry" if tele else "estimate",
            "telemetry": {"available": bool(tele), "series": tele,
                          "note": "channel_utilization / air_util_tx, докладвани от възлите (локален поглед)"},
            "estimate": {"label": "оценка", "series": hours_series,
                         "packets": total_pk, "size_unknown": unknown,
                         "presets": {c: preset_for_channel(None if c == "?" else c)[0]
                                     + ("" if preset_for_channel(None if c == "?" else c)[1] else " (предположение)")
                                     for c in chans},
                         "method": "Semtech LoRa airtime: 16 B хедър + payload, преамбюл 16; "
                                   "всеки пакет = 1 + макс. хопове излъчвания; без повторения/колизии"}}


async def channel_util(pool, names_res, hours=24, gateway=None, bridge=None, channel=None, zone=None) -> dict:
    hours = clamp_h(hours)
    series = await _telemetry_series(pool, hours, gateway, channel)
    last = series[-1] if series else None
    peak = max(series, key=lambda s: s["channel_util_max"]) if series else None
    return {**_meta("channel_util", hours, dict(gateway=gateway, channel=channel)),
            "available": bool(series), "series": series, "last": last, "peak": peak,
            "ignored_filters": [k for k, v in (("bridge", bridge), ("zone", zone)) if v],
            "note": "само от телеметрия на възлите; няма телеметрия → празно (виж airtime за оценка)"}


# --------------------------------------------------------------- traffic ----
def portnum_label(n: int | None) -> str:
    if n is None:
        return "?"
    name = PORTNUM_ENUM.get(int(n))
    return f"{name} ({n})" if name else str(n)


async def traffic(pool, names_res, hours=24, gateway=None, bridge=None, channel=None, zone=None,
                  by: str = "portnum") -> dict:
    hours = clamp_h(hours)
    if by not in ("portnum", "channel", "zone"):
        raise BadFilter("by трябва да е portnum|channel|zone")
    dim = {"portnum": "o.portnum::text", "channel": "coalesce(o.channel, '?')",
           "zone": "coalesce(o.zone, '?')"}[by]
    where, params = ears_where(hours, gateway, bridge, channel, zone)
    b = _bucket_s(hours)
    params.append(b)
    rows = await pool.fetch(
        f"SELECT to_timestamp(floor(extract(epoch FROM o.first_ts) / ${len(params)}) * ${len(params)}) t,"
        f" coalesce({dim}, '?') k, count(DISTINCT (o.mesh_from, o.packet_id))::int n"
        f" FROM packet_obs o WHERE {where} GROUP BY 1, 2 ORDER BY 1", *params)
    totals: dict[str, int] = defaultdict(int)
    series: dict[str, dict] = {}
    for r in rows:
        t = r["t"].isoformat()
        series.setdefault(t, {"ts": t, "counts": {}})["counts"][r["k"]] = r["n"]
        totals[r["k"]] += r["n"]
    label = (lambda k: portnum_label(int(k)) if k.lstrip("-").isdigit() else k) if by == "portnum" else (lambda k: k)
    return {**_meta("traffic", hours, dict(gateway=gateway, bridge=bridge, channel=channel, zone=zone)),
            "by": by, "bucket_s": b,
            "totals": [{"key": k, "label": label(k), "packets": n}
                       for k, n in sorted(totals.items(), key=lambda x: -x[1])],
            "series": list(series.values())}


# ---------------------------------------------------------- bridge-impact ----
async def bridge_impact(pool, names_res, bridge_id: str, hours=24) -> dict | None:
    """„Какво губим, ако изключим този мост": всичко, което в прозореца е чуто
    САМО през него (никога директно и никога през друг мост)."""
    hours = clamp_h(hours)
    bid = str(uuid.UUID(bridge_id))
    name = await pool.fetchval("SELECT name FROM bridge_configs WHERE id = $1::uuid", bid)
    if name is None:
        return None
    where, params = ears_where(hours)
    params.append(bid)
    p = f"${len(params)}::uuid"
    only = f"bool_and(coalesce(e.bridge_id = {p}, false))"
    base = (f"WITH e AS (SELECT o.mesh_from, o.packet_id, o.gateway_id, o.channel, o.bridge_id,"
            f" ({HEX}) AS node FROM packet_obs o WHERE {where})")
    tot = await pool.fetchrow(
        base + f", pk AS (SELECT mesh_from, packet_id, {only} only_b,"
        f" bool_or(coalesce(e.bridge_id = {p}, false)) any_b FROM e GROUP BY 1, 2)"
        " SELECT count(*)::int packets, (count(*) FILTER (WHERE any_b))::int via_bridge,"
        " (count(*) FILTER (WHERE only_b))::int only_packets FROM pk", *params)
    gws = await pool.fetch(
        base + f" SELECT e.gateway_id k, count(DISTINCT (e.mesh_from, e.packet_id))::int n FROM e"
        f" GROUP BY 1 HAVING {only} ORDER BY n DESC", *params)
    nodes = await pool.fetch(
        base + f" SELECT e.node k, count(DISTINCT e.packet_id)::int n FROM e"
        f" GROUP BY 1 HAVING {only} ORDER BY n DESC", *params)
    chans = await pool.fetch(
        base + f" SELECT coalesce(e.channel, '?') k, count(DISTINCT (e.mesh_from, e.packet_id))::int n FROM e"
        f" GROUP BY 1 HAVING {only} ORDER BY n DESC", *params)
    ng, nn = await pool.fetchrow(
        base + " SELECT count(DISTINCT gateway_id)::int, count(DISTINCT node)::int FROM e", *params[:2])
    titles = await _titles(names_res, [r["k"] for r in gws] + [r["k"] for r in nodes[:50]])
    lim = 50
    return {**_meta("bridge-impact", hours, {}),
            "bridge": {"id": bid, "name": name},
            "totals": {"packets": tot["packets"], "via_this_bridge": tot["via_bridge"],
                       "gateways": ng, "nodes": nn},
            "lose": {
                "packets": tot["only_packets"],
                "packets_pct": share(tot["only_packets"], tot["packets"]),
                "gateways": len(gws), "nodes": len(nodes), "channels": len(chans),
                "gateway_list": [{"gateway_id": r["k"], "name": titles.get(r["k"]), "packets": r["n"]}
                                 for r in gws[:lim]],
                "node_list": [{"node": r["k"], "name": titles.get(r["k"]), "packets": r["n"]}
                              for r in nodes[:lim]],
                "channel_list": [{"channel": r["k"], "packets": r["n"]} for r in chans[:lim]],
            },
            "definition": "губим = чуто в прозореца САМО през този мост (нито директно, нито през друг мост)"}


async def gateway_impact(pool, names_res, gateway_id: str, hours=24) -> dict | None:
    """„Какво губим без този гейт": нодове и канали, чути в прозореца САМО от него."""
    hours = clamp_h(hours)
    gw = gateway_id.strip().lower()
    known = await pool.fetchval("SELECT 1 FROM gateways WHERE lower(gateway_id) = $1", gw)
    where, params = ears_where(hours)
    params.append(gw)
    p = f"${len(params)}::text"
    only = f"bool_and(lower(e.gateway_id) = {p})"
    base = (f"WITH e AS (SELECT o.mesh_from, o.packet_id, o.gateway_id, o.channel,"
            f" ({HEX}) AS node FROM packet_obs o WHERE {where})")
    tot = await pool.fetchrow(
        base + f", pk AS (SELECT mesh_from, packet_id, {only} only_g, bool_or(lower(e.gateway_id) = {p}) any_g"
        " FROM e GROUP BY 1, 2) SELECT count(*)::int packets, (count(*) FILTER (WHERE any_g))::int via_gw,"
        " (count(*) FILTER (WHERE only_g))::int only_packets FROM pk", *params)
    if not known and not tot["via_gw"]:
        return None
    nodes = await pool.fetch(
        base + f" SELECT e.node k, count(DISTINCT e.packet_id)::int n FROM e GROUP BY 1 HAVING {only} ORDER BY n DESC", *params)
    chans = await pool.fetch(
        base + f" SELECT coalesce(e.channel, '?') k, count(DISTINCT (e.mesh_from, e.packet_id))::int n FROM e"
        f" GROUP BY 1 HAVING {only} ORDER BY n DESC", *params)
    nn = await pool.fetchval(base + " SELECT count(DISTINCT node)::int FROM e", *params[:2])
    lim = 50
    titles = await _titles(names_res, [r["k"] for r in nodes[:lim]])
    return {**_meta("gateway-impact", hours, {}),
            "gateway": {"id": gw},
            "totals": {"packets": tot["packets"], "via_this_gateway": tot["via_gw"], "nodes": nn},
            "lose": {"packets": tot["only_packets"], "packets_pct": share(tot["only_packets"], tot["packets"]),
                     "nodes": len(nodes), "channels": len(chans),
                     "node_list": [{"node": r["k"], "name": titles.get(r["k"]), "packets": r["n"]} for r in nodes[:lim]],
                     "channel_list": [{"channel": r["k"], "packets": r["n"]} for r in chans[:lim]]},
            "definition": "губим = чуто в прозореца САМО от този гейт (никой друг гейт не го е чул)"}


# --------------------------------------------------------------- summary ----
def build_findings(uniq: dict, dup: dict, anomalies: list[dict], impacts: list[dict],
                   util: dict | None) -> list[dict]:
    """Чиста функция: най-важните находки за прегледа (по сила, най-горе най-важното)."""
    f: list[dict] = []
    for a in anomalies[:5]:
        f.append({"severity": "high", "kind": "anomaly", "score": 100 + float(a.get("score") or 0),
                  "text": a["explain"], "link": {"type": "anomaly", "id": a["id"]}})
    for im in impacts:
        lose = im["lose"]
        if lose["packets"]:
            f.append({"severity": "info", "kind": "bridge_impact", "score": 50 + lose["packets_pct"] / 10
                      if lose["packets_pct"] else 50,
                      "text": f"Без моста „{im['bridge']['name']}“ губим {lose['packets']} пакета "
                              f"({lose['packets_pct']}%), {lose['gateways']} гейта и {lose['nodes']} възела.",
                      "link": {"type": "bridge", "id": im["bridge"]["id"]}})
    for g in uniq["gateways"][:3]:
        if g["only_here"] and (g["unique_share_pct"] or 0) >= 20:
            f.append({"severity": "info", "kind": "uniqueness", "score": 30 + (g["unique_share_pct"] or 0) / 10,
                      "text": f"Гейтът {g['name'] or g['gateway_id']} носи {g['only_here']} пакета, които никой друг "
                              f"не чува ({g['unique_share_pct']}% от неговите).",
                      "link": {"type": "gateway", "id": g["gateway_id"]}})
    for it in dup["items"]:
        if (it["dup_ratio_pct"] or 0) >= 30 and it["copies"] >= 50:
            f.append({"severity": "warn", "kind": "dup_ratio", "score": 60 + it["dup_ratio_pct"] / 10,
                      "text": f"{it['name'] or it['key']}: {it['dup_ratio_pct']}% от копията са повторения от същото място.",
                      "link": {"type": "gateway", "id": it["key"]}})
    if util and util.get("last") and util["last"]["channel_util_avg"] >= 25:
        f.append({"severity": "warn", "kind": "channel_util", "score": 70,
                  "text": f"Заетост на канала {util['last']['channel_util_avg']}% (по телеметрия) — над 25%.",
                  "link": None})
    f.sort(key=lambda x: -x["score"])
    return f[:10]


async def summary(pool, names_res, hours=24) -> dict:
    hours = clamp_h(hours)
    import asyncio
    where, params = ears_where(hours, use_gateway=False)
    uq, dp, util, bids = await asyncio.gather(
        uniqueness(pool, names_res, hours),
        dup_ratio(pool, names_res, hours, by="gateway"),
        channel_util(pool, names_res, min(hours, 6)),
        # само мостове с уши в прозореца и включени (тежката заявка е по мост)
        pool.fetch(f"SELECT DISTINCT o.bridge_id::text AS id FROM packet_obs o WHERE {where}"
                   " AND o.bridge_id IN (SELECT id FROM bridge_configs WHERE enabled)", *params))
    impacts = []
    for im in await asyncio.gather(*[bridge_impact(pool, names_res, r["id"], hours) for r in bids[:6]]):
        if im:
            impacts.append(im)
    rows = await pool.fetch(
        "SELECT id, kind, subject, score, explain, culprit, status, last_ts FROM net_anomalies"
        " WHERE status = 'open' ORDER BY score DESC, last_ts DESC LIMIT 5")
    anomalies = [{"id": r["id"], "kind": r["kind"], "subject": r["subject"], "score": r["score"],
                  "explain": r["explain"]} for r in rows]
    open_n = await pool.fetchval("SELECT count(*)::int FROM net_anomalies WHERE status = 'open'")
    return {**_meta("summary", hours, {}),
            "network": uq["network"], "gateways": len(uq["gateways"]),
            "anomalies_open": open_n, "findings": build_findings(uq, dp, anomalies, impacts, util)}


FUNCS = {"uniqueness": uniqueness, "dup_ratio": dup_ratio, "hops": hops, "snr": snr,
         "airtime": airtime, "channel_util": channel_util, "traffic": traffic}
