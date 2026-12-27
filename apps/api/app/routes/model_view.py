"""Етап 8 API: моделът на защитната стена като картина — пръстени на доверието и потоци на каналите.

GET /v1/model?h=24
  levels   — нивата 1–7: режим, брой точки, какво е минало / спряно / щеше да спре от
             фабричните правила и опознаването на нивото (броячите на правилата за h часа)
  points   — точките (най-шумните до 400): ниво, вид, състояние, фаза на опознаване, пакети
  channels — най-шумните канали (до 14): списък 1/2/непознат, кои точки ги носят
  stops    — филтрите в ядрото и в точка, които спират канал от точка (за червените линии)
Само четене. Всяко нещо носи къде води кликът (to)."""
from __future__ import annotations

import json
import time
from urllib.parse import quote
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Request

from ..endpoints.factory import LEVEL_NAMES, learning_points
from ..endpoints.model import ZONE_BAND, state_of
from ..security import CurrentUser, require_perm

router = APIRouter(prefix="/v1/model", tags=["model"])

PHASE_KEY = {-1: "none", 0: "listen", 1: "list1", 2: "list2"}
MAX_POINTS = 400
MAX_CHANNELS = 14
# 7 дни върху packet_obs е тежко (~милиони реда) — изгледът се пази 5 мин; 24 ч — 30 с; 1 ч — без кеш
CACHE_S = {168: 300.0, 24: 30.0}
_CACHE: dict[int, tuple[float, dict]] = {}


def _j(v):
    return v if isinstance(v, dict) else json.loads(v or "{}")


@router.get("")
async def model(request: Request, h: int = 24, user: CurrentUser = Depends(require_perm("zones", "view"))):
    pool = request.app.state.pool
    h = max(1, min(int(h), 168))
    hit = _CACHE.get(h)
    if hit and time.monotonic() - hit[0] < CACHE_S.get(h, 0):
        return hit[1]
    now = datetime.now(timezone.utc)
    lvrows = {r["level"]: r for r in await pool.fetch(
        "SELECT level, mode, enabled, learn_list1_h, learn_list2_h FROM zone_levels")}
    async with pool.acquire() as conn:
        pts = await learning_points(conn, lvrows, now)
    # броячите на фабричните правила по ниво (вкл. опознаването), за h часа
    cnt: dict[int, dict[str, int]] = {}
    for r in await pool.fetch(
            "SELECT f.factory_level AS lv, c.verdict, sum(c.n)::bigint AS n FROM filter_counters_1m c"
            "  JOIN filter_rules f ON f.id = c.rule_id"
            " WHERE f.factory_level IS NOT NULL AND c.minute > now() - make_interval(hours => $1)"
            "   AND split_part(f.factory_key, ':', 2) !~ '^(learn|l2block_|out_)'"   # като стълбата: етап 7 отделно
            " GROUP BY 1, 2", h):
        cnt.setdefault(int(r["lv"]), {})[r["verdict"]] = int(r["n"])
    last = {r["g"]: r["t"] for r in await pool.fetch(
        "SELECT lower(gateway_id) AS g, last_heard AS t FROM gateways WHERE kind = 'mqtt'")}
    gpk = {r["g"]: int(r["n"]) for r in await pool.fetch(
        "SELECT lower(gateway_id) AS g, sum(packets)::bigint AS n FROM gw_bridge_1h"
        " WHERE hour > now() - make_interval(hours => $1) GROUP BY 1", h)}
    names = {r["g"]: r["n"] for r in await pool.fetch(
        "SELECT lower(node_id) AS g, coalesce(long_name, short_name) AS n FROM node_registry"
        " WHERE node_id IN (SELECT lower(ref_id) FROM endpoints WHERE kind = 'gateway')")}
    points = []
    for p in pts:
        g = p["ref_id"].lower() if p["kind"] == "gateway" else None
        points.append({
            "id": p["id"], "kind": p["kind"], "ref_id": p["ref_id"],
            "name": (names.get(g) if g else None) or p["name"] or p["ref_id"],
            "level": int(p["trust_level"]), "phase": PHASE_KEY[p["phase"].phase], "profile": p["profile"],
            "state": state_of(last.get(g), now) if g else "unknown",
            "packets": gpk.get(g, 0) if g else None, "to": f"/points/{p['id']}",
        })
    points.sort(key=lambda x: (-(x["packets"] or 0), x["name"].lower()))
    hidden = max(0, len(points) - MAX_POINTS)
    points = points[:MAX_POINTS]
    ids_by_gw = {x["ref_id"].lower(): x["id"] for x in points if x["kind"] == "gateway"}
    # каналите: списъкът им и кои гейтове ги носят
    lists = {r["channel"]: int(r["list_no"]) for r in await pool.fetch("SELECT channel, list_no FROM known_channels")}
    # пакети ЗА ПЕРИОДА (ушите в packet_obs — един ред на пакет и гейт); gateway_channels.packets е натрупан брояч.
    # „_other“ е служебната кофа за пакети без канал (карта и др.) — не е канал
    chrows = await pool.fetch(
        "SELECT channel, lower(gateway_id) AS g, count(*)::bigint AS n FROM packet_obs"
        " WHERE day >= ((now() - make_interval(hours => $1)) AT TIME ZONE 'UTC')::date"   # day е UTC денят
        "   AND first_ts > now() - make_interval(hours => $1)"
        "   AND channel IS NOT NULL AND channel NOT IN ('', '_other')"
        " GROUP BY 1, 2", h)
    by_ch: dict[str, dict] = {}
    for r in chrows:
        c = by_ch.setdefault(r["channel"], {"channel": r["channel"], "packets": 0, "points": []})
        c["packets"] += int(r["n"])
        if r["g"] in ids_by_gw:
            c["points"].append({"id": ids_by_gw[r["g"]], "packets": int(r["n"])})
    channels = sorted(by_ch.values(), key=lambda c: -c["packets"])[:MAX_CHANNELS]
    for c in channels:
        c["list"] = lists.get(c["channel"])
        c["points"] = sorted(c["points"], key=lambda x: -x["packets"])[:10]
        c["to"] = f"/packets?channel={quote(c['channel'])}"
    # спирания по канал: филтър в ядрото (origin_context.core) и филтър в точка с канали
    stops = []
    for r in await pool.fetch(
            "SELECT id::text AS id, name, mode, enabled, match, origin_context, endpoint_id::text AS eid, direction"
            "  FROM filter_rules WHERE enabled AND factory_key IS NULL AND action = 'deny'"
            "   AND (origin_context ? 'core' OR endpoint_id IS NOT NULL)"):
        m, oc = _j(r["match"]), _j(r["origin_context"])
        chans = m.get("channels") or []
        if not chans:
            continue
        scope = "all"
        if "core" in oc:
            src = (oc["core"].get("source") or {}).get("id")
            pid = ids_by_gw.get(str(src).lower()) if src else None
            kind = "core"
            scope = str(oc["core"].get("to") or "all")      # all | bridge:<id> | air:<гейт> — спира само натам
        else:
            pid, kind = r["eid"], "point"
        stops.append({"id": r["id"], "name": r["name"], "mode": r["mode"], "kind": kind, "point": pid,
                      "channels": chans, "direction": r["direction"] or "in", "scope": scope,
                      "to": f"/filters?id={r['id']}"})       # самото правило, не празна форма
    per: dict[int, int] = {}
    for p in pts:
        per[int(p["trust_level"])] = per.get(int(p["trust_level"]), 0) + 1
    levels = []
    for lv in range(1, 8):
        z = lvrows.get(lv)
        c = cnt.get(lv, {})
        levels.append({"level": lv, "name": LEVEL_NAMES[lv], "band": ZONE_BAND[lv],
                       "mode": "off" if z is not None and not z["enabled"] else (z["mode"] if z else "dry_run"),
                       "points": per.get(lv, 0), "pass": c.get("pass", 0), "would_deny": c.get("would_deny", 0),
                       "deny": c.get("deny", 0), "to": f"/points?level={lv}"})
    res = {"data": {"h": h, "levels": levels, "points": points, "hidden_points": hidden,
                     "channels": channels, "stops": stops, "relays": [], "now": now.isoformat()}}
    _CACHE[h] = (time.monotonic(), res)
    return res
