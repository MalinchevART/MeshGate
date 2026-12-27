"""Ф4 API: филтри (firewall) с 2 клика.

Ред на маршрутите: литералните (`/from-context`, `/preview`) преди `/{id}`.
Права: viewer чете; operator създава/dry-run; admin пуска enforce, редактира/
изтрива/отменя правило, което е в enforce. Всичко отива в audit_log."""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from ..automation.cron import CronError, parse_window
from ..policy.engine import ACTIONS, MODES, STAGES, validate_rule
from ..policy.match import parse_match
from ..policy.preview import compute_preview
from ..security import CurrentUser, audit, may_set, require_operator, require_viewer, require_perm

router = APIRouter(prefix="/v1/filters", tags=["filters"])

COLS = ("id, name, enabled, mode, stage, priority, match, action, params, origin_context,"
        " expires_at, hits, last_hit_at, created_by, created_at, updated_at, active")
SNAP_KEYS = ("name", "enabled", "mode", "stage", "priority", "match", "action", "params", "expires_at", "active")


def _j(v):
    if isinstance(v, str):
        try:
            return json.loads(v)
        except ValueError:
            return {}
    return v if v is not None else {}


def _window(v: str | None) -> str | None:
    """№19: валидира cron прозорец (5 полета, няколко с „;“) → нормализиран текст | None."""
    v = (v or "").strip()
    if not v:
        return None
    try:
        return parse_window(v).expr
    except CronError as exc:
        raise HTTPException(422, f"validation_failed: active (cron): {exc}")


def _iso(v):
    return v.isoformat() if v is not None else None


def _status(r) -> str:
    oc = _j(r["origin_context"])
    if not r["enabled"]:
        return "draft" if oc.get("draft") else "off"
    if r["expires_at"] is not None and r["expires_at"] <= datetime.now(timezone.utc):
        return "expired"
    return r["mode"]


def _out(r, extra: dict | None = None) -> dict:
    d = {
        "id": str(r["id"]), "name": r["name"], "enabled": r["enabled"], "mode": r["mode"],
        "stage": r["stage"], "priority": r["priority"], "match": _j(r["match"]),
        "action": r["action"], "params": _j(r["params"]), "origin_context": _j(r["origin_context"]),
        "expires_at": _iso(r["expires_at"]), "hits": int(r["hits"]), "last_hit_at": _iso(r["last_hit_at"]),
        "created_by": r["created_by"], "created_at": _iso(r["created_at"]),
        "updated_at": _iso(r["updated_at"]), "status": _status(r), "active": r["active"],
    }
    if extra:
        d.update(extra)
    return d


def _snapshot(r) -> dict:
    return {
        "name": r["name"], "enabled": r["enabled"], "mode": r["mode"], "stage": r["stage"],
        "priority": r["priority"], "match": _j(r["match"]), "action": r["action"],
        "params": _j(r["params"]), "expires_at": _iso(r["expires_at"]), "active": r["active"],
    }


async def _version(conn, rule_id, snap: dict, user: CurrentUser, note: str) -> int:
    v = await conn.fetchval(
        "SELECT coalesce(max(version), 0) + 1 FROM filter_rule_versions WHERE rule_id=$1", rule_id)
    await conn.execute(
        "INSERT INTO filter_rule_versions (rule_id, version, snapshot, username, note)"
        " VALUES ($1,$2,$3::jsonb,$4,$5)", rule_id, v, json.dumps(snap), user.username, note)
    return v


def _need(user: CurrentUser) -> None:
    """Спирането наистина иска право да настройва филтрите (екран „Роли и права“)."""
    if not may_set(user, "filters"):
        raise HTTPException(403, "forbidden")


def _is_enforcing(r) -> bool:
    return bool(r["enabled"]) and r["mode"] == "enforce"


def _no_factory(r) -> None:
    """Етап 3: фабричните правила се управляват от стълбата (Точки), не оттук —
    иначе синхронизацията би върнала ръчната промяна след минута."""
    if _j(r["origin_context"]).get("factory"):
        raise HTTPException(409, "factory_rule: фабрично правило — режимът му се сменя от Мрежа → Точки → стълбата")


async def _get(pool, rule_id: str):
    try:
        uuid.UUID(rule_id)
    except ValueError:
        raise HTTPException(404, "not_found")
    r = await pool.fetchrow(f"SELECT {COLS} FROM filter_rules WHERE id=$1", rule_id)
    if r is None:
        raise HTTPException(404, "not_found")
    return r


def _check(stage, action, mode, params, match):
    try:
        return validate_rule(stage, action, mode, params, match)
    except ValueError as exc:
        raise HTTPException(422, f"validation_failed: {exc}")


class RuleIn(BaseModel):
    name: str = Field(min_length=2, max_length=96)
    stage: str = "edge"
    action: str = "deny"
    priority: int = Field(default=100, ge=1, le=10000)
    match: dict = Field(default_factory=dict)
    params: dict = Field(default_factory=dict)
    origin_context: dict = Field(default_factory=dict)
    active: str | None = Field(default=None, max_length=64)   # №19: cron прозорец


class PatchIn(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=96)
    priority: int | None = Field(default=None, ge=1, le=10000)
    match: dict | None = None
    params: dict | None = None
    action: str | None = None
    stage: str | None = None
    active: str | None = Field(default=None, max_length=64)   # "" = винаги (изчиства)


class ContextIn(BaseModel):
    bridge_id: str | None = None
    gateway_id: str | None = None
    channel: str | None = None
    portnum: int | str | None = None
    # "from" е запазена дума за подателя в JSON — приемаме и двете
    from_: str | int | None = Field(default=None, alias="from")
    gw_score_lt: int | None = Field(default=None, ge=0, le=101)   # №10: гейтове с оценка < N
    gw_score_gt: int | None = Field(default=None, ge=-1, le=100)
    model_config = {"populate_by_name": True}


class FromContextIn(BaseModel):
    context: ContextIn
    action: str = "deny"
    params: dict = Field(default_factory=dict)
    name: str | None = Field(default=None, max_length=96)


class ActivateIn(BaseModel):
    mode: str = "dry_run"
    ttl_hours: float | None = Field(default=None, gt=0, le=24 * 365)


async def _reload(request: Request) -> None:
    await request.app.state.policy.reload()


# --- литерални маршрути ---

@router.get("")
async def list_filters(request: Request, drafts: bool = False,
                       user: CurrentUser = Depends(require_perm("filters", "view"))):
    pool = request.app.state.pool
    await pool.execute(  # непотвърдени чернови над 1 ден се чистят
        "DELETE FROM filter_rules WHERE NOT enabled AND origin_context->>'draft' = 'true'"
        " AND created_at < now() - interval '1 day'")
    await request.app.state.policy.flush()
    rows = await pool.fetch(f"SELECT {COLS} FROM filter_rules ORDER BY priority, created_at")
    if not drafts:
        rows = [r for r in rows if _status(r) != "draft"]
    cnt = {}
    for c in await pool.fetch(
            "SELECT rule_id::text AS rid, verdict, sum(n)::bigint AS n FROM filter_counters_1m"
            " WHERE minute > now() - interval '1 hour' GROUP BY 1, 2"):
        cnt.setdefault(c["rid"], {})[c["verdict"]] = int(c["n"])
    day: dict = {}
    for c in await pool.fetch(
            "SELECT rule_id::text AS rid, verdict, sum(n)::bigint AS n FROM filter_counters_1m"
            " WHERE minute > now() - interval '24 hours' GROUP BY 1, 2"):
        day.setdefault(c["rid"], {})[c["verdict"]] = int(c["n"])
    order = {r.id: i + 1 for i, r in enumerate(x for x in request.app.state.policy.engine.rules if not x.id.startswith("zone:"))}
    bn = {str(b["id"]): b["name"] for b in await pool.fetch("SELECT id, name FROM bridge_configs")}
    out = []
    names = getattr(request.app.state, "names", None)
    for r in rows:
        m = _j(r["match"])
        o = _out(r, {
            "last_hour": cnt.get(str(r["id"]), {}), "last_day": day.get(str(r["id"]), {}), "order": order.get(str(r["id"])),
            "bridge_names": [bn.get(b, b) for b in m.get("bridge_ids", [])],
        })
        if names is not None:      # „Спри: гейт !xxxxxxxx“ -> име на гейта, без голо ID
            o["name"] = await names.text(o["name"])
        out.append(o)
    return {"data": out}


@router.post("", status_code=201)
async def create_filter(body: RuleIn, request: Request, user: CurrentUser = Depends(require_perm("filters", "operate"))):
    """Нова чернова (изключена). Пускането е отделна стъпка — /activate."""
    pool = request.app.state.pool
    m, params = _check(body.stage, body.action, "dry_run", body.params, body.match)
    active = _window(body.active)
    async with pool.acquire() as conn:
        async with conn.transaction():
            r = await conn.fetchrow(
                "INSERT INTO filter_rules (name, enabled, mode, stage, priority, match, action,"
                " params, origin_context, created_by, active) VALUES ($1,false,'dry_run',$2,$3,$4::jsonb,$5,"
                f"$6::jsonb,$7::jsonb,$8,$9) RETURNING {COLS}",
                body.name, body.stage, body.priority, m.model_dump_json(exclude_defaults=True),
                body.action, json.dumps(params), json.dumps(body.origin_context), user.username, active)
            await _version(conn, r["id"], _snapshot(r), user, "създадено")
    await audit(pool, user, "filter.create", "filter_rule", str(r["id"]),
                {"name": body.name, "stage": body.stage, "action": body.action})
    return {"data": _out(r)}


def _ctx_to_match(c: ContextIn) -> tuple[dict, str]:
    m: dict = {}
    if c.bridge_id:
        m["bridge_ids"] = [c.bridge_id]
    if c.gateway_id:
        m["gateway_ids"] = [c.gateway_id.lower()]
    if c.channel:
        m["channels"] = [c.channel]
    if c.portnum not in (None, ""):
        m["portnums"] = [c.portnum]
    if c.from_ not in (None, ""):
        m["from_nodes"] = [c.from_]
    if c.gw_score_lt is not None:
        m["gw_score_lt"] = c.gw_score_lt
    if c.gw_score_gt is not None:
        m["gw_score_gt"] = c.gw_score_gt
    if not m:
        raise HTTPException(422, "validation_failed: context без нито едно поле"
                                 " (bridge_id/gateway_id/channel/portnum/from/gw_score_lt)")
    stage = "edge" if c.bridge_id and c.bridge_id != "direct" else "core"
    return m, stage


@router.post("/from-context")
async def from_context(body: FromContextIn, request: Request,
                       user: CurrentUser = Depends(require_perm("filters", "operate"))):
    """КЛИК 1: контекстът на реда → чернова (записана, изключена) + PREVIEW от
    packet_obs. Нищо не е включено, докато не се извика /activate."""
    pool = request.app.state.pool
    if body.action not in ("deny", "rate"):
        raise HTTPException(422, "validation_failed: from-context поддържа action deny или rate")
    match, stage = _ctx_to_match(body.context)
    _names = getattr(request.app.state, "names", None)
    if body.context.bridge_id and body.context.bridge_id != "direct":
        try:
            uuid.UUID(body.context.bridge_id)
        except ValueError:
            raise HTTPException(422, "validation_failed: bridge_id не е валиден UUID")
        if not await pool.fetchval("SELECT 1 FROM bridge_configs WHERE id=$1", body.context.bridge_id):
            raise HTTPException(404, "not_found: мостът не съществува")
    m, params = _check(stage, body.action, "dry_run", body.params, match)
    name = body.name or _auto_name(body, match, stage)
    if _names is not None and not body.name:
        name = await _names.text(name)   # ID -> име още при създаването (не се пази гол ID в заглавието)
    preview = await compute_preview(pool, m)
    oc = {"draft": True, "context": body.context.model_dump(by_alias=True, exclude_none=True)}
    async with pool.acquire() as conn:
        async with conn.transaction():
            r = await conn.fetchrow(
                "INSERT INTO filter_rules (name, enabled, mode, stage, priority, match, action,"
                " params, origin_context, created_by) VALUES ($1,false,'dry_run',$2,100,$3::jsonb,$4,"
                f"$5::jsonb,$6::jsonb,$7) RETURNING {COLS}",
                name, stage, m.model_dump_json(exclude_defaults=True), body.action,
                json.dumps(params), json.dumps(oc), user.username)
            await _version(conn, r["id"], _snapshot(r), user, "чернова от контекст")
    await audit(pool, user, "filter.from_context", "filter_rule", str(r["id"]),
                {"context": oc["context"], "action": body.action})
    return {"data": {"rule": _out(r), "preview": preview}}


def _auto_name(body: FromContextIn, match: dict, stage: str) -> str:
    c = body.context
    parts = []
    if c.channel:
        parts.append(f"канал {c.channel}")
    if c.portnum not in (None, ""):
        parts.append(f"тип {c.portnum}")
    if c.from_ not in (None, ""):
        parts.append(f"от {c.from_}")
    if c.gateway_id:
        parts.append(f"гейт {c.gateway_id}")
    if c.gw_score_lt is not None:
        parts.append(f"гейтове с оценка под {c.gw_score_lt}")
    if c.gw_score_gt is not None:
        parts.append(f"гейтове с оценка над {c.gw_score_gt}")
    if c.bridge_id:
        parts.append("мост " + ("директно" if c.bridge_id == "direct" else c.bridge_id[:8]))
    verb = "Спри" if body.action == "deny" else "Ограничи"
    return f"{verb}: " + ", ".join(parts)


@router.post("/preview")
async def preview_match(body: RuleIn, request: Request, user: CurrentUser = Depends(require_perm("filters", "view"))):
    """PREVIEW на произволен match (без запис)."""
    m, _ = _check(body.stage, body.action, "dry_run", body.params, body.match)
    return {"data": await compute_preview(request.app.state.pool, m)}


# --- по правило ---

@router.get("/{rule_id}")
async def get_filter(rule_id: str, request: Request, user: CurrentUser = Depends(require_perm("filters", "view"))):
    o = _out(await _get(request.app.state.pool, rule_id))
    names = getattr(request.app.state, "names", None)
    if names is not None:
        o["name"] = await names.text(o["name"])
    return {"data": o}


@router.patch("/{rule_id}")
async def patch_filter(rule_id: str, body: PatchIn, request: Request,
                       user: CurrentUser = Depends(require_perm("filters", "operate"))):
    pool = request.app.state.pool
    r = await _get(pool, rule_id)
    _no_factory(r)
    if _is_enforcing(r):
        _need(user)
    name = body.name or r["name"]
    stage = body.stage or r["stage"]
    action = body.action or r["action"]
    match = body.match if body.match is not None else _j(r["match"])
    params = body.params if body.params is not None else _j(r["params"])
    prio = body.priority or r["priority"]
    m, params = _check(stage, action, r["mode"], params, match)
    active = r["active"] if body.active is None else _window(body.active)
    async with pool.acquire() as conn:
        async with conn.transaction():
            nr = await conn.fetchrow(
                "UPDATE filter_rules SET name=$2, stage=$3, action=$4, priority=$5, match=$6::jsonb,"
                f" params=$7::jsonb, active=$8, updated_at=now() WHERE id=$1 RETURNING {COLS}",
                r["id"], name, stage, action, prio, m.model_dump_json(exclude_defaults=True),
                json.dumps(params), active)
            await _version(conn, r["id"], _snapshot(nr), user, "редакция")
    await audit(pool, user, "filter.edit", "filter_rule", rule_id, {"name": name})
    await _reload(request)
    return {"data": _out(nr)}


@router.delete("/{rule_id}")
async def delete_filter(rule_id: str, request: Request, user: CurrentUser = Depends(require_perm("filters", "operate"))):
    pool = request.app.state.pool
    r = await _get(pool, rule_id)
    _no_factory(r)
    if _is_enforcing(r):
        _need(user)
    await pool.execute("DELETE FROM filter_rules WHERE id=$1", r["id"])
    await audit(pool, user, "filter.delete", "filter_rule", rule_id, {"name": r["name"]})
    await _reload(request)
    return {"data": {"ok": True}}


@router.post("/{rule_id}/activate")
async def activate_filter(rule_id: str, body: ActivateIn, request: Request,
                          user: CurrentUser = Depends(require_perm("filters", "operate"))):
    """КЛИК 2: пуска правилото като dry_run (operator) или enforce (admin),
    с ttl (часове) или завинаги (ttl_hours=null)."""
    pool = request.app.state.pool
    if body.mode not in MODES:
        raise HTTPException(422, "validation_failed: mode трябва да е enforce или dry_run")
    if body.mode == "enforce":
        _need(user)
    r = await _get(pool, rule_id)
    _no_factory(r)
    if _is_enforcing(r) and body.mode != "enforce":
        _need(user)  # понижаването на работещ enforce също е админско
    m, params = _check(r["stage"], r["action"], body.mode, _j(r["params"]), _j(r["match"]))
    exp = (datetime.now(timezone.utc) + timedelta(hours=body.ttl_hours)) if body.ttl_hours else None
    oc = _j(r["origin_context"])
    oc["draft"] = False
    async with pool.acquire() as conn:
        async with conn.transaction():
            nr = await conn.fetchrow(
                "UPDATE filter_rules SET enabled=true, mode=$2, expires_at=$3,"
                f" origin_context=$4::jsonb, updated_at=now() WHERE id=$1 RETURNING {COLS}",
                r["id"], body.mode, exp, json.dumps(oc))
            await _version(conn, r["id"], _snapshot(nr), user,
                           f"пуснато {body.mode}" + (f" за {body.ttl_hours} ч" if body.ttl_hours else " завинаги"))
    await audit(pool, user, "filter.activate", "filter_rule", rule_id,
                {"mode": body.mode, "ttl_hours": body.ttl_hours, "name": r["name"]})
    await _reload(request)
    return {"data": _out(nr)}


def _effective_stack(versions: list) -> list:
    """Стек от „съществени" версии: undo маха върха, всичко друго се добавя."""
    stack: list = []
    for v in versions:
        if v["note"] == "undo":
            if stack:
                stack.pop()
        else:
            stack.append(v)
    return stack


@router.post("/{rule_id}/undo")
async def undo_filter(rule_id: str, request: Request, user: CurrentUser = Depends(require_perm("filters", "operate"))):
    """Връща предишната версия; ако няма такава — изключва правилото."""
    pool = request.app.state.pool
    r = await _get(pool, rule_id)
    _no_factory(r)
    if _is_enforcing(r):
        _need(user)
    vers = await pool.fetch(
        "SELECT version, snapshot, note FROM filter_rule_versions WHERE rule_id=$1 ORDER BY version",
        r["id"])
    stack = _effective_stack(vers)
    if len(stack) >= 2:
        snap = _j(stack[-2]["snapshot"])
    elif r["enabled"]:
        snap = {**_snapshot(r), "enabled": False}
    else:
        raise HTTPException(409, "conflict: няма какво да се отмени")
    if snap.get("enabled") and snap.get("mode") == "enforce":
        _need(user)              # връщането НЕ е заобиколен път към „Спира наистина“
    exp = snap.get("expires_at")
    exp = datetime.fromisoformat(exp) if exp else None
    try:
        m, params = validate_rule(snap["stage"], snap["action"], snap["mode"],
                                  snap.get("params") or {}, snap.get("match") or {})
    except ValueError as exc:
        raise HTTPException(422, f"validation_failed: {exc}")
    async with pool.acquire() as conn:
        async with conn.transaction():
            nr = await conn.fetchrow(
                "UPDATE filter_rules SET name=$2, enabled=$3, mode=$4, stage=$5, priority=$6,"
                " match=$7::jsonb, action=$8, params=$9::jsonb, expires_at=$10, active=$11, updated_at=now()"
                f" WHERE id=$1 RETURNING {COLS}",
                r["id"], snap["name"], bool(snap["enabled"]), snap["mode"], snap["stage"],
                snap["priority"], m.model_dump_json(exclude_defaults=True), snap["action"],
                json.dumps(params), exp, snap.get("active"))
            await _version(conn, r["id"], _snapshot(nr), user, "undo")
    await audit(pool, user, "filter.undo", "filter_rule", rule_id,
                {"name": r["name"], "now": _status(nr)})
    await _reload(request)
    return {"data": _out(nr)}


@router.get("/{rule_id}/versions")
async def filter_versions(rule_id: str, request: Request, user: CurrentUser = Depends(require_perm("filters", "view"))):
    pool = request.app.state.pool
    r = await _get(pool, rule_id)
    rows = await pool.fetch(
        "SELECT version, snapshot, ts, username, note FROM filter_rule_versions"
        " WHERE rule_id=$1 ORDER BY version DESC", r["id"])
    return {"data": [{"version": x["version"], "snapshot": _j(x["snapshot"]), "ts": _iso(x["ts"]),
                      "user": x["username"], "note": x["note"]} for x in rows]}


@router.get("/{rule_id}/hits")
async def filter_hits(rule_id: str, request: Request, hours: int = Query(default=24, ge=1, le=720),
                      samples: int = Query(default=50, ge=0, le=200),
                      user: CurrentUser = Depends(require_perm("filters", "view"))):
    """Попадения по минута (filter_counters_1m) + последните отказани
    примери (пръстен от 200 в паметта — само от последния старт)."""
    pool = request.app.state.pool
    policy = request.app.state.policy
    r = await _get(pool, rule_id)
    await policy.flush()
    rows = await pool.fetch(
        "SELECT minute, verdict, n FROM filter_counters_1m WHERE rule_id=$1"
        " AND minute > now() - make_interval(hours => $2) ORDER BY minute", r["id"], hours)
    totals: dict[str, int] = {}
    series: dict = {}
    for x in rows:
        totals[x["verdict"]] = totals.get(x["verdict"], 0) + int(x["n"])
        series.setdefault(_iso(x["minute"]), {})[x["verdict"]] = int(x["n"])
    return {"data": {
        "rule_id": rule_id, "hours": hours, "totals": totals,
        "series": [{"minute": k, **v} for k, v in series.items()],
        "hits_total": int(r["hits"]),
        "samples": policy.samples(rule_id, samples),
        "samples_note": "последните отказани пакети (най-много 200 на правило), пазят се само в паметта",
    }}
