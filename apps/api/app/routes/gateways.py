"""Т37 API: гейтове×канали — кръстосаната референция (кой гейт кой канал
излъчва; кой канал през кои гейтове; имена от регистъра, път през мостове)."""
from __future__ import annotations

import json

import re

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from .. import gw_analytics, gw_strict
from ..broker.adapter import BrokerUnavailable
from ..security import CurrentUser, audit, require_admin, require_viewer
from ..zones import quarantine as qz

GW_RE = re.compile(r"^![0-9a-f]{8}$")


def _jsonb(v):
    """asyncpg връща jsonb като ТЕКСТ (урокът от Фаза 5)."""
    if isinstance(v, (list, dict)) or v is None:
        return v or []
    try:
        out = json.loads(v)
        return out if isinstance(out, list) else []
    except (json.JSONDecodeError, TypeError):
        return []

router = APIRouter(prefix="/v1/gateways", tags=["gateways"])


@router.get("")
async def gateways(request: Request, hours: int = 24,
                   user: CurrentUser = Depends(require_viewer)):
    """Списък: гейт → каналите, които излъчва (с бройки) + име от регистъра
    + от кого е чут (път: директен/мост). hours клампва 1..720."""
    pool = request.app.state.pool
    hours = min(max(hours, 1), 720)
    rows = await pool.fetch(
        "SELECT g.gateway_id, g.kind, g.first_seen, g.last_heard, g.quarantine_state, g.quarantine_until,"
        " r.short_name, r.long_name, r.status AS node_status,"
        " (SELECT jsonb_agg(jsonb_build_object('channel', c.channel,"
        "   'packets', c.packets, 'last_ts', c.last_ts) ORDER BY c.packets DESC)"
        "  FROM gateway_channels c WHERE c.gateway_id = g.gateway_id"
        "    AND c.last_ts > now() - make_interval(hours => $1)) AS channels,"
        " (SELECT sum(c.packets) FROM gateway_channels c"
        "  WHERE c.gateway_id = g.gateway_id"
        "    AND c.last_ts > now() - make_interval(hours => $1)) AS packets"
        " FROM gateways g"
        " LEFT JOIN node_registry r ON r.node_id = lower(g.gateway_id)"
        " WHERE g.last_heard > now() - make_interval(hours => $1)"
        " ORDER BY packets DESC NULLS LAST",
        hours)
    sc = await gw_analytics.load_scores(pool, "gateway")
    return {"data": {
        "hours": hours,
        "gateways": [
            {
                **gw_analytics.score_view(sc.get(r["gateway_id"])),   # №10: score + score_info (разбивка)
                "gateway_id": r["gateway_id"],
                "kind": r["kind"],
                "quarantine": r["quarantine_state"],        # №9: pending|suggested|active|released|exempt
                "quarantine_until": r["quarantine_until"].isoformat() if r["quarantine_until"] else None,
                "name": r["short_name"] or r["long_name"],
                "long_name": r["long_name"],
                "node_status": r["node_status"] or "unknown",   # Ф6: unknown|partial|known
                "packets": int(r["packets"] or 0),
                "channels": _jsonb(r["channels"]),
                "first_seen": r["first_seen"].isoformat(),
                "last_heard": r["last_heard"].isoformat(),
            }
            for r in rows
        ],
    }}


@router.get("/channels")
async def channels_crossref(request: Request, hours: int = 24,
                            user: CurrentUser = Depends(require_viewer)):
    """Обратната посока: канал → през кои гейтове минава (и бройки)."""
    pool = request.app.state.pool
    hours = min(max(hours, 1), 720)
    rows = await pool.fetch(
        "SELECT c.channel, sum(c.packets) AS packets,"
        " jsonb_agg(jsonb_build_object('gateway', c.gateway_id,"
        "   'packets', c.packets) ORDER BY c.packets DESC) AS gateways"
        " FROM gateway_channels c"
        " WHERE c.last_ts > now() - make_interval(hours => $1)"
        " GROUP BY c.channel ORDER BY packets DESC",
        hours)
    return {"data": {
        "hours": hours,
        "channels": [
            {
                "channel": r["channel"],
                "packets": int(r["packets"] or 0),
                "gateways": _jsonb(r["gateways"]),
            }
            for r in rows
        ],
    }}


@router.get("/matrix")
async def matrix(request: Request, hours: int = 24, bridge: str | None = None,
                 fresh: bool = False, scope: str = "all", user: CurrentUser = Depends(require_viewer)):
    """Гейт × мост: редове = гейтове (име, доверие), колони = мостове + „direct“;
    клетка = {packets, unique_pkts, first_wins, first_win_pct, dup_copies}; суми
    по ред/колона. ≤48 ч от packet_obs, по-дълго от gw_bridge_1h. ?bridge=<id>
    оставя само гейтовете, чути през този мост; ?scope=net — само „Моята мрежа“."""
    pool = request.app.state.pool
    only = None
    if scope == "net":
        from ..monitoring import group_sets
        only = (await group_sets(pool))["net"]
    names = request.app.state.names
    return {"data": await gw_analytics.cached(
        ("matrix", gw_analytics.clamp_hours(hours), bridge, tuple(sorted(only)) if only is not None else None), fresh,
        lambda: gw_analytics.matrix(pool, names, hours, bridge, only))}


@router.get("/overlap")
async def overlap(request: Request, hours: int = 24, fresh: bool = False,
                  user: CurrentUser = Depends(require_viewer)):
    """Припокриване: за всеки гейт — само през кой мост / комбинации (UpSet),
    латентност между мостове за един и същ пакет (p50/p95) + колко гейта са чути
    през 1, 2, ≥3 моста."""
    pool = request.app.state.pool
    names = request.app.state.names
    return {"data": await gw_analytics.cached(
        ("overlap", gw_analytics.clamp_hours(hours)), fresh,
        lambda: gw_analytics.overlap(pool, names, hours))}


@router.get("/quarantine")
async def quarantine_overview(request: Request, user: CurrentUser = Depends(require_viewer)):
    """№9: „Нови гейтове“ — карантина/предложения + излезлите през последните 24 ч, с критериите за излизане."""
    return {"data": await qz.overview(request.app.state.pool, request.app.state.names)}


class QuarantineSettingsIn(BaseModel):
    mode: str | None = None
    hours: int | None = None
    min_packets: int | None = None
    min_score: int | None = None


@router.put("/quarantine/settings")
async def quarantine_settings(body: QuarantineSettingsIn, request: Request,
                              user: CurrentUser = Depends(require_admin)):
    pool = request.app.state.pool
    try:
        cfg = qz.clean_settings({**await qz.settings(pool), **body.model_dump(exclude_none=True)})
    except ValueError as exc:
        raise HTTPException(422, f"validation_failed: {exc}")
    await pool.execute(
        "INSERT INTO settings (key, value) VALUES ($1, $2::jsonb)"
        " ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value", qz.SETTINGS_KEY, json.dumps(cfg))
    await audit(pool, user, "gateway.quarantine.settings", "settings", qz.SETTINGS_KEY, cfg)
    return {"data": cfg}


@router.post("/{gw}/quarantine/release")
async def quarantine_release(gw: str, request: Request, user: CurrentUser = Depends(require_admin)):
    """Един клик: гейтът излиза от карантината (или се затваря предложението)."""
    gw = gw.lower()
    mgr = request.app.state.quarantine
    prev = await request.app.state.pool.fetchval("SELECT quarantine_state FROM gateways WHERE gateway_id = $1", gw)
    if prev is None:
        raise HTTPException(404, "непознат гейт")
    if not await mgr.release(gw, "manual", by=user):
        raise HTTPException(409, "гейтът не е в карантина")
    if prev == "active":
        await mgr._reload_zones()
    return {"data": {"gateway_id": gw, "state": "released"}}


@router.post("/{gw}/quarantine/start")
async def quarantine_start(gw: str, request: Request, user: CurrentUser = Depends(require_admin)):
    """Приема предложението (или слага гейт в карантина ръчно): зона quarantine за N часа."""
    gw = gw.lower()
    if not GW_RE.match(gw):
        raise HTTPException(422, "гейт id трябва да е във вид !xxxxxxxx (8 hex)")
    mgr = request.app.state.quarantine
    if not await mgr.start_quarantine(gw, by=user):
        raise HTTPException(409, "гейтът е непознат, собствен или вече е в карантина")
    return {"data": {"gateway_id": gw, "state": "active"}}


@router.get("/scores")
async def scores(request: Request, user: CurrentUser = Depends(require_viewer)):
    """№10: готовите оценки (почасови) на гейтове и мостове с разбивка по съставки."""
    pool = request.app.state.pool
    allsc = await gw_analytics.load_scores(pool)
    return {"data": {"window_h": gw_analytics.SCORE_WINDOW_H, "min_packets": gw_analytics.SCORE_MIN_PACKETS,
                     "weights": gw_analytics.WEIGHTS,
                     "scores": [{"type": v["type"], "id": k, **gw_analytics.score_view(v)}
                                for k, v in sorted(allsc.items())]}}


@router.post("/scores/recompute")
async def scores_recompute(request: Request, user: CurrentUser = Depends(require_admin)):
    """Ръчно преизчисляване (иначе — на всеки час)."""
    runner = request.app.state.scores
    return {"data": await runner.run_once()}


@router.get("/{gw}")
async def gateway_profile(request: Request, gw: str, hours: int = 24,
                          user: CurrentUser = Depends(require_viewer)):
    """Профил на гейт: през кои мостове е чут, канали, portnum, уникалност, тренд 24 ч."""
    pool = request.app.state.pool
    out = await gw_analytics.profile(pool, request.app.state.names, gw.lower(), hours)
    if out is None:
        raise HTTPException(404, "непознат гейт")
    out.update(gw_analytics.score_view((await gw_analytics.load_scores(pool, "gateway")).get(gw.lower())))
    out["mode"] = "own" if out.get("trust") == "trusted" else "external"
    out["zone"] = "quarantine" if out.get("quarantine") == "active" else out["mode"]   # №9
    return {"data": out}


def gateway_acl_rules(gw: str) -> list[dict]:
    """ФЗ/Ф5: креденшъл на СОБСТВЕН гейт — публикува само под своя `!<gw>`
    (e/json/stat; корен с 1 или 2 нива регион), чете само канални теми; всичко
    друго е забранено. Редът се пази (EMQX проверява отгоре надолу)."""
    pub = []
    for root in ("msh/+", "msh/+/+"):
        pub += [f"{root}/2/e/+/{gw}", f"{root}/2/json/+/{gw}", f"{root}/2/stat/{gw}"]
    sub = []
    for root in ("msh/+", "msh/+/+"):
        sub += [f"{root}/2/e/+/#", f"{root}/2/json/+/#"]
    rules = [{"permission": "allow", "action": "publish", "topic": t} for t in pub]
    rules += [{"permission": "allow", "action": "subscribe", "topic": t} for t in sub]
    rules.append({"permission": "deny", "action": "all", "topic": "#"})
    return rules


class TrustIn(BaseModel):
    mode: str
    credential_id: str | None = None
    notes: str | None = None


@router.post("/{gw}/trust")
async def set_trust(gw: str, body: TrustIn, request: Request,
                    user: CurrentUser = Depends(require_admin)):
    """Собствен или външен гейт. own + credential_id → ACL само към `!<gw>` темите
    (подправянето е невъзможно от други креденшъли); external е по подразбиране."""
    gw = gw.lower()
    if not GW_RE.match(gw):
        raise HTTPException(422, "гейт id трябва да е във вид !xxxxxxxx (8 hex)")
    if body.mode not in ("own", "external"):
        raise HTTPException(422, "mode трябва да е own или external")
    if body.notes is not None and len(body.notes) > 500:
        raise HTTPException(422, "notes е най-много 500 символа")
    pool = request.app.state.pool
    adapter = request.app.state.adapter
    old = await pool.fetchrow(
        "SELECT g.credential_id, c.username FROM gateways g"
        " LEFT JOIN mqtt_credentials c ON c.id = g.credential_id WHERE g.gateway_id = $1", gw)
    cred = None
    acl: list[dict] = []
    if body.mode == "own" and body.credential_id:
        cred = await pool.fetchrow(
            "SELECT id, username, kind FROM mqtt_credentials WHERE id::text = $1", body.credential_id)
        if cred is None:
            raise HTTPException(404, "непознат креденшъл")
        if cred["kind"] == "suite":
            raise HTTPException(422, "suite креденшъл не може да е гейт")
        other = await pool.fetchval(
            "SELECT gateway_id FROM gateways WHERE credential_id = $1 AND gateway_id <> $2",
            cred["id"], gw)
        if other:
            raise HTTPException(409, f"креденшълът вече е привързан към {other}")
        acl = gateway_acl_rules(gw)
        try:
            await adapter.set_acl_rule_list(cred["username"], acl)
        except BrokerUnavailable as exc:
            raise HTTPException(503, f"broker_unavailable: {exc}")
    # непривързан вече креденшъл: връща се към client (ACL остава ограничителен)
    if old and old["credential_id"] and (cred is None or old["credential_id"] != cred["id"]):
        await pool.execute("UPDATE mqtt_credentials SET kind = 'client' WHERE id = $1 AND kind = 'gateway'",
                           old["credential_id"])
    await pool.execute(
        "INSERT INTO gateways (gateway_id, kind, trust, credential_id, notes, node_num)"
        " VALUES ($1, 'mqtt', $2, $3, $4, ('x' || substr($1, 2))::bit(32)::bigint)"
        " ON CONFLICT (gateway_id) DO UPDATE SET trust = $2, credential_id = $3,"
        " notes = coalesce($4, gateways.notes),"
        " quarantine_state = CASE WHEN $2 = 'trusted' AND gateways.quarantine_state IN ('pending','suggested','active')"
        "   THEN 'exempt' ELSE gateways.quarantine_state END",
        gw, "trusted" if body.mode == "own" else "observed",
        cred["id"] if cred else None, body.notes)
    if cred:
        await pool.execute("UPDATE mqtt_credentials SET kind = 'gateway' WHERE id = $1", cred["id"])
    zr = getattr(request.app.state, "zones", None)
    if zr is not None:
        await zr.reload()
    await audit(pool, user, "gateway.trust", "gateway", gw,
                {"mode": body.mode, "credential": cred["username"] if cred else None,
                 "acl_rules": len(acl)})
    return {"data": {"gateway_id": gw, "mode": body.mode,
                     "credential": cred["username"] if cred else None,
                     "acl": [f"{r['permission']} {r['action']} {r['topic']}" for r in acl],
                     "zone": "own" if body.mode == "own" else "external"}}


@router.get("/{gw}/strict")
async def strict_analytics(request: Request, gw: str, hours: int = 24, silence_x: float = 5.0,
                           user: CurrentUser = Depends(require_viewer)):
    """Строги анализи (само собствен гейт): хоп-0 SNR/RSSI, хопове, собствена
    телеметрия, наличност, брокерен изглед срещу собствен."""
    gw = gw.lower()
    if not GW_RE.match(gw):
        raise HTTPException(422, "гейт id трябва да е във вид !xxxxxxxx (8 hex)")
    pool = request.app.state.pool
    trust = await pool.fetchval("SELECT trust FROM gateways WHERE gateway_id = $1", gw)
    if trust is None:
        raise HTTPException(404, "непознат гейт")
    if trust != "trusted":
        raise HTTPException(409, "not_own_gateway: строгите анализи са само за гейт в режим „собствен“")
    silence_x = min(max(silence_x, 1.5), 100.0)
    return {"data": await gw_strict.strict(pool, request.app.state.names, gw, hours, silence_x)}
