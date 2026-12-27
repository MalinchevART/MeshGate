"""Ф6: обогатяване на нодове — профил, „по кой път го чуваме", непознати,
активни заявки (изкл. по подразбиране). Всичко е върху packet_obs / node_attr_obs."""

import json
import re

from fastapi import APIRouter, Depends, HTTPException, Request

from ..readcache import cached_read
from ..enrich.observations import STATUS_RANK, merge_current, missing_attrs
from ..enrich import mapnames as mapnames_mod
from ..names import resolve_entry
from ..security import CurrentUser, audit, require_admin, require_viewer

router = APIRouter(prefix="/v1", tags=["enrichment"])
NODE_RE = re.compile(r"^![0-9a-f]{1,8}$")
HEX = "'!' || lpad(to_hex(o.mesh_from), 8, '0')"


def _node(node_id: str) -> str:
    nid = node_id.strip().lower()
    if not NODE_RE.match(nid):
        raise HTTPException(status_code=422, detail="bad_node_id")
    return nid


def _num(nid: str) -> int:
    return int(nid[1:], 16)


def _j(v):
    return json.loads(v) if isinstance(v, str) else v


def _iso(t):
    return t.isoformat() if t else None


def _r2(v):
    return None if v is None else round(float(v), 2)


def _hops_label(h) -> str:
    return "unknown" if h is None else str(h)


async def build_paths(pool, nid: str, hours: int, names) -> dict:
    """От кои гейтове/мостове/зони чуваме възела: брой пакети и копия, хопове,
    най-добър/медианен SNR, първо/последно, дял на пакетите, чути САМО през това ухо."""
    rows = await pool.fetch(
        "WITH o AS (SELECT * FROM packet_obs WHERE mesh_from = $1"
        "  AND first_ts > now() - make_interval(hours => $2)),"
        " n AS (SELECT packet_id, count(*) AS ears FROM o GROUP BY packet_id)"
        " SELECT o.gateway_id, o.bridge_id, o.zone, count(*) AS packets, sum(o.copies) AS copies,"
        "  min(o.first_ts) AS first_ts, max(o.last_ts) AS last_ts, max(o.rx_snr) AS best_snr,"
        "  percentile_cont(0.5) WITHIN GROUP (ORDER BY o.rx_snr) AS median_snr,"
        "  count(*) FILTER (WHERE n.ears = 1) AS only_here,"
        "  (SELECT b.name FROM bridge_configs b WHERE b.id = o.bridge_id) AS bridge_name"
        " FROM o JOIN n USING (packet_id)"
        " GROUP BY o.gateway_id, o.bridge_id, o.zone ORDER BY packets DESC, o.gateway_id",
        _num(nid), hours)
    hop_rows = await pool.fetch(
        "SELECT gateway_id, bridge_id, zone, CASE WHEN hop_start > 0 AND hop_limit <= hop_start THEN hop_start - hop_limit END AS hops, count(*) AS n"
        " FROM packet_obs WHERE mesh_from = $1 AND first_ts > now() - make_interval(hours => $2)"
        " GROUP BY 1, 2, 3, 4", _num(nid), hours)
    hist: dict[tuple, dict] = {}
    for h in hop_rows:
        hist.setdefault((h["gateway_id"], h["bridge_id"], h["zone"]), {})[_hops_label(h["hops"])] = h["n"]
    total_packets = await pool.fetchval(
        "SELECT count(DISTINCT packet_id) FROM packet_obs WHERE mesh_from = $1"
        " AND first_ts > now() - make_interval(hours => $2)", _num(nid), hours)
    gw_info = await names.many([r["gateway_id"] for r in rows if r["gateway_id"].startswith("!")]) \
        if names is not None else {}
    paths = []
    for r in rows:
        gi = gw_info.get(r["gateway_id"].lower(), {})
        paths.append({
            "gateway_id": r["gateway_id"],
            "gateway_name": (gi.get("title") if gi.get("title") != r["gateway_id"] else None),
            "gateway_badge": gi.get("badge"),
            "bridge_id": str(r["bridge_id"]) if r["bridge_id"] else None,
            "bridge": r["bridge_name"] if r["bridge_id"] else "direct",
            "zone": r["zone"],
            "packets": r["packets"], "copies": int(r["copies"] or 0),
            "hops": hist.get((r["gateway_id"], r["bridge_id"], r["zone"]), {}),
            "best_snr": _r2(r["best_snr"]), "median_snr": _r2(r["median_snr"]),
            "first_ts": _iso(r["first_ts"]), "last_ts": _iso(r["last_ts"]),
            "only_here": r["only_here"],
            "only_here_share": round(r["only_here"] / total_packets, 3) if total_packets else 0.0,
        })
    return {"node": nid, "hours": hours, "packets": total_packets, "paths": paths}


@router.get("/fleet")
@cached_read("fleet", ttl=30, stale=120)
async def fleet(request: Request, days: int = 30, user: CurrentUser = Depends(require_viewer)):
    """№25: парк — разпределение по версия на фърмуера, хардуер и роля + подсказки
    („стар фърмуер“, „ROUTER в гъст район“). Нодове, чути през последните `days` дни."""
    from ..enrich import fleet as fl
    from ..names import HW_NAMES, ROLE_NAMES
    if not 1 <= days <= 365:
        raise HTTPException(status_code=422, detail="days: 1..365")
    pool = request.app.state.pool
    rows = await pool.fetch(
        "SELECT node_id, firmware, hw_model, role, last_position FROM node_registry"
        " WHERE last_heard > now() - make_interval(days => $1) AND node_id LIKE '!%' LIMIT 20000", days)
    items = []
    for r in rows:
        p = _j(r["last_position"]) or {}
        items.append({"node_id": r["node_id"], "firmware": r["firmware"], "hw_model": r["hw_model"], "role": r["role"],
                      "lat": p.get("lat") if isinstance(p, dict) else None, "lng": p.get("lng") if isinstance(p, dict) else None})
    out = fl.build(items, HW_NAMES, ROLE_NAMES)
    names = request.app.state.names
    for h in out["hints"]:
        h["names"] = {}
        for nid in h["nodes"]:
            i = await names.info(nid)
            h["names"][nid] = i.get("title") if i else nid
    out["days"] = days
    return {"data": out}


@router.get("/nodes/unknown")
@cached_read("nodes-unknown", ttl=10, stale=30)
async def unknown_nodes(request: Request, hours: int = 24, limit: int = 200,
                        user: CurrentUser = Depends(require_viewer)):
    """Възли, чути в последните `hours`, със статус unknown/partial — по брой
    пакети, със списък какво още липсва."""
    pool = request.app.state.pool
    hours, limit = min(max(hours, 1), 720), min(max(limit, 1), 1000)
    rows = await pool.fetch(
        "SELECT '!' || lpad(to_hex(o.mesh_from), 8, '0') AS node_id, count(*) AS packets,"
        "  sum(o.copies) AS copies, count(DISTINCT o.gateway_id) AS gateways,"
        "  min(o.hop_start - o.hop_limit) FILTER (WHERE o.hop_start > 0 AND o.hop_limit <= o.hop_start) AS best_hops, min(o.first_ts) AS first_ts, max(o.last_ts) AS last_ts,"
        "  r.status, r.long_name, r.short_name, r.hw_model, r.role, r.pubkey_fp, r.last_position,"
        "  r.name_quality, r.alias"
        " FROM packet_obs o LEFT JOIN node_registry r"
        "   ON r.node_id = '!' || lpad(to_hex(o.mesh_from), 8, '0')"
        " WHERE o.first_ts > now() - make_interval(hours => $1) AND coalesce(r.status, 'unknown') <> 'known'"
        " GROUP BY o.mesh_from, r.status, r.long_name, r.short_name, r.hw_model, r.role, r.pubkey_fp,"
        "  r.last_position, r.name_quality, r.alias"
        " ORDER BY packets DESC, node_id LIMIT $2", hours, limit)
    out = []
    for r in rows:
        d = dict(r)
        d["last_position"] = _j(d["last_position"])
        e = resolve_entry(r["node_id"], d)
        out.append({"node": r["node_id"], "status": r["status"] or "unknown", "title": e["title"],
                    "badge": e["badge"], "packets": r["packets"], "copies": int(r["copies"] or 0),
                    "gateways": r["gateways"], "best_hops": r["best_hops"],
                    "first_ts": _iso(r["first_ts"]), "last_ts": _iso(r["last_ts"]),
                    "missing": missing_attrs(d)})
    return {"data": {"hours": hours, "total": len(out), "nodes": out}}


@router.get("/nodes/{node_id}/paths")
async def node_paths(node_id: str, request: Request, hours: int = 24,
                     user: CurrentUser = Depends(require_viewer)):
    nid = _node(node_id)
    hours = min(max(hours, 1), 720)
    return {"data": await build_paths(request.app.state.pool, nid, hours, request.app.state.names)}


@router.get("/nodes/{node_id}/profile")
async def node_profile(node_id: str, request: Request, hours: int = 24,
                       user: CurrentUser = Depends(require_viewer)):
    """Всичко известно за възела: текущи атрибути (по доверие), всички наблюдения
    с източник/време, история на имената, текущо име (NameResolver), статус,
    pubkey (TOFU), съседи, път на чуване (обобщено)."""
    nid = _node(node_id)
    hours = min(max(hours, 1), 720)
    pool = request.app.state.pool
    names = request.app.state.names
    reg = await pool.fetchrow("SELECT * FROM node_registry WHERE node_id = $1", nid)
    obs = await pool.fetch(
        "SELECT attr, value, source, confidence, gateway_id, bridge_id, zone, seen_count, first_ts, ts"
        " FROM node_attr_obs WHERE node_id = $1 ORDER BY ts DESC LIMIT 500", nid)
    rows = [{**dict(o), "value": _j(o["value"])} for o in obs]
    cur = merge_current(rows)
    hist = await pool.fetch(
        "SELECT long_name, short_name, valid_from, valid_to, source, gateway_id, seen_count"
        " FROM node_names_history WHERE node_id = $1 ORDER BY valid_from DESC, id DESC LIMIT 50", nid)
    paths = await build_paths(pool, nid, hours, names)
    info = await names.info(nid)

    def fmt(r):
        return {"attr": r["attr"], "value": r["value"], "source": r["source"],
                "confidence": round(float(r["confidence"]), 3), "gateway_id": r["gateway_id"],
                "bridge_id": str(r["bridge_id"]) if r["bridge_id"] else None, "zone": r["zone"],
                "seen_count": r["seen_count"], "first_ts": _iso(r["first_ts"]), "ts": _iso(r["ts"])}

    nb = [fmt(r) for r in rows if r["attr"] in ("neighbors", "neighbor_of")]
    regd = dict(reg) if reg else {}
    return {"data": {
        "node": nid, "status": regd.get("status", "unknown"),
        "name": {**info, "name_source": regd.get("name_source"), "name_quality": regd.get("name_quality")},
        "missing": missing_attrs({**regd, "last_position": _j(regd.get("last_position"))}),
        "current": {a: fmt(r) for a, r in cur.items()},
        "attributes": [fmt(r) for r in rows],
        "names_history": [{"long_name": h["long_name"], "short_name": h["short_name"],
                           "valid_from": _iso(h["valid_from"]), "valid_to": _iso(h["valid_to"]),
                           "source": h["source"], "gateway_id": h["gateway_id"],
                           "seen_count": h["seen_count"]} for h in hist],
        "pubkey": {"fingerprint": regd.get("pubkey_fp"), "first_fingerprint": regd.get("first_pubkey_fp"),
                   "changed_at": _iso(regd.get("pubkey_changed_at")),
                   "changed": bool(regd.get("pubkey_changed_at"))},
        "position": _j(regd.get("last_position")),
        "firmware": regd.get("firmware"), "hw_model": regd.get("hw_model"), "role": regd.get("role"),
        "probe": {"attempts": regd.get("probe_attempts", 0), "last_probe_at": _iso(regd.get("last_probe_at"))},
        "neighbors": nb,
        "paths": {"hours": hours, "packets": paths["packets"], "ears": len(paths["paths"]),
                  "top": paths["paths"][:5]},
    }}


@router.get("/settings/map-names")
async def get_map_names(request: Request, user: CurrentUser = Depends(require_viewer)):
    svc = request.app.state.mapnames
    await svc.load()
    return {"data": {"settings": svc.public(), "state": svc.state, "last_error": svc.last_error,
                     "counters": svc.counters}}


@router.put("/settings/map-names")
async def put_map_names(body: dict, request: Request, user: CurrentUser = Depends(require_admin)):
    errs = mapnames_mod.validate(body)
    if errs:
        raise HTTPException(status_code=422, detail=errs)
    svc = request.app.state.mapnames
    s = await svc.save(body)
    await audit(request.app.state.pool, user, "map_names.settings", "settings", "map_names",
                {k: v for k, v in body.items() if k != "password"})
    return {"data": {"settings": s}}


