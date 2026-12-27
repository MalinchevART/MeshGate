"""Ф7: аналитични метрики (7a) и аномалии (7b). Всичко за четене е viewer;
ack/resolve — operator; прагове — admin. /metrics (Prometheus) е отделен
(виж метрики.py: админ сесия, токен или loopback без прокси хедъри)."""
from __future__ import annotations

import json
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from pydantic import BaseModel

from ..analytics import detectors as D
from ..analytics import metrics as M
from ..security import CurrentUser, audit, require_admin, require_operator, require_viewer

router = APIRouter(prefix="/v1/analytics", tags=["analytics"])


def _opt(v: str | None) -> str | None:
    v = (v or "").strip()
    return v or None


async def _cached(key: tuple, fn):
    hit = M.cache_get(key)
    if hit is not None:
        return hit
    try:
        out = await fn()
    except M.BadFilter as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    M.cache_put(key, out)
    return out


@router.get("/summary")
async def summary(request: Request, hours: int = 24, user: CurrentUser = Depends(require_viewer)):
    pool, names = request.app.state.pool, request.app.state.names
    h = M.clamp_h(hours)
    return {"data": await _cached(("summary", h), lambda: M.summary(pool, names, h))}


@router.get("/bridge-impact/{bridge_id}")
async def bridge_impact(bridge_id: str, request: Request, hours: int = 24,
                        user: CurrentUser = Depends(require_viewer)):
    try:
        bid = str(uuid.UUID(bridge_id))
    except ValueError:
        raise HTTPException(status_code=404, detail="bridge_not_found")
    pool, names = request.app.state.pool, request.app.state.names
    h = M.clamp_h(hours)
    out = await _cached(("impact", bid, h), lambda: M.bridge_impact(pool, names, bid, h))
    if out is None:
        raise HTTPException(status_code=404, detail="bridge_not_found")
    return {"data": out}



@router.get("/gateway-impact/{gateway_id}")
async def gateway_impact(gateway_id: str, request: Request, hours: int = 24,
                         user: CurrentUser = Depends(require_viewer)):
    pool, names = request.app.state.pool, request.app.state.names
    h = M.clamp_h(hours)
    gid = gateway_id.strip().lower()
    out = await _cached(("gwimpact", gid, h), lambda: M.gateway_impact(pool, names, gid, h))
    if out is None:
        raise HTTPException(status_code=404, detail="gateway_not_found")
    return {"data": out}


@router.get("/grafana-dashboard")
async def grafana_dashboard(user: CurrentUser = Depends(require_viewer)):
    """Готово табло за Grafana (import JSON). Същият файл е в docs/grafana/."""
    from pathlib import Path
    raw = (Path(__file__).resolve().parent.parent / "analytics" / "grafana" / "meshgate.json").read_text("utf-8")
    return Response(raw, media_type="application/json",
                    headers={"Content-Disposition": 'attachment; filename="meshgate-grafana.json"'})


# ----------------------------------------------------------------- аномалии ----
def _j(v):
    if isinstance(v, str):
        try:
            return json.loads(v)
        except ValueError:
            return None
    return v


def _anomaly(r) -> dict:
    return {"id": r["id"], "kind": r["kind"], "subject": r["subject"], "score": float(r["score"]),
            "window_s": r["window_s"], "details": _j(r["details"]) or {}, "explain": r["explain"],
            "first_ts": r["first_ts"].isoformat(), "last_ts": r["last_ts"].isoformat(), "status": r["status"],
            "culprit": _j(r["culprit"]), "occurrences": r["occurrences"],
            "ack_by": r["ack_by"], "ack_at": r["ack_at"].isoformat() if r["ack_at"] else None,
            "resolved_at": r["resolved_at"].isoformat() if r["resolved_at"] else None,
            "resolved_by": r["resolved_by"]}


@router.get("/anomalies")
async def anomalies(request: Request, status: str | None = None, kind: str | None = None, limit: int = 100,
                    user: CurrentUser = Depends(require_viewer)):
    """status: open | ack | resolved | active (open+ack; по подразбиране) | all. kind: един от видовете."""
    st = (status or "active").strip().lower()
    if st not in ("open", "ack", "resolved", "active", "all"):
        raise HTTPException(status_code=422, detail="bad_status")
    if kind and kind not in D.ALL_KINDS:
        raise HTTPException(status_code=422, detail="bad_kind")
    limit = min(max(limit, 1), 500)
    pool = request.app.state.pool
    rows = await pool.fetch(
        "SELECT * FROM net_anomalies"
        " WHERE ($1 = 'all' OR ($1 = 'active' AND status <> 'resolved') OR status = $1)"
        "   AND ($2::text IS NULL OR kind = $2)"
        " ORDER BY (status = 'resolved'), (status = 'ack'), score DESC, last_ts DESC LIMIT $3",
        st, kind or None, limit)
    counts = await pool.fetch(
        "SELECT kind, status, count(*)::int n FROM net_anomalies WHERE status <> 'resolved' GROUP BY 1, 2")
    out = [_anomaly(r) for r in rows]
    names = getattr(request.app.state, "names", None)
    if names is not None:
        for o in out:     # „!xxxxxxxx“ в обяснението -> име (без голо ID на екрана)
            o["explain"] = await names.text(o["explain"])
    return {"data": {"anomalies": out,
                     "counts": {"open": sum(c["n"] for c in counts if c["status"] == "open"),
                                "ack": sum(c["n"] for c in counts if c["status"] == "ack"),
                                "by_kind": {k: sum(c["n"] for c in counts if c["kind"] == k) for k in D.ALL_KINDS}}}}


async def _transition(request: Request, aid: int, action: str, user: CurrentUser) -> dict:
    pool = request.app.state.pool
    if action == "ack":
        row = await pool.fetchrow(
            "UPDATE net_anomalies SET status = 'ack', ack_by = $2, ack_at = now()"
            " WHERE id = $1 AND status = 'open' RETURNING *", aid, user.username)
    else:
        row = await pool.fetchrow(
            "UPDATE net_anomalies SET status = 'resolved', resolved_at = now(), resolved_by = $2"
            " WHERE id = $1 AND status <> 'resolved' RETURNING *", aid, user.username)
    if row is None:
        cur = await pool.fetchval("SELECT status FROM net_anomalies WHERE id = $1", aid)
        if cur is None:
            raise HTTPException(status_code=404, detail="anomaly_not_found")
        raise HTTPException(status_code=409, detail=f"already_{cur}")
    await audit(pool, user, f"analytics.{action}", "anomaly", str(aid), {"kind": row["kind"], "subject": row["subject"]})
    if action == "resolve":
        eng = getattr(request.app.state, "analytics", None)
        if eng is not None:
            eng.emit([], [{"id": row["id"], "kind": row["kind"], "subject": row["subject"], "score": float(row["score"]),
                           "explain": row["explain"], "status": "resolved", "culprit": _j(row["culprit"])}])
    out = _anomaly(row)
    names = getattr(request.app.state, "names", None)
    if names is not None:
        out["explain"] = await names.text(out["explain"])
    return {"data": out}


@router.get("/anomalies/{aid}")
async def anomaly_one(aid: int, request: Request, user: CurrentUser = Depends(require_viewer)):
    """№31: една аномалия по id — за постоянния адрес /anomalies/<id>."""
    row = await request.app.state.pool.fetchrow("SELECT * FROM net_anomalies WHERE id = $1", aid)
    if row is None:
        raise HTTPException(status_code=404, detail="anomaly_not_found")
    out = _anomaly(row)
    names = getattr(request.app.state, "names", None)
    if names is not None:
        out["explain"] = await names.text(out["explain"])
    return {"data": out}


@router.get("/anomalies/{aid}/owner-report")
async def owner_report(aid: int, request: Request, lang: str = "bg", user: CurrentUser = Depends(require_viewer)):
    """№23: готов текст за собственика на зле настроен гейт (BG/EN) — само за копиране, нищо не се изпраща."""
    from ..analytics import owner_report as orp
    from ..config import settings
    row = await request.app.state.pool.fetchrow("SELECT * FROM net_anomalies WHERE id = $1", aid)
    if row is None:
        raise HTTPException(status_code=404, detail="anomaly_not_found")
    a = _anomaly(row)
    if a["kind"] != "misconfig_gw":
        raise HTTPException(status_code=422, detail="report_only_for_misconfig_gw")
    if lang not in orp.LANGS:
        raise HTTPException(status_code=422, detail="lang: bg|en")
    gid = (a.get("culprit") or {}).get("id") or a["subject"]
    names = getattr(request.app.state, "names", None)
    info = await names.info(gid) if names is not None else {}
    gname = info.get("title") if info and info.get("title") != gid else ""
    a["subject"] = gid
    rep = orp.build(a, gname, lang, settings().meshgate_instance or "MeshGate",
                    fmt_time=lambda x: str(x)[:16].replace("T", " ") + " UTC" if x else "?")
    await audit(request.app.state.pool, user, "analytics.owner_report", "anomaly", str(aid), {"lang": lang})
    return {"data": {**rep, "anomaly_id": aid, "gateway": gid, "gateway_name": gname or None}}


@router.post("/anomalies/{aid}/ack")
async def ack(aid: int, request: Request, user: CurrentUser = Depends(require_operator)):
    return await _transition(request, aid, "ack", user)


@router.post("/anomalies/{aid}/resolve")
async def resolve(aid: int, request: Request, user: CurrentUser = Depends(require_operator)):
    return await _transition(request, aid, "resolve", user)


@router.post("/run")
async def run_now(request: Request, user: CurrentUser = Depends(require_admin)):
    """Пуска един цикъл на AnalyticsEngine веднага (диагностика/тестове)."""
    out = await request.app.state.analytics.run_once(force=True)
    await audit(request.app.state.pool, user, "analytics.run", "analytics", None, out)
    return {"data": out}


# ------------------------------------------------------------------ прагове ----
@router.get("/thresholds")
async def get_thresholds(request: Request, user: CurrentUser = Depends(require_viewer)):
    eng = request.app.state.analytics
    return {"data": {"effective": await eng.thresholds(), "defaults": D.DEFAULTS,
                     "bounds": {k: {"min": v[1], "max": v[2]} for k, v in D.BOUNDS.items()},
                     "kinds": list(D.KINDS), "settings_key": D.SETTINGS_KEY}}


class ThresholdsIn(BaseModel):
    values: dict


@router.put("/thresholds")
async def put_thresholds(body: ThresholdsIn, request: Request, user: CurrentUser = Depends(require_admin)):
    """Приема само известни ключове в границите им (останалото се отхвърля с 422);
    {} връща подразбиращите се стойности."""
    bad = [k for k in body.values if k != "disabled" and k not in D.BOUNDS]
    if bad:
        raise HTTPException(status_code=422, detail="unknown_threshold: " + ", ".join(sorted(bad)[:5]))
    eff = D.thresholds(body.values)
    for k, v in body.values.items():
        if k == "disabled":
            continue
        if isinstance(v, bool) or not isinstance(v, (int, float)) or eff[k] != float(v):
            raise HTTPException(status_code=422, detail=f"threshold_out_of_range: {k}")
    pool = request.app.state.pool
    await pool.execute(
        "INSERT INTO settings (key, value) VALUES ($1, $2::jsonb)"
        " ON CONFLICT (key) DO UPDATE SET value = $2::jsonb, updated_at = now()",
        D.SETTINGS_KEY, json.dumps(body.values))
    await audit(pool, user, "analytics.thresholds", "settings", D.SETTINGS_KEY, {"keys": sorted(body.values)[:30]})
    return {"data": {"effective": await request.app.state.analytics.thresholds()}}


@router.get("/{metric}")
async def metric(metric: str, request: Request, hours: int = 24, gateway: str | None = None,
                 bridge: str | None = None, channel: str | None = None, zone: str | None = None,
                 by: str | None = None, user: CurrentUser = Depends(require_viewer)):
    fn = M.FUNCS.get(metric)
    if fn is None:
        raise HTTPException(status_code=404, detail="unknown_metric")
    pool, names = request.app.state.pool, request.app.state.names
    h = M.clamp_h(hours)
    kw = dict(hours=h, gateway=_opt(gateway), bridge=_opt(bridge), channel=_opt(channel), zone=_opt(zone))
    if by and metric in ("dup_ratio", "traffic"):
        kw["by"] = by
    key = ("m", metric, tuple(sorted(kw.items())))
    return {"data": await _cached(key, lambda: fn(pool, names, **kw))}
