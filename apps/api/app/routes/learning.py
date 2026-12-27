"""Етап 7a/7b API: опознаване на нова точка (навътре) и профили навън.

GET  /v1/learning                    сроковете по ниво, списък 1 и 2, точките с фазата и профила
POST /v1/learning/levels/{level}     {h1, h2} — срокове до списък 1 / списък 2 (часове; null = само ръчно);
                                     само администратор
POST /v1/learning/channels           {channel, list: 1|2} — канал в списък 1 или 2 (добавя го като познат);
                                     нов канал и 2 → 1 — само администратор, 1 → 2 — и с zones:configure
POST /v1/learning/points/{id}        {action?: hold|release|restart|auto, profile?: common|friends|own|default,
                                      list2_block?: [канали]}
                                     разширяване (пусни веднага, профил „приятели“/„наш“) — само администратор;
                                     стесняване (задръж, започни отначало, стесни списък 2, профил „общ“) —
                                     с право zones:configure
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from ..endpoints.factory import LEVEL_NAMES, learning_points
from ..broker.accounts import resync_accounts
from ..endpoints.learning import LEARN_LEVELS, PROFILES, default_profile
from ..endpoints.sync import apply_factory, sync_if_stale
from ..security import CurrentUser, audit, may_set, require_perm

router = APIRouter(prefix="/v1/learning", tags=["learning"])

PHASE_KEY = {-1: "none", 0: "listen", 1: "list1", 2: "list2"}


def _iso(v):
    return v.isoformat() if v else None


def _is_admin(user: CurrentUser) -> bool:
    return may_set(user, "zones")


async def _apply(request: Request) -> dict:
    stats = await apply_factory(request.app.state.pool)
    pol = getattr(request.app.state, "policy", None)
    if pol is not None:
        await pol.reload()
    return stats


@router.get("")
async def overview(request: Request, all: bool = False,
                   user: CurrentUser = Depends(require_perm("zones", "view"))):
    pool = request.app.state.pool
    await sync_if_stale(pool)
    now = datetime.now(timezone.utc)
    levels = {r["level"]: r for r in await pool.fetch(
        "SELECT level, mode, enabled, learn_list1_h, learn_list2_h FROM zone_levels ORDER BY level")}
    async with pool.acquire() as conn:
        pts = await learning_points(conn, levels, now)
    chans = await pool.fetch(
        "SELECT k.channel, k.list_no, k.source,"
        "       coalesce(sum(gc.packets) FILTER (WHERE gc.last_ts > now() - interval '24 hours'), 0)::bigint AS n24"
        "  FROM known_channels k LEFT JOIN gateway_channels gc ON gc.channel = k.channel"
        " GROUP BY k.channel, k.list_no, k.source ORDER BY k.channel")
    known = {r["channel"] for r in chans}
    # непознатите канали, чути за 24 ч, по гейт (само гейтовете имат статистика по канал)
    unk: dict[str, list[dict]] = {}
    for r in await pool.fetch(
            "SELECT lower(gateway_id) AS g, channel, sum(packets)::bigint AS n FROM gateway_channels"
            " WHERE last_ts > now() - interval '24 hours' AND channel IS NOT NULL AND channel <> ''"
            " GROUP BY 1, 2"):
        if r["channel"] not in known:
            unk.setdefault(r["g"], []).append({"channel": r["channel"], "packets_24h": int(r["n"])})
    names = {r["g"]: r["n"] for r in await pool.fetch(
        "SELECT lower(node_id) AS g, coalesce(long_name, short_name) AS n FROM node_registry"
        " WHERE node_id IN (SELECT lower(ref_id) FROM endpoints WHERE kind = 'gateway')")}
    summary = {"listen": 0, "list1": 0, "list2": 0, "held": 0, "released": 0, "learning_points": 0}
    out = []
    for p in pts:
        ph = p["phase"]
        lv = int(p["trust_level"])
        if lv in LEARN_LEVELS:
            summary["learning_points"] += 1
            summary[PHASE_KEY[ph.phase]] += 1
            if ph.reason == "hold":
                summary["held"] += 1
            if ph.reason == "released":
                summary["released"] += 1
        custom = bool(p["profile_out"] or p["list2_block"] or p["learn_hold"] or p["learn_full_at"])
        if not all and lv not in LEARN_LEVELS and not custom:
            continue
        g = p["ref_id"].lower() if p["kind"] == "gateway" else None
        out.append({
            "id": p["id"], "kind": p["kind"], "ref_id": p["ref_id"],
            "name": (names.get(g) if g else None) or p["name"] or p["ref_id"],
            "level": lv, "phase": PHASE_KEY[ph.phase], "reason": ph.reason,
            "next_phase": PHASE_KEY[ph.next_phase] if ph.next_phase is not None else None,
            "next_at": _iso(ph.next_at), "since": _iso(p["learn_since"]),
            "held": bool(p["learn_hold"]), "released_at": _iso(p["learn_full_at"]), "by": p["learn_by"],
            "profile": p["profile"], "profile_set": p["profile_out"], "profile_default": default_profile(lv),
            "list2_block": list(p["list2_block"] or []), "factory_off": p["factory_off"], "air": p["air"],
            "unknown_24h": sorted(unk.get(g, []), key=lambda x: -x["packets_24h"])[:12] if g else [],
        })
    order = {"listen": 0, "list1": 1, "list2": 2, "none": 3}
    out.sort(key=lambda x: (order[x["phase"]], -x["level"], x["name"].lower()))
    return {"data": {
        "levels": [{"level": lv, "name": LEVEL_NAMES[lv], "learning": lv in LEARN_LEVELS,
                    "h1": (levels[lv]["learn_list1_h"] if lv in levels else None),
                    "h2": (levels[lv]["learn_list2_h"] if lv in levels else None),
                    "mode": levels[lv]["mode"] if lv in levels else "dry_run",
                    "enabled": levels[lv]["enabled"] if lv in levels else True,
                    "profile_default": default_profile(lv)} for lv in range(1, 8)],
        "list1": [{"channel": r["channel"], "source": r["source"], "packets_24h": int(r["n24"])}
                  for r in chans if r["list_no"] == 1],
        "list2": [{"channel": r["channel"], "source": r["source"], "packets_24h": int(r["n24"])}
                  for r in chans if r["list_no"] != 1],
        "points": out, "summary": summary, "now": _iso(now),
    }}


class HoursIn(BaseModel):
    h1: int | None = None
    h2: int | None = None


@router.post("/levels/{level}")
async def set_hours(level: int, body: HoursIn, request: Request,
                    user: CurrentUser = Depends(require_perm("zones", "configure"))):
    if level not in LEARN_LEVELS:
        raise HTTPException(422, "validation_failed: опознаването важи за нива 4, 5 и 6")
    if not _is_admin(user):
        raise HTTPException(403, "forbidden: сроковете на опознаването се сменят от администратор")
    for v in (body.h1, body.h2):
        if v is not None and not 0 <= v <= 8760:
            raise HTTPException(422, "validation_failed: срокът е от 0 до 8760 часа")
    if body.h1 is not None and body.h2 is not None and body.h2 < body.h1:
        raise HTTPException(422, "validation_failed: списък 2 не може да се пусне преди списък 1")
    pool = request.app.state.pool
    old = await pool.fetchrow("SELECT learn_list1_h, learn_list2_h FROM zone_levels WHERE level = $1", level)
    if old is None:
        raise HTTPException(404, "няма такова ниво")
    await pool.execute("UPDATE zone_levels SET learn_list1_h = $2, learn_list2_h = $3, updated_by = $4,"
                       " updated_at = now() WHERE level = $1", level, body.h1, body.h2, user.username)
    await audit(pool, user, "learning.hours", "zone_level", str(level),
                {"from": [old["learn_list1_h"], old["learn_list2_h"]], "to": [body.h1, body.h2]})
    return {"data": {"level": level, "h1": body.h1, "h2": body.h2, "sync": await _apply(request)}}


class ChannelListIn(BaseModel):
    channel: str
    list: int


@router.post("/channels")
async def set_channel_list(body: ChannelListIn, request: Request,
                           user: CurrentUser = Depends(require_perm("zones", "configure"))):
    ch = body.channel.strip()
    if not ch or len(ch) > 64:
        raise HTTPException(422, "validation_failed: името на канала е 1..64 символа")
    if body.list not in (1, 2):
        raise HTTPException(422, "validation_failed: списъкът е 1 (общи) или 2 (вторични познати)")
    pool = request.app.state.pool
    old = await pool.fetchrow("SELECT list_no FROM known_channels WHERE channel = $1", ch)
    # нов познат канал или 2 → 1 пуска повече трафик (навътре по-рано, навън към профил „общ“) — само администратор;
    # 1 → 2 стеснява — и с право zones:configure
    if (old is None or (old["list_no"] == 2 and body.list == 1)) and not _is_admin(user):
        raise HTTPException(403, "forbidden: нов познат канал и местене в списък 1 са само за администратор")
    await pool.execute(
        "INSERT INTO known_channels (channel, source, added_by, list_no) VALUES ($1, 'manual', $2, $3)"
        " ON CONFLICT (channel) DO UPDATE SET list_no = $3", ch, user.username, body.list)
    await audit(pool, user, "learning.channel", "known_channel", ch,
                {"from": old["list_no"] if old else None, "to": body.list})
    await resync_accounts(pool, request.app.state.adapter)
    return {"data": {"channel": ch, "list": body.list, "was": old["list_no"] if old else None,
                     "sync": await _apply(request)}}


class PointIn(BaseModel):
    action: str | None = None              # hold | release | restart | auto
    profile: str | None = None             # common | friends | own | default
    list2_block: list[str] | None = None


WIDEN_ACTIONS = ("release",)
WIDEN_PROFILES = ("friends", "own")


@router.post("/points/{endpoint_id}")
async def set_point(endpoint_id: str, body: PointIn, request: Request,
                    user: CurrentUser = Depends(require_perm("zones", "configure"))):
    try:
        eid = str(uuid.UUID(endpoint_id))
    except ValueError:
        raise HTTPException(404, "няма такава точка")
    if body.action not in (None, "hold", "release", "restart", "auto"):
        raise HTTPException(422, "validation_failed: действието е hold, release, restart или auto")
    if body.profile not in (None, "default", *PROFILES):
        raise HTTPException(422, "validation_failed: профилът е common, friends, own или default")
    pool = request.app.state.pool
    e = await pool.fetchrow("SELECT id, trust_level, learn_hold, learn_full_at, profile_out, list2_block"
                            "  FROM endpoints WHERE id = $1::uuid", eid)
    if e is None:
        raise HTTPException(404, "няма такава точка")
    lv = int(e["trust_level"])
    new_prof = None if body.profile == "default" else body.profile
    eff_new = new_prof or default_profile(lv)
    eff_old = e["profile_out"] or default_profile(lv)
    rank = {"common": 0, "friends": 1, "own": 2}
    # разширяване = повече трафик влиза или излиза: „Пусни веднага“; махане на „Задръж“ (по срока /
    # отначало — точката тръгва по сроковете, при срок 0 веднага); по-широк профил; махане от стеснението
    widens = bool(body.action in WIDEN_ACTIONS
                  or (body.action in ("auto", "restart") and e["learn_hold"])
                  or (body.profile is not None and rank[eff_new] > rank[eff_old])
                  or (body.list2_block is not None and set(e["list2_block"] or []) - set(body.list2_block)))
    if widens and not _is_admin(user):
        raise HTTPException(403, "forbidden: разширяването (пусни веднага, по-широк профил, махане от стеснението)"
                                 " е само за администратор")
    if body.action in ("hold", "release", "restart") and lv not in LEARN_LEVELS:
        raise HTTPException(422, "validation_failed: точката е на ниво, което не се опознава (опознават се нива 4, 5, 6)")
    sets, args = [], [eid]

    def put(col: str, val):
        args.append(val)
        sets.append(f"{col} = ${len(args)}")

    if body.action == "hold":
        put("learn_hold", True)
        put("learn_full_at", None)
    elif body.action == "release":
        put("learn_hold", False)
        put("learn_full_at", datetime.now(timezone.utc))
    elif body.action == "restart":
        put("learn_hold", False)
        put("learn_full_at", None)
        put("learn_since", datetime.now(timezone.utc))
    elif body.action == "auto":
        put("learn_hold", False)
        put("learn_full_at", None)
    if body.profile is not None:
        put("profile_out", new_prof)
    if body.list2_block is not None:
        clean = sorted({c.strip() for c in body.list2_block if c and c.strip()})
        if any(len(c) > 64 for c in clean) or len(clean) > 200:
            raise HTTPException(422, "validation_failed: до 200 канала по 64 символа")
        put("list2_block", clean)
    if not sets:
        raise HTTPException(422, "validation_failed: няма какво да се смени")
    if body.action is not None:
        put("learn_by", user.username)
    await pool.execute(f"UPDATE endpoints SET {', '.join(sets)}, updated_at = now() WHERE id = $1::uuid", *args)
    await audit(pool, user, "learning.point", "endpoint", eid,
                {"action": body.action, "profile": body.profile, "list2_block": body.list2_block,
                 "was": {"hold": e["learn_hold"], "released": e["learn_full_at"] is not None,
                         "profile": e["profile_out"], "list2_block": list(e["list2_block"] or [])}})
    return {"data": {"id": eid, "sync": await _apply(request)}}
