"""№12: маркери на промени (change_marks) и сравнение 1 ч преди / 1 ч след — /marks, /marks/{id}/effect, /effects,
/overlays (маркери + дупки за чертичките и ивиците върху графиките; дупките са №18 — data_gaps).
Машина на времето (облик „spatial“): състоянието на мрежата по часове — едно повикване.
Гейт × мост от gw_bridge_1h, защити по мост от bridge_counters_1m, потоци на зоните от zone_counters_1m.
Само четене; всеки час е UTC начало на часа. hours клампва 1..72."""
from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from .. import changes
from ..gw_analytics import DIRECT, ZERO_UUID
from ..ingest import gaps
from ..security import CurrentUser, require_viewer

router = APIRouter(prefix="/v1/timeline", tags=["timeline"])


@router.get("")
async def timeline(request: Request, hours: int = Query(24, ge=1, le=72),
                   user: CurrentUser = Depends(require_viewer)):
    pool = request.app.state.pool
    now = dt.datetime.now(dt.timezone.utc).replace(minute=0, second=0, microsecond=0)
    start = now - dt.timedelta(hours=hours)
    labels = [(start + dt.timedelta(hours=i)).isoformat() for i in range(hours + 1)]
    idx = {(start + dt.timedelta(hours=i)): i for i in range(hours + 1)}

    gw = await pool.fetch(
        "SELECT gateway_id, bridge_key::text AS b, hour, packets, unique_pkts, first_wins, dup_copies"
        " FROM gw_bridge_1h WHERE hour >= $1 ORDER BY hour", start)
    gw_rows = [[r["gateway_id"], DIRECT if r["b"] == ZERO_UUID else r["b"], idx.get(r["hour"], -1),
                r["packets"], r["unique_pkts"], r["first_wins"], r["dup_copies"]]
               for r in gw if r["hour"] in idx]

    gd = await pool.fetch(
        "SELECT bridge_id::text AS b, date_trunc('hour', minute) AS hour, guard, verdict, sum(n)::bigint AS n"
        " FROM bridge_counters_1m WHERE minute >= $1 GROUP BY 1, 2, 3, 4", start)
    guards: dict[tuple, list[int]] = {}
    for r in gd:
        if r["hour"] not in idx:
            continue
        v = guards.setdefault((r["b"], idx[r["hour"]], r["guard"]), [0, 0, 0])
        v[{"pass": 0, "block": 1, "would_block": 2}[r["verdict"]]] += int(r["n"])
    guard_rows = [[b, h, g, *v] for (b, h, g), v in guards.items()]

    zr = await pool.fetch(
        "SELECT date_trunc('hour', minute) AS hour, src_zone, dst_zone, verdict, sum(n)::bigint AS n"
        " FROM zone_counters_1m WHERE minute >= $1 GROUP BY 1, 2, 3, 4", start)
    zone_rows = [[idx[r["hour"]], r["src_zone"], r["dst_zone"], r["verdict"], int(r["n"])] for r in zr if r["hour"] in idx]

    # Е1 т.7 (Сцена): изходът към ефира по часове — излезли / проба (simulate) / спрени от защитата на изхода
    ar = await pool.fetch(
        "SELECT date_trunc('hour', ts) AS hour,"
        "       count(*) FILTER (WHERE status IN ('sent', 'partial'))::int AS sent,"
        "       count(*) FILTER (WHERE status = 'simulated')::int AS sim,"
        "       count(*) FILTER (WHERE status = 'rejected'"
        "                          AND coalesce(reason, '') NOT IN ('restart', 'mode_changed'))::int AS rej"
        "  FROM outbound_log WHERE ts >= $1 GROUP BY 1", start)
    air_rows = [[idx[r["hour"]], r["sent"], r["sim"], r["rej"]] for r in ar if r["hour"] in idx]
    ob = getattr(request.app.state, "outbound", None)
    air_mode = (ob.settings.get("mode") if ob is not None and isinstance(getattr(ob, "settings", None), dict) else None)

    marks = await changes.marks_between(pool, start)
    gps = await gaps.gaps_between(pool, start)

    from .. import incident
    try:
        inc_win = incident.window_view(await incident.active(pool))
    except Exception:
        inc_win = None
    return {"data": {"incident": inc_win, "marks": marks, "gaps": gps, "hours": labels, "gw": gw_rows, "guards": guard_rows, "zones": zone_rows,
                     "air": air_rows, "air_mode": air_mode,
                     "cols": {"air": ["h", "sent", "simulated", "rejected"], "gw": ["gateway", "bridge", "h", "packets", "unique", "first_wins", "dup"],
                              "guards": ["bridge", "h", "guard", "pass", "block", "would_block"],
                              "zones": ["h", "src", "dst", "verdict", "n"]}}}


@router.get("/marks")
async def marks(request: Request, days: int = Query(30, ge=1, le=365), kind: str | None = None,
                user: CurrentUser = Depends(require_viewer)):
    start = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)
    out = await changes.marks_between(request.app.state.pool, start)
    return {"data": [m for m in out if kind is None or m["kind"] == kind]}


@router.get("/marks/{mark_id}/effect")
async def mark_effect(mark_id: int, request: Request, user: CurrentUser = Depends(require_viewer)):
    pool = request.app.state.pool
    r = await pool.fetchrow("SELECT id, ts, kind, action, subject, name, username, details FROM change_marks"
                            " WHERE id = $1", mark_id)
    if not r:
        raise HTTPException(status_code=404, detail="mark_not_found")
    return {"data": {"mark": changes.mark_out(r), "effect": await changes.effect(pool, dict(r))}}


@router.get("/effects")
async def effects(request: Request, kind: str = Query(..., pattern="^(filter|guard|bridge|zone)$"),
                  user: CurrentUser = Depends(require_viewer)):
    """Последната промяна по обект (филтър / мост-защита / мост / зона) със сравнението й — за реда „Ефект“."""
    pool = request.app.state.pool
    rows = await pool.fetch(
        "SELECT * FROM ("
        "  SELECT DISTINCT ON (subject, details->>'guard') id, ts, kind, action, subject, name, username, details"
        "    FROM change_marks WHERE kind = $1 AND ts > now() - interval '30 days'"
        "   ORDER BY subject, details->>'guard', ts DESC) t"
        " ORDER BY ts DESC LIMIT 100", kind)   # най-новите 100, не „първите по uuid“
    out = []
    for r in rows:
        out.append({"mark": changes.mark_out(r), "effect": await changes.effect(pool, dict(r))})
    return {"data": out}


@router.get("/overlays")
async def overlays(request: Request, days: int = Query(30, ge=1, le=365),
                   user: CurrentUser = Depends(require_viewer)):
    """Маркери на промени върху графиките (дупките в данните — виж №18)."""
    pool = request.app.state.pool
    start = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)
    return {"data": {"marks": await changes.marks_between(pool, start), "gaps": await gaps.gaps_between(pool, start)}}
