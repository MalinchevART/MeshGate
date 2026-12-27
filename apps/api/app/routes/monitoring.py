"""/v1/monitoring/* — данните зад „Наблюдение“: мрежата с пътищата, предпочитаните, най-доброто време, сервисите."""
from __future__ import annotations

import re
import time

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel

from .. import monitoring as mon
from .. import selfhealth, servicelog
from ..maptiles import tiles, valid
from ..readcache import cached_read, drop as drop_cached
from ..util import parse_before
from ..security import CurrentUser, audit, get_setting, require_operator, require_viewer

router = APIRouter(prefix="/v1/monitoring", tags=["monitoring"])
NODE_RE = re.compile(r"^![0-9a-f]{8}$")


@router.get("/network")
@cached_read("mon-network", ttl=10, stale=60)
async def network(request: Request, win: str = "24", user: CurrentUser = Depends(require_viewer)):
    """win: now (30 минути) · 24 · 48 · all (седмица) — за колко назад са връзките и броят пакети."""
    if win not in mon.WINDOWS:
        raise HTTPException(status_code=422, detail="bad_window")
    return {"data": await mon.network(request.app.state.pool, request.app.state, win)}


class FavIn(BaseModel):
    on: bool


@router.put("/favorites/{node_id}")
async def favorite(node_id: str, body: FavIn, request: Request, user: CurrentUser = Depends(require_operator)):
    """Звездата: един списък „Предпочитани“ за цялата програма. За тях се вдига и аларма, когато замълчат."""
    nid = node_id.strip().lower()
    if not NODE_RE.match(nid):
        raise HTTPException(status_code=422, detail="bad_node_id")
    pool = request.app.state.pool
    if body.on:
        await pool.execute("INSERT INTO favorites (node_id, added_by) VALUES ($1, $2) ON CONFLICT DO NOTHING", nid, user.username)
    else:
        await pool.execute("DELETE FROM favorites WHERE node_id = $1", nid)
    await audit(pool, user, "node.favorite", "node", nid, {"on": body.on})
    drop_cached(request.app, "mon-")
    return {"data": {"id": nid, "on": body.on}}


@router.get("/quality")
@cached_read("mon-quality", ttl=60, stale=300)
async def quality(request: Request, group: str = "all", ids: str = "", tz: str = "Europe/Sofia",
                  user: CurrentUser = Depends(require_viewer)):
    """Кога се чува най-добре. group: all · mine · suite · fav; ids: избрани устройства през запетая (печелят пред групата)."""
    if group not in mon.GROUPS:
        raise HTTPException(status_code=422, detail="bad_group")
    pool = request.app.state.pool
    if not await pool.fetchval("SELECT count(*) FROM pg_timezone_names WHERE name = $1", tz):
        raise HTTPException(status_code=422, detail="bad_timezone")
    pick = [x.strip().lower() for x in ids.split(",") if NODE_RE.match(x.strip().lower())][:200]
    sel = set(pick) if pick else None if group == "all" else (await mon.group_sets(pool))[group]
    return {"data": {**await mon.quality(pool, sel, tz=tz), "devices": None if sel is None else len(sel)}}


DROP_SHOW_S = 900      # изхвърленото от опашка се вижда 15 минути, не само до следващата проверка
SERVICES = ("mqtt", "database", "ingest", "bridges", "queues", "disk", "backup")


async def services_state(state) -> list[dict]:
    """Седемте сервиса, всеки с UP или с причината, поради която не е."""
    comp = {}
    try:
        await state.adapter.status()
        comp["mqtt"] = ("up", None)
    except Exception as e:      # noqa: BLE001
        comp["mqtt"] = ("down", str(e)[:200] or type(e).__name__)
    m, checks = None, []
    try:
        prev = getattr(state, "services_prev", None)
        if prev is None:
            prev = state.services_prev = {}
        m = await selfhealth.collect(state, prev)
        for k, n in m["dropped_new"].items():
            if n > 0:
                prev[f"at_{k}"] = time.time()
        checks = selfhealth.evaluate(m, await get_setting(state.pool, "selfhealth", {}))
        comp["database"] = ("up", None)
    except Exception as e:      # noqa: BLE001
        comp["database"] = ("down", str(e)[:200])
    by = {c["check"]: c for c in checks}
    lv = {"ok": "up", "warn": "warn", "crit": "down", "unknown": "up"}
    lag = by.get("ingest_lag", {})
    comp["ingest"] = ("down", None) if not state.ingest.healthy else (lv[lag.get("status", "ok")], None)
    bad = [b.name for bid, b in state.bridge.bridges.items() if b.health == "down" and not state.bridge.is_test_bridge(b)]
    comp["bridges"] = ("warn" if len(bad) < len(state.bridge.bridges) else "down", ", ".join(bad)) if bad else ("up", None)
    q = [k for k in selfhealth.QUEUES if m and time.time() - prev.get(f"at_{k}", 0) < DROP_SHOW_S]
    comp["queues"] = ("warn", ", ".join(q)) if q else ("up", None)
    comp["disk"] = (lv[by.get("disk", {}).get("status", "ok")], None)
    bk = by.get("backup", {})
    comp["backup"] = (lv[bk.get("status", "ok")], (m or {}).get("backup", {}).get("last_error"))
    val = {"ingest": lag.get("value"), "disk": by.get("disk", {}).get("value"), "database": by.get("db_size", {}).get("value"),
           "backup": round(m["backup"]["age_s"] / 3600, 1) if m and m["backup"]["age_s"] is not None else None}
    now = time.time()
    since = getattr(state, "services_since", None)
    if since is None:
        since = state.services_since = {}
    out = []
    for s in SERVICES:
        st, why = comp.get(s, ("up", None))
        if since.get(s, (None,))[0] != st:
            since[s] = (st, now)
        out.append({"id": s, "state": st, "why": why, "value": val.get(s), "since": None if st == "up" else since[s][1]})
    return out


@router.get("/services")
@cached_read("mon-services", ttl=5, stale=20)
async def services(request: Request, user: CurrentUser = Depends(require_viewer)):
    return {"data": {"services": await services_state(request.app.state)}}


@router.get("/services/{service}/log")
async def service_log(service: str, request: Request, user: CurrentUser = Depends(require_operator)):
    if service not in SERVICES:
        raise HTTPException(status_code=404, detail="not_found")
    rows = servicelog.ring.lines(service if service in servicelog.SERVICES else None, 0 if service in servicelog.SERVICES else 30)
    head = f"MeshGate, сервис {service}, {time.strftime('%Y-%m-%d %H:%M:%S')}, от последния старт на програмата, редове: {len(rows)}\n\n"
    await audit(request.app.state.pool, user, "system.service_log", "service", service, {"lines": len(rows)})
    return Response(head + "\n".join(rows) + "\n", media_type="text/plain; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="meshgate-{service}.log"'})


@router.get("/stopped")
async def stopped(request: Request, before: str | None = None, limit: int = 200, user: CurrentUser = Depends(require_viewer)):
    """„Спрени“: какво мостовете и защитите не са пуснали и защо. Спряното не се пази като пакет — остава само този запис."""
    args: list = [min(max(limit, 1), 200)]
    cond = ""
    if before:
        args.append(parse_before(before))
        cond = " AND e.ts < $2"
    rows = await request.app.state.pool.fetch(
        "SELECT e.id::text AS id, e.ts, e.topic, e.decision, e.reason, b.name AS bridge FROM bridge_events e"
        " LEFT JOIN bridge_configs b ON b.id = e.bridge_id WHERE e.decision IN ('guard_block', 'rate_limited', 'reject')" + cond +
        " ORDER BY e.ts DESC LIMIT $1", *args)
    return {"data": [{**dict(r), "ts": r["ts"].isoformat()} for r in rows],
            "next_before": rows[-1]["ts"].isoformat() if len(rows) == args[0] else None}


@router.get("/tiles/{src}/{z}/{x}/{y}")
async def tile(src: str, z: int, x: int, y: int, user: CurrentUser = Depends(require_viewer)):
    if not valid(src, z, x, y):
        raise HTTPException(status_code=404, detail="not_found")
    got = await tiles.get(src, z, x, y)
    if got is None:
        return Response(status_code=204, headers={"Cache-Control": "no-store"})
    return Response(got[0], media_type=got[1], headers={"Cache-Control": "private, max-age=604800"})
