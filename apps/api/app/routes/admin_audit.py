"""Одит: кой, какво, кога, откъде и какво точно е сменено.

Търси се на три стъпки: група (роля) → акаунт → вид действие. Редът се отваря (GET /audit/{id}) и показва „преди“ и „след“,
които базата сама е записала за същата заявка (audit_changes, миграция 071). Записите от степен 1 не се трият от никого —
пази ги тригер в базата; веригата им се проверява с audit_verify()."""

from __future__ import annotations

import csv
import io
import json
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from ..security import CurrentUser, audit, require_admin, require_perm

router = APIRouter(prefix="/v1/admin/audit", tags=["admin"])
view = require_perm("audit", "view")

# вид действие → с какво започва кодът му. „Друго“ = всичко, което не е тук.
KINDS: dict[str, tuple[str, ...]] = {
    "login": ("auth.",),
    "accounts": ("user.", "role.", "session.", "token.", "super.", "broker.credential_", "broker.suite_credential_", "integration.token_",
                 "local_bridge.password", "local_bridge.create", "local_bridge.rights"),
    "bridges": ("bridge.", "local_bridge."),
    "protect": ("filter.", "zone.", "zone_level.", "gateway.", "learning.", "known_channel.", "endpoint."),
    "routing": ("routing.", "relay.", "outbound."),
    "nodes": ("device.", "node.", "map_names.", "probing."),
    "automation": ("automation.", "hook.", "notify.", "ha.", "critical.", "incident."),
    "integrations": ("integration.", "broker.", "center.", "ext.", "egress."),
    "system": ("system.", "security.", "backup.", "settings_pack.", "ports.", "capacity.", "audit.", "dash.", "config.", "analytics."),
}
EXTERNAL = ("ext.", "egress.", "integration.", "hook.", "automation.hook.", "n8n.", "ha.")
GROUPS = ("super", "admin", "operator", "viewer", "system", "gone")
# ролята към момента на записа; за старите записи — сегашната роля на акаунта
_ROLE = ("CASE WHEN a.username IS NULL AND a.action NOT LIKE 'auth.%' THEN 'system' ELSE coalesce(a.role,"
         " (SELECT u.role FROM users u WHERE u.username = coalesce(a.username, a.entity_id)), 'gone') END")
# вход: името е в обекта, защото още няма влязъл човек
_WHO = "coalesce(a.username, CASE WHEN a.action LIKE 'auth.%' AND a.entity = 'user' THEN a.entity_id END)"


def _like(p: str) -> str:
    return p.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def where(group=None, username=None, kind=None, action=None, since=None, until=None, q=None, external=False, tier=None) -> tuple[str, list]:
    w, args = ["TRUE"], []

    def add(sql: str, v) -> None:
        args.append(v)
        w.append(sql.replace("?", f"${len(args)}"))

    if group:
        if group not in GROUPS:
            raise HTTPException(status_code=422, detail="validation_failed: непозната група")
        add(f"{_ROLE} = ?", group)
    if username:
        add(f"{_WHO} = ?", username)
    if kind == "other":
        add("NOT (a.action LIKE ANY(?::text[]))", [_like(p) for ps in KINDS.values() for p in ps])
    elif kind:
        if kind not in KINDS:
            raise HTTPException(status_code=422, detail="validation_failed: непознат вид")
        add("a.action LIKE ANY(?::text[])", [_like(p) for p in KINDS[kind]])
    if external:
        add("a.action LIKE ANY(?::text[])", [_like(p) for p in EXTERNAL])
    if action:
        add("a.action LIKE ?", _like(action))
    if since:
        add("a.ts >= ?", since)
    if until:
        add("a.ts <= ?", until)
    if tier:
        add("a.tier = ?", tier)
    if q:
        add("(a.entity_id ILIKE ? OR a.entity ILIKE ? OR a.details::text ILIKE ? OR a.reason ILIKE ?)", f"%{q}%")
    return " AND ".join(w), args


def _j(v):
    return json.loads(v) if isinstance(v, str) else v


def _row(r) -> dict:
    return {"id": r["id"], "ts": r["ts"].isoformat(), "username": r["who"], "role": r["grp"], "action": r["action"], "entity": r["entity"],
            "entity_id": r["entity_id"], "details": _j(r["details"]), "ip": r["ip"], "reason": r["reason"], "tier": r["tier"], "changes": r["changes"]}


_SELECT = (f"SELECT a.id, a.ts, {_WHO} AS who, {_ROLE} AS grp, a.action, a.entity, a.entity_id, a.details, a.ip, a.reason, a.tier, a.req,"
           " CASE WHEN a.req IS NULL THEN 0 ELSE (SELECT count(*) FROM audit_changes c WHERE c.req = a.req) END AS changes FROM audit_log a")


def _params(group: str | None = None, username: str | None = None, kind: str | None = None, action: str | None = None,
            since: datetime | None = None, until: datetime | None = None, q: str | None = None, external: bool = False,
            tier: int | None = Query(None, ge=1, le=3)):
    return where(group, username, kind, action, since, until, q, external, tier)


@router.get("")
async def audit_list(request: Request, w=Depends(_params), limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0),
                     user: CurrentUser = Depends(view)):
    sql, args = w
    pool = request.app.state.pool
    total = await pool.fetchval(f"SELECT count(*) FROM audit_log a WHERE {sql}", *args)
    rows = await pool.fetch(f"{_SELECT} WHERE {sql} ORDER BY a.ts DESC, a.id DESC LIMIT {limit} OFFSET {offset}", *args)
    return {"data": {"total": total, "items": [_row(r) for r in rows]}}


@router.get("/people")
async def audit_people(request: Request, days: int = Query(90, ge=1, le=3650), user: CurrentUser = Depends(view)):
    """Първите две стъпки на търсенето: групите и хората в тях, с броя записи по вид."""
    kind = "CASE " + " ".join(f"WHEN a.action LIKE ANY(${i + 2}::text[]) THEN '{k}'" for i, k in enumerate(KINDS)) + " ELSE 'other' END"
    rows = await request.app.state.pool.fetch(
        f"SELECT {_ROLE} AS grp, {_WHO} AS who, {kind} AS kind, count(*) AS n, max(a.ts) AS last FROM audit_log a"
        " WHERE a.ts > now() - make_interval(days => $1) GROUP BY 1, 2, 3", days, *[[_like(p) for p in ps] for ps in KINDS.values()])
    out: dict[str, dict] = {g: {"group": g, "n": 0, "people": {}} for g in GROUPS}
    for r in rows:
        g = out[r["grp"]] if r["grp"] in out else out["gone"]
        g["n"] += r["n"]
        p = g["people"].setdefault(r["who"] or "", {"username": r["who"], "n": 0, "last": r["last"], "kinds": {}})
        p["n"] += r["n"]
        p["last"] = max(p["last"], r["last"])
        p["kinds"][r["kind"]] = p["kinds"].get(r["kind"], 0) + r["n"]
    return {"data": {"kinds": [*KINDS, "other"], "groups": [
        {**g, "people": [{**p, "last": p["last"].isoformat()} for p in sorted(g["people"].values(), key=lambda p: p["last"], reverse=True)]}
        for g in out.values()]}}


@router.get("/actions")
async def audit_actions(request: Request, user: CurrentUser = Depends(view)):
    rows = await request.app.state.pool.fetch("SELECT DISTINCT split_part(action, '.', 1) AS grp FROM audit_log ORDER BY 1")
    return {"data": [r["grp"] for r in rows]}


@router.get("/verify")
async def audit_check(request: Request, user: CurrentUser = Depends(view)):
    """Цели ли са защитените записи: липсващ или променен къса веригата."""
    r = await request.app.state.pool.fetchrow("SELECT * FROM audit_verify()")
    return {"data": {"ok": r["broken_at"] is None, "total": r["total"], "broken_at": r["broken_at"], "broken_id": r["broken_id"]}}


@router.get("/export")
async def audit_export(request: Request, w=Depends(_params), user: CurrentUser = Depends(view)):
    sql, args = w
    pool = request.app.state.pool
    rows = await pool.fetch(f"{_SELECT} WHERE {sql} ORDER BY a.ts DESC, a.id DESC LIMIT 50000", *args)
    buf = io.StringIO()
    wr = csv.writer(buf)
    wr.writerow(["ts", "username", "action", "entity", "entity_id", "details", "role", "ip", "reason"])
    for r in rows:
        vals = [r["ts"].isoformat(), r["who"] or "", r["action"], r["entity"] or "", r["entity_id"] or "",
                json.dumps(_j(r["details"]), ensure_ascii=False), r["grp"], r["ip"] or "", r["reason"] or ""]
        # клетка, започваща с =, +, - или @, Excel я изпълнява като формула
        wr.writerow(["'" + v if v[:1] in ("=", "+", "-", "@") else v for v in vals])
    await audit(pool, user, "audit.export", "audit", None, {"rows": len(rows)})
    return Response(buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="meshgate-audit.csv"'})


class PurgeIn(BaseModel):
    days: int = Field(ge=30, le=3650)
    reason: str = Field(min_length=3, max_length=300)


@router.post("/purge")
async def audit_purge(body: PurgeIn, request: Request, user: CurrentUser = Depends(require_admin)):
    """Чисти само обикновените записи (степен 3) и важните над година (степен 2). Защитените остават; базата и сама ги отказва."""
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="forbidden: само администратор")
    pool = request.app.state.pool
    now = datetime.now(timezone.utc)
    n = await pool.fetchval(
        "WITH d AS (DELETE FROM audit_log WHERE (tier = 3 AND ts < $1) OR (tier = 2 AND ts < $2) RETURNING 1) SELECT count(*) FROM d",
        now - timedelta(days=body.days), now - timedelta(days=max(body.days, 366)))
    await audit(pool, user, "audit.purge", "audit", None, {"days": body.days, "deleted": n}, reason=body.reason)
    return {"data": {"deleted": n}}


@router.get("/{audit_id}")
async def audit_one(audit_id: int, request: Request, user: CurrentUser = Depends(view)):
    """Един запис: какво е било и какво е станало."""
    pool = request.app.state.pool
    r = await pool.fetchrow(f"{_SELECT} WHERE a.id = $1", audit_id)
    if r is None:
        raise HTTPException(status_code=404, detail="not_found")
    ch = await pool.fetch("SELECT tbl, row_id, label, op, before, after FROM audit_changes WHERE req = $1 ORDER BY id LIMIT 200", r["req"]) if r["req"] else []
    return {"data": {**_row(r), "diff": [{"table": c["tbl"], "row": c["row_id"], "label": c["label"], "op": c["op"],
                                         "before": _j(c["before"]), "after": _j(c["after"])} for c in ch]}}
