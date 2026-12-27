"""Етап 5 API: филтър в ядрото — „спри канал X от гейт/възел Y, в посока“.

GET  /v1/core-filters?gateway=&node=   списък (броячи 24 ч, „Хваща ли?“, имена)
GET  /v1/core-filters/targets          къде може да се насочи: всички + външните мостове + ефира през гейт (етап 6)
POST /v1/core-filters/preview          какво щеше да спре за 24 ч и какво от източника продължава
POST /v1/core-filters                  „Спри“ — по подразбиране в наблюдение; наистина — само админ
POST /v1/core-filters/{id}/mode        {mode} наблюдение ↔ спира (админ за enforce)
POST /v1/core-filters/{id}/off         изключи
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from ..endpoints.core_filters import core_name, translate_core
from ..policy.match import parse_match
from ..policy.preview import compute_preview
from ..routes.filters import COLS as F_COLS, _check, _out as _f_out, _snapshot, _version
from ..security import CurrentUser, audit, may_set, require_perm
from .endpoints import match_verdict
from .zone_levels import rule_counters

router = APIRouter(prefix="/v1/core-filters", tags=["core-filters"])


class CoreIn(BaseModel):
    src_kind: str                       # gateway | node
    src: str
    channels: list[str] = Field(default_factory=list)
    to: str = "all"                     # all | bridge:<uuid>
    mode: str = "dry_run"


def _422(e: ValueError):
    msg = str(e)
    raise HTTPException(422, msg if msg.startswith("not_yet") else f"validation_failed: {msg}")


async def _to_label(pool, to: str) -> str | None:
    if to == "all":
        return None
    if to.startswith("air:"):     # етап 6: само към ефира през гейт Z (пренасочването)
        gz = to[4:].lower()
        r = await pool.fetchrow("SELECT nr.long_name FROM outbound_targets t LEFT JOIN node_registry nr"
                                " ON nr.node_id = lower(t.gateway_id) WHERE lower(t.gateway_id) = $1 LIMIT 1", gz)
        if r is None:
            raise HTTPException(422, "validation_failed: към този гейт няма цел на изхода към ефира")
        nm = (r["long_name"] or "").strip()
        return f"ефира през {nm if nm and not nm.lower().startswith('meshtastic ') else gz}"
    bid = to.split(":", 1)[1]
    try:
        uuid.UUID(bid)
    except ValueError:
        raise HTTPException(422, "validation_failed: непознат мост")
    r = await pool.fetchrow("SELECT name, direction FROM bridge_configs WHERE id = $1::uuid", bid)
    if r is None:
        raise HTTPException(422, "validation_failed: няма такъв външен мост")
    if r["direction"] == "inbound":
        raise HTTPException(422, "validation_failed: мостът е само входящ — към него нищо не се изпраща")
    return r["name"]


def _translate(body: CoreIn):
    try:
        return translate_core(body.src_kind, body.src, body.channels, body.to)
    except ValueError as e:
        _422(e)


async def _names(pool, rows) -> dict[str, str]:
    """Истинските имена: гейт → име на възела му; възел → дълго име. Безименен → само ID."""
    ids = set()
    for r in rows:
        oc = r["origin_context"] if isinstance(r["origin_context"], dict) else json.loads(r["origin_context"] or "{}")
        s = (oc.get("core") or {}).get("source") or {}
        if s.get("id"):
            ids.add(s["id"])
    if not ids:
        return {}
    out = {}
    for n in await pool.fetch("SELECT node_id, long_name, short_name FROM node_registry WHERE node_id = ANY($1::text[])", list(ids)):
        nm = (n["long_name"] or "").strip()
        if nm and not nm.lower().startswith("meshtastic "):
            out[n["node_id"]] = nm
    return out


@router.get("/targets")
async def targets(request: Request, user: CurrentUser = Depends(require_perm("filters", "view"))):
    pool = request.app.state.pool
    rows = await pool.fetch(
        "SELECT id::text AS id, name, enabled FROM bridge_configs WHERE direction <> 'inbound' ORDER BY name")
    # етап 6: гейтовете с цел на изхода към ефира (там пренасочването изпраща)
    air = await pool.fetch(
        "SELECT DISTINCT lower(t.gateway_id) AS id, nr.long_name AS name FROM outbound_targets t"
        " LEFT JOIN node_registry nr ON nr.node_id = lower(t.gateway_id) ORDER BY 1")
    return {"data": {"bridges": [dict(r) for r in rows],
                     "air": [{"id": r["id"], "name": r["name"] if r["name"] and not r["name"].lower().startswith("meshtastic ") else None}
                             for r in air]}}


@router.get("")
async def list_core(request: Request, gateway: str | None = None, node: str | None = None,
                    user: CurrentUser = Depends(require_perm("filters", "view"))):
    pool = request.app.state.pool
    rows = await pool.fetch(
        f"SELECT {F_COLS} FROM filter_rules WHERE origin_context ? 'core' ORDER BY created_at DESC")
    if gateway:
        g = gateway.lower()
        rows = [r for r in rows if _src(r).get("id") == g]
    if node:
        n = node.lower()
        rows = [r for r in rows if _src(r).get("id") == n]
    cnt = await rule_counters(pool, [r["id"] for r in rows])
    names = await _names(pool, rows)
    now = datetime.now(timezone.utc)
    out = []
    for r in rows:
        oc = _oc(r)["core"]
        c = cnt.get(str(r["id"]), {})
        st = "off" if not r["enabled"] else r["mode"]
        out.append({**_f_out(r), "status": st, "source": {**oc["source"], "name": names.get(oc["source"]["id"])},
                    "channels": oc["channels"], "to": oc["to"], "to_label": oc.get("to_label"), "last_24h": c,
                    **match_verdict(r["created_at"], r["last_hit_at"], c, now)})
    on = [x for x in out if x["status"] != "off"]
    return {"data": {"rules": out, "bar": {"on": len(on), "watch": sum(1 for x in on if x["status"] == "dry_run"),
                                          "enforce": sum(1 for x in on if x["status"] == "enforce"),
                                          "off": len(out) - len(on)}}}


def _oc(r) -> dict:
    v = r["origin_context"]
    return v if isinstance(v, dict) else json.loads(v or "{}")


def _src(r) -> dict:
    return (_oc(r).get("core") or {}).get("source") or {}


@router.post("/preview")
async def preview(body: CoreIn, request: Request, user: CurrentUser = Depends(require_perm("filters", "view"))):
    """24 ч от packet_obs: колко щеше да спре и колко от същия източник продължава."""
    pool = request.app.state.pool
    stage, match, source = _translate(body)
    await _to_label(pool, body.to)
    _check(stage, "deny", "dry_run", {}, match)
    hit = {k: v for k, v in match.items() if k != "dst_zones"}
    p = await compute_preview(pool, parse_match(hit))
    rest_m = {k: v for k, v in hit.items() if k != "channels"}
    rest = await compute_preview(pool, parse_match(rest_m))
    keep = max(0, int(rest.get("packets_24h", 0) or 0) - int(p.get("would_stop_24h", 0) or 0))
    return {"data": {**p, "source": source, "source_total_24h": rest.get("packets_24h", 0), "keeps_24h": keep,
                     "note": ("air_estimate" if body.to.startswith("air:") else "bridge_estimate") if body.to != "all" else None}}


@router.post("", status_code=201)
async def create(body: CoreIn, request: Request, user: CurrentUser = Depends(require_perm("filters", "operate"))):
    pool = request.app.state.pool
    if body.mode not in ("dry_run", "enforce"):
        raise HTTPException(422, "validation_failed: mode е dry_run или enforce")
    if body.mode == "enforce" and not may_set(user, "filters"):
        raise HTTPException(403, "forbidden: спирането наистина (enforce) иска администратор")
    stage, match, source = _translate(body)
    label = await _to_label(pool, body.to)
    m, params = _check(stage, "deny", body.mode, {}, match)
    chans = match["channels"]
    # същият източник + същите канали + същата посока, още включено → не дублираме
    for r in await pool.fetch(f"SELECT {F_COLS} FROM filter_rules WHERE enabled AND origin_context ? 'core'"):
        oc = _oc(r)["core"]
        if oc["source"]["id"] == source["id"] and oc["to"] == body.to and sorted(oc["channels"]) == sorted(chans):
            raise HTTPException(409, f"exists: вече има такъв филтър в ядрото — „{r['name']}“")
    name = core_name(source, chans, label)
    oc = {"core": {"source": source, "channels": chans, "to": body.to, "to_label": label}}
    async with pool.acquire() as conn:
        async with conn.transaction():
            r = await conn.fetchrow(
                "INSERT INTO filter_rules (name, enabled, mode, stage, priority, match, action, params,"
                " origin_context, created_by)"
                " VALUES ($1, true, $2, $3, 100, $4::jsonb, 'deny', $5::jsonb, $6::jsonb, $7)"
                f" RETURNING {F_COLS}",
                name, body.mode, stage, m.model_dump_json(exclude_defaults=True), json.dumps(params),
                json.dumps(oc, ensure_ascii=False), user.username)
            await _version(conn, r["id"], _snapshot(r), user, "филтър в ядрото")
    await audit(pool, user, "filter.core_create", "filter_rule", str(r["id"]),
                {"source": source, "channels": chans, "to": body.to, "mode": body.mode})
    await request.app.state.policy.reload()
    return {"data": {"id": str(r["id"]), "name": name, "mode": body.mode, "stage": stage}}


async def _core_row(pool, rid: str):
    try:
        uuid.UUID(rid)
    except ValueError:
        raise HTTPException(404, "няма такъв филтър")
    r = await pool.fetchrow(f"SELECT {F_COLS} FROM filter_rules WHERE id = $1::uuid AND origin_context ? 'core'", rid)
    if r is None:
        raise HTTPException(404, "няма такъв филтър в ядрото")
    return r


class ModeIn(BaseModel):
    mode: str


@router.post("/{rid}/mode")
async def set_mode(rid: str, body: ModeIn, request: Request, user: CurrentUser = Depends(require_perm("filters", "operate"))):
    pool = request.app.state.pool
    r = await _core_row(pool, rid)
    if body.mode not in ("dry_run", "enforce"):
        raise HTTPException(422, "validation_failed: mode е dry_run или enforce")
    if body.mode == "enforce" and not may_set(user, "filters"):
        raise HTTPException(403, "forbidden: спирането наистина (enforce) иска администратор")
    async with pool.acquire() as conn:
        async with conn.transaction():
            n = await conn.fetchrow(f"UPDATE filter_rules SET mode = $2, enabled = true, updated_at = now() WHERE id = $1"
                                    f" RETURNING {F_COLS}", r["id"], body.mode)
            await _version(conn, n["id"], _snapshot(n), user, f"филтър в ядрото → {body.mode}")
    await audit(pool, user, "filter.core_mode", "filter_rule", rid, {"from": r["mode"], "to": body.mode})
    await request.app.state.policy.reload()
    return {"data": {"id": rid, "mode": body.mode}}


@router.post("/{rid}/off")
async def turn_off(rid: str, request: Request, user: CurrentUser = Depends(require_perm("filters", "operate"))):
    pool = request.app.state.pool
    r = await _core_row(pool, rid)
    async with pool.acquire() as conn:
        async with conn.transaction():
            n = await conn.fetchrow(f"UPDATE filter_rules SET enabled = false, updated_at = now() WHERE id = $1"
                                    f" RETURNING {F_COLS}", r["id"])
            await _version(conn, n["id"], _snapshot(n), user, "филтър в ядрото изключен")
    await audit(pool, user, "filter.core_off", "filter_rule", rid, {})
    await request.app.state.policy.reload()
    return {"data": {"id": rid, "enabled": False}}
