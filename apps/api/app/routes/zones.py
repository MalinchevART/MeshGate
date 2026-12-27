"""ФZ/5: API на зоните — преглед с живи броячи, потоци (матрица src→dst),
политика (GET/PUT, админ, горещо презареждане + одит), членове на зона."""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel

from ..automation.cron import parse_window
from ..config import settings
from ..security import CurrentUser, audit, require_admin, require_viewer
from ..zones.classify import ZONES, valid_zone
from ..zones.matrix import ACTIONS, DEFAULTS, validate_cell

router = APIRouter(prefix="/v1/zones", tags=["zones"])

LABELS = {
    "internal": "Вътрешна (протокол на комплекта)", "own": "Собствени гейтове",
    "external": "Външни гейтове", "quarantine": "Карантина (нови гейтове)", "iot": "IoT", "ha": "Home Assistant", "air": "Радио ефир (изход)",
}


def _jsonb(v):
    if isinstance(v, dict) or v is None:
        return v or {}
    try:
        out = json.loads(v)
        return out if isinstance(out, dict) else {}
    except (json.JSONDecodeError, TypeError):
        return {}


def _tally(counts: dict, side: int) -> dict:
    """counts {(src,dst,verdict): n} → {zone: {allow,deny,monitor}} по src (0) или dst (1)."""
    out: dict[str, dict] = {}
    for (s, d, v), n in counts.items():
        z = (s, d)[side]
        e = out.setdefault(z, {"allow": 0, "deny": 0, "monitor": 0})
        e[v] += n
    return out


async def _zone_list(pool) -> list[dict]:
    rows = await pool.fetch("SELECT id::text AS id, name, direction, enabled FROM bridge_configs ORDER BY name")
    zs = [{"zone": z, "label": LABELS[z], "kind": z} for z in ZONES]
    zs += [{"zone": f"bridge:{r['id']}", "label": f"Мост {r['name']}", "kind": "bridge",
            "bridge_id": r["id"], "direction": r["direction"], "enabled": r["enabled"]} for r in rows]
    return zs


@router.get("")
async def zones(request: Request, user: CurrentUser = Depends(require_viewer)):
    pool = request.app.state.pool
    zr = request.app.state.zones
    zs = await _zone_list(pool)
    c1, c15, c24 = await zr.counts(1), await zr.counts(15), await zr.counts(1440)
    wins = {"m1": c1, "m15": c15, "h24": c24}
    out_t = {k: _tally(v, 0) for k, v in wins.items()}
    in_t = {k: _tally(v, 1) for k, v in wins.items()}
    members = await _member_counts(pool)
    empty = {"allow": 0, "deny": 0, "monitor": 0}
    for z in zs:
        z["out"] = {k: out_t[k].get(z["zone"], dict(empty)) for k in wins}   # като източник
        z["in"] = {k: in_t[k].get(z["zone"], dict(empty)) for k in wins}     # като дестинация
        z["members"] = members.get(z["zone"], 0)
    return {"data": {"zones": zs, "identity": {
        "mode": settings().zones_identity,
        "stamp_active": zr.stamp_active, "stamp_mode": getattr(zr, "stamp_mode", None), "trusting_user_property": zr.trust_user_property}}}


async def _member_counts(pool) -> dict[str, int]:
    m: dict[str, int] = {}
    m["own"] = await pool.fetchval("SELECT count(*) FROM gateways WHERE trust = 'trusted'") or 0
    m["external"] = await pool.fetchval(
        "SELECT count(*) FROM gateways WHERE kind = 'mqtt' AND trust <> 'trusted'"
        " AND quarantine_state <> 'active'") or 0
    m["quarantine"] = await pool.fetchval(
        "SELECT count(*) FROM gateways WHERE quarantine_state = 'active'") or 0
    kinds = {r["kind"]: r["n"] for r in await pool.fetch(
        "SELECT kind, count(*)::int AS n FROM mqtt_credentials GROUP BY kind")}
    m["internal"] = kinds.get("suite", 0)
    m["ha"] = kinds.get("ha", 0)
    m["iot"] = kinds.get("iot", 0)
    for r in await pool.fetch("SELECT id::text AS id FROM bridge_configs"):
        m[f"bridge:{r['id']}"] = 1
    return m


@router.get("/flows")
async def flows(request: Request, hours: int = Query(24, ge=1, le=720),
                user: CurrentUser = Depends(require_viewer)):
    pool = request.app.state.pool
    zr = request.app.state.zones
    counts = await zr.counts(hours * 60)
    pol = {(c["src_zone"], c["dst_zone"]): c for c in zr.cells}
    cell: dict[tuple, dict] = {}
    for (s, d, v), n in counts.items():
        e = cell.setdefault((s, d), {"src": s, "dst": d, "allow": 0, "deny": 0, "monitor": 0})
        e[v] += n
    names = {r["id"]: r["name"] for r in await pool.fetch(
        "SELECT id::text AS id, name FROM bridge_configs")}

    def label(z: str) -> str:
        return f"мост {names.get(z[7:], z[7:15])}" if z.startswith("bridge:") else LABELS.get(z, z)

    rows = []
    for (s, d), e in sorted(cell.items(), key=lambda kv: -(kv[1]["allow"] + kv[1]["deny"] + kv[1]["monitor"])):
        applies = _policy_for(pol, s, d)
        rows.append({**e, "src_label": label(s), "dst_label": label(d),
                     "total": e["allow"] + e["deny"] + e["monitor"],
                     "policy": applies["action"] if applies else None,
                     "policy_cell": f"{applies['src_zone']}>{applies['dst_zone']}" if applies else None})
    return {"data": {"hours": hours, "flows": rows}}


def _policy_for(pol: dict, s: str, d: str):
    """Най-специфичната клетка за (s,d): точна, после с wildcard bridge:*/*."""
    ss = [s] + (["bridge:*"] if s.startswith("bridge:") else []) + ["*"]
    ds = [d] + (["bridge:*"] if d.startswith("bridge:") else []) + ["*"]
    for a in ss:
        for b in ds:
            if (a, b) in pol:
                return pol[(a, b)]
    return None


@router.get("/policy")
async def get_policy(request: Request, user: CurrentUser = Depends(require_viewer)):
    rows = await request.app.state.pool.fetch(
        "SELECT src_zone, dst_zone, action, params, note, updated_by, updated_at, active FROM zone_policy"
        " ORDER BY src_zone, dst_zone")
    defaults = {(s, d): (a, p) for s, d, a, p, _ in DEFAULTS}
    return {"data": {"actions": list(ACTIONS), "defaults": [{"src_zone": s, "dst_zone": d, "action": a} for s, d, a, _, _ in DEFAULTS], "zones": list(ZONES) + ["bridge:*"], "cells": [
        {"src_zone": r["src_zone"], "dst_zone": r["dst_zone"], "action": r["action"],
         "params": _jsonb(r["params"]), "active": r["active"], "note": r["note"], "updated_by": r["updated_by"],
         "updated_at": r["updated_at"].isoformat(),
         "is_default": (r["src_zone"], r["dst_zone"]) in defaults
                       and defaults[(r["src_zone"], r["dst_zone"])][0] == r["action"]}
        for r in rows]}}


class CellIn(BaseModel):
    src_zone: str
    dst_zone: str
    action: str | None = None          # null/"default" + delete → изтрива клетката
    params: dict | None = None
    note: str | None = None
    active: str | None = None          # №19: cron прозорец; "" = винаги; липсва = не се пипа
    delete: bool = False


class PolicyIn(BaseModel):
    cells: list[CellIn]


@router.put("/policy")
async def put_policy(body: PolicyIn, request: Request, user: CurrentUser = Depends(require_admin)):
    if not body.cells or len(body.cells) > 200:
        raise HTTPException(422, "cells: 1..200 клетки")
    pool = request.app.state.pool
    prepared = []
    for c in body.cells:
        try:
            if c.delete:
                if not (valid_zone(c.src_zone) and valid_zone(c.dst_zone)):
                    raise ValueError("непозната зона")
                prepared.append((c, None))
            else:
                prepared.append((c, validate_cell(c.src_zone, c.dst_zone, c.action or "", c.params)))
                if c.active is not None and c.active.strip():
                    parse_window(c.active.strip())
        except ValueError as exc:
            raise HTTPException(422, f"{c.src_zone}>{c.dst_zone}: {exc}")
    async with pool.acquire() as conn:
        async with conn.transaction():
            for c, params in prepared:
                fab = next((d for d in DEFAULTS if d[:2] == (c.src_zone, c.dst_zone)), None) if c.delete else None
                if fab:      # „по подразбиране“ = фабричното правило, не „няма правило“ (иначе bridge → ефир става отворен)
                    await conn.execute(
                        "INSERT INTO zone_policy (src_zone, dst_zone, action, params, note, updated_by) VALUES ($1,$2,$3,$4::jsonb,$5,$6)"
                        " ON CONFLICT (src_zone, dst_zone) DO UPDATE SET action=$3, params=$4::jsonb, note=$5, updated_by=$6, updated_at=now(), active=NULL",
                        fab[0], fab[1], fab[2], json.dumps(fab[3]), fab[4], user.username)
                elif c.delete:
                    await conn.execute("DELETE FROM zone_policy WHERE src_zone=$1 AND dst_zone=$2",
                                       c.src_zone, c.dst_zone)
                else:
                    await conn.execute(
                        "INSERT INTO zone_policy (src_zone, dst_zone, action, params, note, updated_by, active)"
                        " VALUES ($1,$2,$3,$4::jsonb,$5,$6,$7)"
                        " ON CONFLICT (src_zone, dst_zone) DO UPDATE SET action=$3,"
                        " params=CASE WHEN $9 THEN $4::jsonb ELSE zone_policy.params END,"     # липсва = разрешените канали остават
                        " note=coalesce($5, zone_policy.note), updated_by=$6, updated_at=now(),"
                        " active=CASE WHEN $8 THEN $7 ELSE zone_policy.active END",
                        c.src_zone, c.dst_zone, c.action, json.dumps(params), c.note, user.username,
                        (c.active or "").strip() or None, c.active is not None, c.params is not None)
    await request.app.state.zones.reload()    # горещо, без рестарт
    await audit(pool, user, "zone.policy", "zone_policy", None,
                {"cells": [{"src": c.src_zone, "dst": c.dst_zone, "action": None if c.delete else c.action,
                            "params": p} for c, p in prepared]})
    return await get_policy(request, user)


@router.get("/samples")
async def samples(request: Request, src: str, dst: str, limit: int = Query(50, ge=1, le=200),
                  user: CurrentUser = Depends(require_viewer)):
    """Последните отказани/monitor съобщения на клетка (пръстен 200, в паметта)."""
    return {"data": {"src": src, "dst": dst,
                     "samples": request.app.state.zones.samples(src, dst, limit)}}


@router.get("/{zone:path}/members")
async def members(zone: str, request: Request, user: CurrentUser = Depends(require_viewer)):
    if not valid_zone(zone) or zone in ("*", "bridge:*"):
        raise HTTPException(404, "непозната зона")
    pool = request.app.state.pool
    out = {"zone": zone, "label": LABELS.get(zone, zone), "gateways": [], "bridges": [],
           "credentials": [], "topics": []}
    names = request.app.state.names

    async def gws(rows):
        ids = [r["gateway_id"] for r in rows]
        nm = await names.many(ids) if ids else {}
        return [{"gateway_id": r["gateway_id"], "name": (nm.get(r["gateway_id"]) or {}).get("title") or r["gateway_id"],
                 "trust": r.get("trust"), "credential": r.get("username"),
                 "last_heard": r["last_heard"].isoformat() if r.get("last_heard") else None} for r in rows]

    if zone == "own":
        rows = await pool.fetch(
            "SELECT g.gateway_id, g.trust, g.last_heard, c.username FROM gateways g"
            " LEFT JOIN mqtt_credentials c ON c.id = g.credential_id WHERE g.trust='trusted'"
            " ORDER BY g.last_heard DESC LIMIT 200")
        out["gateways"] = await gws([dict(r) for r in rows])
    elif zone == "external":
        rows = await pool.fetch(
            "SELECT g.gateway_id, g.trust, g.last_heard, NULL::text AS username FROM gateways g"
            " WHERE g.kind='mqtt' AND g.trust <> 'trusted' AND g.quarantine_state <> 'active'"
            " ORDER BY g.last_heard DESC LIMIT 200")
        out["gateways"] = await gws([dict(r) for r in rows])
    elif zone == "quarantine":
        rows = await pool.fetch(
            "SELECT g.gateway_id, g.trust, g.last_heard, NULL::text AS username FROM gateways g"
            " WHERE g.quarantine_state = 'active' ORDER BY g.last_heard DESC LIMIT 200")
        out["gateways"] = await gws([dict(r) for r in rows])
    elif zone.startswith("bridge:"):
        b = await pool.fetchrow(
            "SELECT id::text AS id, name, direction, enabled, health FROM bridge_configs WHERE id::text=$1", zone[7:])
        if b is None:
            raise HTTPException(404, "непознат мост")
        out["bridges"] = [dict(b)]
        rows = await pool.fetch(
            "SELECT gateway_id, max(last_ts) AS last_heard FROM packet_obs WHERE bridge_id::text=$1"
            " AND first_ts > now() - interval '24 hours' GROUP BY 1 ORDER BY 2 DESC LIMIT 200", zone[7:])
        out["gateways"] = await gws([dict(r, trust=None) for r in rows])
    kind = {"internal": "suite", "ha": "ha", "iot": "iot"}.get(zone)
    if kind:
        out["credentials"] = [dict(id=r["id"], username=r["username"], product=r["product"])
                              for r in await pool.fetch(
                                  "SELECT id::text AS id, username, product FROM mqtt_credentials WHERE kind=$1", kind)]
    if zone == "external":
        out["credentials"] = [dict(id=r["id"], username=r["username"], product=None)
                              for r in await pool.fetch(
                                  "SELECT id::text AS id, username FROM mqtt_credentials WHERE kind='client'")]
    if zone in ("own",):
        out["credentials"] = [dict(id=r["id"], username=r["username"], product=None)
                              for r in await pool.fetch(
                                  "SELECT id::text AS id, username FROM mqtt_credentials WHERE kind='gateway'")]
    if zone in ("internal", "ha", "iot"):
        out["topics"] = [dict(topic=r["t"], n=r["n"]) for r in await pool.fetch(
            "SELECT split_part(topic, '/', 1) || '/' || split_part(topic, '/', 2) AS t, count(*)::int AS n"
            " FROM packets WHERE zone = $1 AND ts > now() - interval '24 hours' GROUP BY 1 ORDER BY 2 DESC LIMIT 20",
            zone)]
    if zone == "air":
        out["topics"] = [dict(topic=f"egress allow: {r['name']}", n=0) for r in await pool.fetch(
            "SELECT name FROM filter_rules WHERE stage='egress' AND enabled")]
    return {"data": out}
