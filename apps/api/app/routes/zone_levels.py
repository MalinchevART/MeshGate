"""Етап 3 API: стълбата 0–7 действа — фабрични филтри по ниво (зона) и познати канали.

GET  /v1/zone-levels                 нивата: режим, точки, фабрични правила, броячи 24 ч,
                                     кога може „Спира наистина“
POST /v1/zone-levels/{level}         {mode?, enabled?} — само администратор;
                                     enforce — чак след 24 ч наблюдение
GET  /v1/known-channels              познати канали + непознати, чути за 24 ч
POST /v1/known-channels              {channel} — направи канал познат
DELETE /v1/known-channels/{channel}  махни (само ръчно добавен)
POST /v1/endpoints/{id}/factory      {off} — изключи/включи точката от фабричните правила
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from ..endpoints.factory import ADMIN_PORTS, LEVEL_NAMES, RATE_PER_MIN, TEMPLATES, WATCH_MIN_H
from ..endpoints.model import ZONE_BAND
from ..endpoints.sync import apply_factory
from ..security import CurrentUser, audit, may_set, require_perm

router = APIRouter(tags=["zone-levels"])


def _iso(v):
    return v.isoformat() if v else None


async def rule_counters(pool, rule_ids: list) -> dict[str, dict]:
    out: dict[str, dict] = {}
    if not rule_ids:
        return out
    for c in await pool.fetch(
            "SELECT rule_id::text AS rid, verdict, sum(n)::bigint AS n FROM filter_counters_1m"
            " WHERE minute > now() - interval '24 hours' AND rule_id = ANY($1::uuid[]) GROUP BY 1, 2",
            rule_ids):
        out.setdefault(c["rid"], {})[c["verdict"]] = int(c["n"])
    return out


LEARN_TPLS = ("learn0", "learn1", "l2block", "out_common", "out_friends")


def _tpl(key: str) -> str:
    """Шаблонът от ключа: L4:unknown_ch:gw → unknown_ch; L4:l2block_<id>:gw → l2block (етап 7)."""
    t = key.split(":")[1].split(".")[0]          # L4:learn0.2:gw → learn0 (втората част на дълго правило)
    return "l2block" if t.startswith("l2block_") else t


def enforce_from(watch_since: datetime) -> datetime:
    return watch_since + timedelta(hours=WATCH_MIN_H)


@router.get("/v1/zone-levels")
async def zone_levels(request: Request, user: CurrentUser = Depends(require_perm("zones", "view"))):
    pool = request.app.state.pool
    now = datetime.now(timezone.utc)
    lv = {r["level"]: r for r in await pool.fetch(
        "SELECT level, mode, enabled, watch_since, updated_by, updated_at FROM zone_levels")}
    members: dict[int, dict] = {}
    for r in await pool.fetch(
            "SELECT trust_level, kind, count(*) FILTER (WHERE NOT factory_off) AS n,"
            " count(*) FILTER (WHERE factory_off) AS off FROM endpoints GROUP BY 1, 2"):
        m = members.setdefault(r["trust_level"], {"gateway": 0, "remote_bridge": 0, "local_bridge": 0, "excluded": 0})
        m[r["kind"]] = m.get(r["kind"], 0) + int(r["n"])
        m["excluded"] += int(r["off"])
    rules = await pool.fetch(
        "SELECT id, factory_key, factory_level, name, stage, mode, enabled, action, params, last_hit_at,"
        " created_at FROM filter_rules WHERE factory_key IS NOT NULL ORDER BY factory_level, priority, factory_key")
    cnt = await rule_counters(pool, [r["id"] for r in rules])
    known = await pool.fetchval("SELECT count(*) FROM known_channels")
    out = []
    for level in range(1, 8):
        z = lv.get(level)
        ws = z["watch_since"] if z else now
        mine = [r for r in rules if r["factory_level"] == level]
        tot: dict[str, int] = {}
        learn_tot: dict[str, int] = {}
        items = []
        for r in mine:
            c = cnt.get(str(r["id"]), {})
            # етап 7: опознаването и профилите навън се броят отделно — иначе в наблюдение „само слуша“
            # поглъща попаденията на „непознат канал“ и лимита и стълбата лъже кога да се включи „Спира наистина“
            bucket = learn_tot if _tpl(r["factory_key"]) in LEARN_TPLS else tot
            for k, v in c.items():
                bucket[k] = bucket.get(k, 0) + v
            items.append({"id": str(r["id"]), "key": r["factory_key"], "tpl": _tpl(r["factory_key"]),
                          "variant": r["factory_key"].split(":")[2], "name": r["name"], "action": r["action"],
                          "mode": r["mode"], "enabled": r["enabled"], "last_24h": c,
                          "last_hit_at": _iso(r["last_hit_at"]), "created_at": _iso(r["created_at"])})
        ef = enforce_from(ws)
        out.append({
            "level": level, "band": ZONE_BAND[level], "name": LEVEL_NAMES[level],
            "mode": z["mode"] if z else "dry_run", "enabled": z["enabled"] if z else True,
            "watch_since": _iso(ws), "enforce_from": _iso(ef), "can_enforce": now >= ef,
            "updated_by": z["updated_by"] if z else None,
            "templates": [{"key": t.key, "action": t.action} for t in TEMPLATES[level]],
            "rate_per_min": RATE_PER_MIN.get(level),
            "members": members.get(level, {"gateway": 0, "remote_bridge": 0, "local_bridge": 0, "excluded": 0}),
            "rules": items, "last_24h": tot, "learn_24h": learn_tot,
        })
    return {"data": {"levels": out, "known_channels": int(known or 0), "watch_min_h": WATCH_MIN_H,
                     "admin_ports": ADMIN_PORTS}}


class LevelIn(BaseModel):
    mode: str | None = None          # dry_run | enforce
    enabled: bool | None = None


@router.post("/v1/zone-levels/{level}")
async def set_level(level: int, body: LevelIn, request: Request,
                    user: CurrentUser = Depends(require_perm("zones", "configure"))):
    if not 1 <= level <= 7:
        raise HTTPException(404, "няма такова ниво")
    if not may_set(user, "zones"):
        raise HTTPException(403, "forbidden: фабричните правила се сменят от администратор")
    pool = request.app.state.pool
    z = await pool.fetchrow("SELECT mode, enabled, watch_since FROM zone_levels WHERE level = $1", level)
    if z is None:
        raise HTTPException(404, "няма такова ниво")
    mode = body.mode if body.mode is not None else z["mode"]
    enabled = body.enabled if body.enabled is not None else z["enabled"]
    if mode not in ("dry_run", "enforce"):
        raise HTTPException(422, "validation_failed: mode е dry_run или enforce")
    now = datetime.now(timezone.utc)
    if mode == "enforce" and z["mode"] != "enforce":
        if not enabled:
            raise HTTPException(422, "validation_failed: първо включи фабричните правила на нивото")
        if now < enforce_from(z["watch_since"]):
            left = enforce_from(z["watch_since"]) - now
            h = max(1, int(left.total_seconds() // 3600) + 1)
            raise HTTPException(409, f"watch_first: нивото е в наблюдение по-малко от {WATCH_MIN_H} ч — остават ~{h} ч")
    # наблюдението започва отначало при връщане към наблюдение или при повторно включване
    restart = (mode == "dry_run" and z["mode"] == "enforce") or (enabled and not z["enabled"])
    await pool.execute(
        "UPDATE zone_levels SET mode = $2, enabled = $3, updated_by = $4, updated_at = now(),"
        " watch_since = CASE WHEN $5 THEN now() ELSE watch_since END WHERE level = $1",
        level, mode, enabled, user.username, restart)
    await audit(pool, user, "zone_level.update", "zone_level", str(level),
                {"mode_from": z["mode"], "mode_to": mode, "enabled_from": z["enabled"], "enabled_to": enabled})
    stats = await apply_factory(pool)
    await request.app.state.policy.reload()
    return {"data": {"level": level, "mode": mode, "enabled": enabled, "sync": stats}}


@router.get("/v1/known-channels")
async def known_channels(request: Request, user: CurrentUser = Depends(require_perm("zones", "view"))):
    pool = request.app.state.pool
    rows = await pool.fetch(
        "SELECT k.channel, k.source, k.added_by, k.added_at, k.list_no,"
        "       coalesce(sum(gc.packets) FILTER (WHERE gc.last_ts > now() - interval '24 hours'), 0)::bigint AS n24"
        "  FROM known_channels k LEFT JOIN gateway_channels gc ON gc.channel = k.channel"
        " GROUP BY k.channel, k.source, k.added_by, k.added_at, k.list_no ORDER BY k.channel")
    unknown = await pool.fetch(
        "SELECT gc.channel, sum(gc.packets)::bigint AS n, count(DISTINCT gc.gateway_id)::int AS gws,"
        "       max(gc.last_ts) AS last"
        "  FROM gateway_channels gc"
        " WHERE gc.last_ts > now() - interval '24 hours' AND gc.channel IS NOT NULL AND gc.channel <> ''"
        "   AND NOT EXISTS (SELECT 1 FROM known_channels k WHERE k.channel = gc.channel)"
        " GROUP BY gc.channel ORDER BY n DESC LIMIT 200")
    return {"data": {
        "known": [{"channel": r["channel"], "source": r["source"], "added_by": r["added_by"], "list": r["list_no"],
                   "added_at": _iso(r["added_at"]), "packets_24h": int(r["n24"])} for r in rows],
        "unknown_24h": [{"channel": r["channel"], "packets_24h": int(r["n"]), "gateways": r["gws"],
                         "last": _iso(r["last"])} for r in unknown],
    }}


class ChannelIn(BaseModel):
    channel: str


@router.post("/v1/known-channels", status_code=201)
async def add_known(body: ChannelIn, request: Request,
                    user: CurrentUser = Depends(require_perm("zones", "configure"))):
    ch = body.channel.strip()
    if not ch or len(ch) > 64:
        raise HTTPException(422, "validation_failed: името на канала е 1..64 символа")
    if not may_set(user, "zones"):
        # етап 7: нов познат канал влиза от всички точки след втория срок — разширяване, само администратор
        raise HTTPException(403, "forbidden: нов познат канал се добавя само от администратор")
    pool = request.app.state.pool
    await pool.execute(
        "INSERT INTO known_channels (channel, source, added_by) VALUES ($1, 'manual', $2)"
        " ON CONFLICT (channel) DO NOTHING", ch, user.username)
    await audit(pool, user, "known_channel.add", "known_channel", ch, {})
    stats = await apply_factory(pool)
    await request.app.state.policy.reload()
    return {"data": {"channel": ch, "sync": stats}}


@router.delete("/v1/known-channels/{channel}")
async def del_known(channel: str, request: Request,
                    user: CurrentUser = Depends(require_perm("zones", "configure"))):
    pool = request.app.state.pool
    r = await pool.fetchrow("SELECT source FROM known_channels WHERE channel = $1", channel)
    if r is None:
        raise HTTPException(404, "няма такъв познат канал")
    await pool.execute("DELETE FROM known_channels WHERE channel = $1", channel)
    await audit(pool, user, "known_channel.remove", "known_channel", channel, {"source": r["source"]})
    stats = await apply_factory(pool)
    await request.app.state.policy.reload()
    # автоматичен канал от вътрешна точка ще се върне при следващата синхронизация — казано в отговора
    return {"data": {"channel": channel, "returns": r["source"] == "auto", "sync": stats}}


class FactoryOffIn(BaseModel):
    off: bool


@router.post("/v1/endpoints/{endpoint_id}/factory")
async def point_factory(endpoint_id: str, body: FactoryOffIn, request: Request,
                        user: CurrentUser = Depends(require_perm("zones", "configure"))):
    try:
        eid = str(uuid.UUID(endpoint_id))
    except ValueError:
        raise HTTPException(404, "няма такава точка")
    if body.off and not may_set(user, "zones"):
        raise HTTPException(403, "forbidden: изключване от фабричните правила иска администратор")
    pool = request.app.state.pool
    r = await pool.fetchrow("UPDATE endpoints SET factory_off = $2, updated_at = now() WHERE id = $1::uuid"
                            " RETURNING id", eid, body.off)
    if r is None:
        raise HTTPException(404, "няма такава точка")
    await audit(pool, user, "endpoint.factory", "endpoint", eid, {"off": body.off})
    stats = await apply_factory(pool)
    await request.app.state.policy.reload()
    return {"data": {"off": body.off, "sync": stats}}
