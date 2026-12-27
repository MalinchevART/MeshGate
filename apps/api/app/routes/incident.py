"""№34: /v1/incidents — режим „инцидент“ (старт/край, бележник, пакет с доказателства json + текст)."""
from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from .. import incident
from ..permissions import allows
from ..security import CurrentUser, audit, require_perm

router = APIRouter(prefix="/v1/incidents", tags=["incident"])

SEL = "id::text AS id, title, started_at, window_from, ended_at, started_by, ended_by, summary"


class StartBody(BaseModel):
    title: str = Field("Инцидент", max_length=200)
    lookback_min: int = Field(60, ge=0, le=4320)


class NoteBody(BaseModel):
    text: str = Field(..., min_length=1, max_length=4000)


class EndBody(BaseModel):
    summary: str | None = Field(None, max_length=4000)


def _out(r) -> dict:
    d = dict(r)
    for k in ("started_at", "window_from", "ended_at"):
        d[k] = d[k].isoformat() if d.get(k) else None
    return d


async def _get(pool, iid: str) -> dict:
    try:
        r = await pool.fetchrow(f"SELECT {SEL} FROM incidents WHERE id = $1::uuid", iid)
    except Exception:
        raise HTTPException(404, "not found")
    if not r:
        raise HTTPException(404, "not found")
    return dict(r)


@router.get("")
async def list_incidents(request: Request, user: CurrentUser = Depends(require_perm("dashboard", "view"))):
    rows = await request.app.state.pool.fetch(f"SELECT {SEL} FROM incidents ORDER BY started_at DESC LIMIT 50")
    return {"data": [_out(r) for r in rows]}


@router.get("/active")
async def get_active(request: Request, user: CurrentUser = Depends(require_perm("dashboard", "view"))):
    inc = await incident.active(request.app.state.pool)
    return {"data": {"active": inc is not None, "incident": window_or_none(inc)}}


def window_or_none(inc):
    w = incident.window_view(inc)
    return w


@router.post("/start", status_code=201)
async def start(body: StartBody, request: Request, user: CurrentUser = Depends(require_perm("dashboard", "operate"))):
    pool = request.app.state.pool
    if await incident.active(pool):
        raise HTTPException(409, "вече има активен инцидент")
    frm = dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=body.lookback_min)
    title = body.title.strip() or "Инцидент"
    try:
        r = await pool.fetchrow(
            f"INSERT INTO incidents (title, window_from, started_by) VALUES ($1, $2, $3) RETURNING {SEL}",
            title, frm, user.username)
    except Exception:                                          # уникален индекс: паралелен старт
        raise HTTPException(409, "вече има активен инцидент")
    await pool.execute("INSERT INTO incident_notes (incident_id, author, kind, text) VALUES ($1::uuid,$2,'start',$3)",
                       r["id"], user.username, f"Инцидентът е открит: {title}. Давността е замразена.")
    await audit(pool, user, "incident.start", "incident", r["id"], {"title": title, "lookback_min": body.lookback_min})
    return {"data": _out(r)}


@router.get("/{iid}")
async def detail(iid: str, request: Request, user: CurrentUser = Depends(require_perm("dashboard", "view"))):
    pool = request.app.state.pool
    inc = await _get(pool, iid)
    notes = await pool.fetch("SELECT id, ts, author, kind, text FROM incident_notes WHERE incident_id = $1::uuid ORDER BY ts", iid)
    return {"data": {**_out(inc), "notes": [{**dict(n), "ts": n["ts"].isoformat()} for n in notes],
                     "window": incident.window_view(inc)}}


@router.post("/{iid}/notes", status_code=201)
async def add_note(iid: str, body: NoteBody, request: Request,
                   user: CurrentUser = Depends(require_perm("dashboard", "operate"))):
    pool = request.app.state.pool
    inc = await _get(pool, iid)
    if inc["ended_at"]:
        raise HTTPException(409, "инцидентът е приключен")
    r = await pool.fetchrow("INSERT INTO incident_notes (incident_id, author, text) VALUES ($1::uuid,$2,$3)"
                            " RETURNING id, ts, author, kind, text", iid, user.username, body.text.strip())
    return {"data": {**dict(r), "ts": r["ts"].isoformat()}}


@router.post("/{iid}/end")
async def end(iid: str, request: Request, body: EndBody | None = None,
              user: CurrentUser = Depends(require_perm("dashboard", "operate"))):
    pool = request.app.state.pool
    inc = await _get(pool, iid)
    if inc["ended_at"]:
        raise HTTPException(409, "инцидентът вече е приключен")
    summary = (body.summary if body else None) or None
    await pool.execute("UPDATE incidents SET ended_at = now(), ended_by = $2, summary = $3 WHERE id = $1::uuid",
                       iid, user.username, summary)
    await pool.execute("INSERT INTO incident_notes (incident_id, author, kind, text) VALUES ($1::uuid,$2,'end',$3)",
                       iid, user.username, "Инцидентът е приключен. Давността е отново в сила." + (f" {summary}" if summary else ""))
    await audit(pool, user, "incident.end", "incident", iid, {"summary": summary})
    return {"data": {"ended": True}}


async def _pack(request: Request, iid: str, user: CurrentUser) -> dict:
    pool = request.app.state.pool
    inc = await _get(pool, iid)
    return await incident.build_pack(pool, request.app.state.names, inc, with_audit=allows(user.perms, "admin", "view"))


@router.get("/{iid}/pack.json")
async def pack_json(iid: str, request: Request, user: CurrentUser = Depends(require_perm("dashboard", "view"))):
    p = await _pack(request, iid, user)
    await audit(request.app.state.pool, user, "incident.export", "incident", iid, {"format": "json"})
    return {"data": p}


@router.get("/{iid}/pack.txt", response_class=PlainTextResponse)
async def pack_txt(iid: str, request: Request, user: CurrentUser = Depends(require_perm("dashboard", "view"))):
    p = await _pack(request, iid, user)
    await audit(request.app.state.pool, user, "incident.export", "incident", iid, {"format": "txt"})
    return PlainTextResponse(incident.pack_text(p), headers={"Content-Disposition": f'attachment; filename="incident-{iid[:8]}.txt"'})
