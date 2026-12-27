"""Ф9: федерация — версиониран договор /v1/ext/* (MeshControl, Контролният център, n8n).

Автентикация: `Authorization: Bearer mg_…`; всеки маршрут иска обхват (виж ext/scopes.py).
Договорът е стабилен в рамките на v1: само ДОБАВЯНЕ на полета/маршрути (виж docs/18b-federation-contract.md);
снимката docs/api/ext-v1.json се пази от contract тест. Вътрешните маршрути се преизползват
(същата логика, един източник на истина), като се извикват със синтетичен потребител."""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import re
import time
import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request, Security, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, ConfigDict, Field

from ..enrich.observations import merge_current
from ..ext import EXT_VERSION
from ..ext import capabilities as caps
from ..ext.entity import color_slot
from ..ext.auth import ExtPrincipal, authenticate, require_scope
from ..ext.hub import CHANNELS, ExtClient, iso, packet_event
from ..ext.scopes import ALL_SCOPES, expand, has_scope
from ..names import resolve_entry
from ..security import CurrentUser, audit, client_ip
from . import analytics as analytics_routes
from . import bridges as bridges_routes
from . import enrichment as enrichment_routes
from . import filters as filters_routes
from . import packets as packets_routes
from . import zones as zones_routes

log = logging.getLogger("meshgate.ext")

router = APIRouter(prefix="/v1/ext", tags=["ext-v1"])

WS_AUTH_TIMEOUT_S = 5.0
WS_HEARTBEAT_S = 20.0
WS_RECHECK_S = 60.0       # на колко се проверява дали токенът още важи
WS_MAX_CLIENTS = 100
WS_MAX_MSG = 4096
NODE_RE = re.compile(r"^![0-9a-f]{1,8}$")


def needs(scope: str | None):
    return Security(require_scope(scope), scopes=[scope] if scope else [])


# --------------------------------------------------------------------------------- модели ----
class PacketKey(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    from_: str = Field(alias="from", description="подател !xxxxxxxx (MeshPacket.from)")
    packet_id: int = Field(description="MeshPacket.id (брояч на подателя; уникален само заедно с `from`)")


class Attribution(BaseModel):
    source_kind: str = Field(description="direct | bridge")
    zone: str | None = None
    bridge_id: str | None = None
    gateway_id: str | None = None


class PacketEvent(BaseModel):
    """mg.packet.v1 — една и съща форма в REST (/packets) и в WS (канал `packet`)."""
    model_config = ConfigDict(populate_by_name=True)
    key: PacketKey
    ts: str
    channel: str | None = None
    portnum: int | None = None
    hops: int | None = Field(default=None, description="hop_start − hop_limit; null = неизвестно")
    via_mqtt: bool | None = None
    size: int | None = None
    attribution: Attribution
    heard_by_count: int
    verdict: str = Field(description="accepted | self_echo")


class PacketPage(BaseModel):
    data: list[PacketEvent]
    next_cursor: str | None = Field(default=None, description="подай като ?before= за следващата (по-стара) страница")


class NodeAttr(BaseModel):
    value: Any = None
    source: str
    confidence: float
    ts: str | None = None
    gateway_id: str | None = None
    bridge_id: str | None = None
    zone: str | None = None


class NodeName(BaseModel):
    title: str
    badge: str
    long_name: str | None = None
    short_name: str | None = None
    alias: str | None = None
    quality: str


class NodeItem(BaseModel):
    id: str
    num: int
    status: str = Field(description="unknown | partial | known")
    name: NodeName
    hw_model: int | None = None
    role: int | None = None
    firmware: str | None = None
    position: dict | None = None
    pubkey_fingerprint: str | None = None
    pubkey_changed: bool = False
    first_seen: str | None = None
    last_heard: str | None = None
    updated_at: str
    attrs: dict[str, NodeAttr] = Field(default_factory=dict, description="текуща стойност по атрибут: най-високо доверие")


class NodePage(BaseModel):
    data: list[NodeItem]
    next_cursor: str | None = None
    next_since: str | None = Field(default=None, description="подай като ?since= при следващото обновяване")


class GatewayCounters(BaseModel):
    packets: int = 0
    unique_pkts: int = 0
    first_wins: int = 0
    dup_copies: int = 0


class GatewayChannel(BaseModel):
    channel: str
    packets: int
    last_ts: str | None = None


class GatewayItem(BaseModel):
    gateway_id: str
    name: str | None = None
    long_name: str | None = None
    kind: str | None = None
    trust: str = Field(description="unknown | observed | trusted")
    zone: str = Field(description="own (trusted) | external")
    node_status: str
    packets: int
    channels: list[GatewayChannel] = Field(default_factory=list)
    counters: GatewayCounters
    first_seen: str | None = None
    last_heard: str | None = None


class GatewayList(BaseModel):
    data: list[GatewayItem]
    hours: int


class GuardSummary(BaseModel):
    enabled: bool
    mode: str
    h24: dict[str, int] = Field(default_factory=dict, description="pass | block | would_block за 24 ч")


class BridgeItem(BaseModel):
    id: str
    name: str
    enabled: bool
    direction: str
    role: str | None = None
    region_filter: str | None = None
    health: str | None = None
    counters: dict[str, int] = Field(default_factory=dict, description="броячи на двигателя от старта")
    totals: dict[str, dict[str, int]] = Field(default_factory=dict, description="received/passed/blocked за m1, m15, h24")
    guards: dict[str, GuardSummary] = Field(default_factory=dict)


class BridgeList(BaseModel):
    data: list[BridgeItem]


class MeInfo(BaseModel):
    api: str
    version: str
    token: str
    scopes: list[str]
    ws: dict


class FiltersFromContextIn(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    context: filters_routes.ContextIn
    action: str = Field(default="deny", description="deny | rate")
    params: dict = Field(default_factory=dict)
    name: str | None = Field(default=None, max_length=96)


class FilterActivateIn(BaseModel):
    mode: str = Field(default="dry_run", description="през /v1/ext само dry_run; enforce се пуска от администратор в MeshGate")
    ttl_hours: float | None = Field(default=None, gt=0, le=24 * 365)


class OutboundSendIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    target: str | None = Field(default=None, max_length=64, description="име/id на цел от allowlist-а (с ext_allowed)")
    to: str | None = Field(default=None, max_length=16, description="!hex за директно съобщение; иначе broadcast")
    prefix: str = Field(default="", max_length=48)


class NotifyIn(BaseModel):
    channel: str | None = Field(default=None, max_length=64, description="име или id на настроен канал (Известия → Канали)")
    kind: str | None = Field(default=None, max_length=32, description="вид канал (telegram, slack, …) — до всички ВКЛЮЧЕНИ канали от него; вместо `channel`")
    title: str | None = Field(default=None, max_length=200)
    text: str = Field(min_length=1, max_length=2000)
    severity: str = Field(default="info", description="info | important | critical")
    link: str | None = Field(default=None, max_length=500, description="http(s) адрес „отвори“")


# ------------------------------------------------------------------------------- помощници ----
def _viewer(p: ExtPrincipal) -> CurrentUser:
    return CurrentUser(id=None, username=p.actor, role="viewer")      # id=None → audit без FK към users


def _operator(p: ExtPrincipal) -> CurrentUser:
    return CurrentUser(id=None, username=p.actor, role="operator")


def _iso(t) -> str | None:
    return iso(t) if t is not None else None


def _j(v):
    if isinstance(v, str):
        try:
            return json.loads(v)
        except ValueError:
            return None
    return v


def encode_cursor(ts: datetime, ident) -> str:
    raw = f"{ts.isoformat()}|{ident}".encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(c: str) -> tuple[datetime, str | None]:
    """Курсор от encode_cursor, или (за удобство) просто ISO-8601 време. 422 при невалиден вход."""
    txt = (c or "").strip()
    try:
        dt, ident = datetime.fromisoformat(txt.replace("Z", "+00:00")), None
    except ValueError:
        try:
            raw = base64.b64decode(txt.replace("-", "+").replace("_", "/") + "=" * (-len(txt) % 4), validate=True).decode()
            ts_s, sep, ident = raw.partition("|")
            if not sep:
                raise ValueError("no separator")
            dt, ident = datetime.fromisoformat(ts_s), (ident or None)
        except (ValueError, UnicodeDecodeError):
            raise HTTPException(status_code=422, detail="invalid_cursor")
    return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)), ident


def parse_since(v: str | None) -> datetime | None:
    if not v:
        return None
    try:
        dt = datetime.fromisoformat(v.strip().replace("Z", "+00:00"))
    except ValueError:
        raise HTTPException(status_code=422, detail="invalid_since")
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _node_id(v: str) -> str:
    nid = (v or "").strip().lower()
    if not NODE_RE.match(nid):
        raise HTTPException(status_code=422, detail="bad_node_id")
    return nid


# ---------------------------------------------------------------------------------- /me ----
@router.get("/me", response_model=MeInfo, summary="Кой съм: токен, обхвати, версия")
async def me(request: Request, p: ExtPrincipal = needs(None)):
    return MeInfo(api="meshgate-ext", version=EXT_VERSION, token=p.name, scopes=expand(p.scopes),
                  ws={"path": "/v1/ext/ws", "auth": "first_message", "needs": "events:subscribe",
                      "channels": [c for c, need in CHANNELS.items() if p.can(need)]})


@router.get("/capabilities", summary="Какво умее инстанцията: модули, режим на изхода, версии на договорите")
async def capabilities_ep(request: Request, p: ExtPrincipal = needs(None)):
    from ..config import settings as _settings
    return {"data": caps.build(request.app.state, _settings().meshgate_instance, request.app.version)}


# -------------------------------------------------------------------------------- nodes ----
@router.get("/nodes", response_model=NodePage, summary="Възли (инкрементално, ?since=)")
async def nodes(request: Request, since: str | None = Query(None, description="ISO-8601; връща възли, променени ≥ since"),
                cursor: str | None = Query(None, description="next_cursor от предишна страница"),
                limit: int = Query(200, ge=1, le=1000), p: ExtPrincipal = needs("read:nodes")):
    pool = request.app.state.pool
    sdt = parse_since(since)
    args: list = []
    where = ["TRUE"]
    ts_expr = "greatest(last_heard, updated_at)"
    if sdt:
        args.append(sdt)
        where.append(f"{ts_expr} >= ${len(args)}")
    if cursor:
        cdt, cid = decode_cursor(cursor)
        args.append(cdt)
        if cid:
            args.append(cid)
            where.append(f"({ts_expr}, node_id) > (${len(args) - 1}, ${len(args)})")
        else:
            where.append(f"{ts_expr} > ${len(args)}")
    args.append(limit)
    rows = await pool.fetch(
        f"SELECT *, {ts_expr} AS _ts FROM node_registry WHERE {' AND '.join(where)}"
        f" ORDER BY _ts, node_id LIMIT ${len(args)}", *args)
    ids = [r["node_id"] for r in rows]
    attrs: dict[str, list[dict]] = {}
    if ids:
        for o in await pool.fetch(
                "SELECT node_id, attr, value, source, confidence, gateway_id, bridge_id, zone, ts"
                " FROM node_attr_obs WHERE node_id = ANY($1::text[])", ids):
            attrs.setdefault(o["node_id"], []).append({**dict(o), "value": _j(o["value"])})
    out = []
    for r in rows:
        d = dict(r)
        d["last_position"] = _j(d.get("last_position"))
        e = resolve_entry(r["node_id"], d)
        cur = merge_current(attrs.get(r["node_id"], []))
        out.append(NodeItem(
            id=r["node_id"], num=int(r["node_id"][1:], 16), status=r["status"],
            name=NodeName(title=e["title"], badge=e["badge"], long_name=e["long_name"], short_name=e["short_name"],
                          alias=e["alias"], quality=e["quality"]),
            hw_model=r["hw_model"], role=r["role"], firmware=r["firmware"], position=d["last_position"],
            pubkey_fingerprint=r["pubkey_fp"], pubkey_changed=bool(r["pubkey_changed_at"]),
            first_seen=_iso(r["first_seen"]), last_heard=_iso(r["last_heard"]), updated_at=_iso(r["_ts"]),
            attrs={a: NodeAttr(value=v["value"], source=v["source"], confidence=round(float(v["confidence"]), 3),
                               ts=_iso(v["ts"]), gateway_id=v["gateway_id"],
                               bridge_id=str(v["bridge_id"]) if v["bridge_id"] else None, zone=v["zone"])
                   for a, v in cur.items()}))
    last = rows[-1] if rows else None
    return NodePage(data=out,
                    next_cursor=encode_cursor(last["_ts"], last["node_id"]) if last and len(rows) == limit else None,
                    next_since=_iso(last["_ts"]) if last else (_iso(sdt) if sdt else None))


@router.get("/names", summary="Общи имена на нодове (nm.entity.v1): име, кратко име, цветови слот; на партиди")
async def names_ep(request: Request, since: str | None = Query(None, description="ISO-8601; ≥ since"),
                   cursor: str | None = Query(None, description="next_cursor от предишна страница"),
                   limit: int = Query(500, ge=1, le=2000), p: ExtPrincipal = needs("read:names")):
    pool = request.app.state.pool
    sdt = parse_since(since)
    args: list = []
    where = ["TRUE"]
    ts_expr = "greatest(last_heard, updated_at)"
    if sdt:
        args.append(sdt)
        where.append(f"{ts_expr} >= ${len(args)}")
    if cursor:
        cdt, cid = decode_cursor(cursor)
        args.append(cdt)
        if cid:
            args.append(cid)
            where.append(f"({ts_expr}, node_id) > (${len(args) - 1}, ${len(args)})")
        else:
            where.append(f"{ts_expr} > ${len(args)}")
    args.append(limit)
    rows = await pool.fetch(
        f"SELECT *, {ts_expr} AS _ts FROM node_registry WHERE {' AND '.join(where)} ORDER BY _ts, node_id LIMIT ${len(args)}", *args)
    out = []
    for r in rows:
        e = resolve_entry(r["node_id"], dict(r))
        out.append({"schema": "nm.entity.v1", "kind": "node", "id": r["node_id"], "name": e["title"],
                    "short_name": e["badge"], "alias": e["alias"], "quality": e["quality"],
                    "known": e["badge"] != "?", "status": "known" if e["badge"] != "?" else "?",
                    "color_slot": color_slot("node", r["node_id"]), "updated_at": _iso(r["_ts"])})
    last = rows[-1] if rows else None
    return {"data": out,
            "next_cursor": encode_cursor(last["_ts"], last["node_id"]) if last and len(rows) == limit else None,
            "next_since": _iso(last["_ts"]) if last else (_iso(sdt) if sdt else None)}



class ExtAliasIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    node_id: str = Field(..., description="!xxxxxxxx")
    alias: str | None = Field(None, description="локален прякор; празно/null го изтрива")


@router.put("/names", summary="Локален прякор на нод от външно приложение (write:names). Никога не отива в mesh.")
async def names_put(body: ExtAliasIn, request: Request, p: ExtPrincipal = needs("write:names")):
    """Е1 т.7 (остатък от прегледа): MeshControl и другите от комплекта задават прякор, който MeshGate
    показва навсякъде. Същото като ръчния прякор в картата на възела — само локално, с одит."""
    from ..names import normalize_name, truncate_graphemes
    from .nodes import ALIAS_MAX_BYTES
    nid = (body.node_id or "").strip().lower()
    if not re.fullmatch(r"![0-9a-f]{8}", nid):
        raise HTTPException(422, "validation_failed: node_id е !xxxxxxxx")
    alias, _dirty = normalize_name(body.alias)
    if alias is not None:
        alias = truncate_graphemes(alias, ALIAS_MAX_BYTES)
    pool = request.app.state.pool
    await pool.execute(
        "INSERT INTO node_registry (node_id, alias) VALUES ($1, $2)"
        " ON CONFLICT (node_id) DO UPDATE SET alias = EXCLUDED.alias, updated_at = now()", nid, alias)
    await audit(pool, _operator(p), "ext.node.alias", "node", nid, {"alias": alias})
    names = getattr(request.app.state, "names", None)
    if names is not None:
        names.invalidate()
    return {"data": {"node": nid, "alias": alias}}

@router.get("/nodes/{node_id}/paths", summary="От кои гейтове/мостове/зони чуваме възела",
            responses={422: {"description": "bad_node_id"}})
async def node_paths(node_id: str, request: Request, hours: int = Query(24, ge=1, le=720),
                     p: ExtPrincipal = needs("read:nodes")):
    nid = _node_id(node_id)
    return {"data": await enrichment_routes.build_paths(request.app.state.pool, nid, hours, request.app.state.names)}


@router.get("/nodes/{node_id}/profile", summary="Профил на възел: име, регистър, откъде го чуваме (№16)",
            responses={422: {"description": "bad_node_id"}, 404: {"description": "not_found"}})
async def node_profile(node_id: str, request: Request, hours: int = Query(24, ge=1, le=720),
                       p: ExtPrincipal = needs("read:nodes")):
    nid = _node_id(node_id)
    pool = request.app.state.pool
    r = await pool.fetchrow("SELECT * FROM node_registry WHERE node_id = $1", nid)
    if r is None:
        raise HTTPException(status_code=404, detail="not_found")
    e = resolve_entry(nid, dict(r))
    return {"data": {
        "entity": {"schema": "nm.entity.v1", "kind": "node", "id": nid, "name": e["title"], "short_name": e["badge"],
                   "alias": e["alias"], "quality": e["quality"], "known": e["badge"] != "?",
                   "color_slot": color_slot("node", nid)},
        "registry": {"status": r["status"], "hw_model": r["hw_model"], "role": r["role"], "firmware": r["firmware"],
                     "first_seen": _iso(r["first_seen"]), "last_heard": _iso(r["last_heard"]),
                     "pubkey_changed": bool(r["pubkey_changed_at"])},
        "paths": await enrichment_routes.build_paths(pool, nid, hours, request.app.state.names)}}


# ---------------------------------------------------------------------------------- gateways ----
@router.get("/gateways", response_model=GatewayList, summary="Гейтове: доверие/зона, имена, броячи")
async def gateways(request: Request, hours: int = Query(24, ge=1, le=720), p: ExtPrincipal = needs("read:gateways")):
    pool, names = request.app.state.pool, request.app.state.names
    rows = await pool.fetch(
        "SELECT g.gateway_id, g.kind, g.trust, g.first_seen, g.last_heard,"
        " r.status AS node_status,"
        " (SELECT jsonb_agg(jsonb_build_object('channel', c.channel, 'packets', c.packets, 'last_ts', c.last_ts)"
        "   ORDER BY c.packets DESC) FROM gateway_channels c WHERE c.gateway_id = g.gateway_id"
        "    AND c.last_ts > now() - make_interval(hours => $1)) AS channels,"
        " (SELECT sum(c.packets) FROM gateway_channels c WHERE c.gateway_id = g.gateway_id"
        "    AND c.last_ts > now() - make_interval(hours => $1)) AS packets"
        " FROM gateways g LEFT JOIN node_registry r ON r.node_id = lower(g.gateway_id)"
        " WHERE g.last_heard > now() - make_interval(hours => $1)"
        " ORDER BY packets DESC NULLS LAST, g.gateway_id LIMIT 1000", hours)
    cnt = {r["gateway_id"]: r for r in await pool.fetch(
        "SELECT gateway_id, sum(packets) AS packets, sum(unique_pkts) AS unique_pkts,"
        " sum(first_wins) AS first_wins, sum(dup_copies) AS dup_copies FROM gw_bridge_1h"
        " WHERE hour > now() - make_interval(hours => $1) GROUP BY gateway_id", hours)}
    out = []
    for r in rows:
        i = await names.info(r["gateway_id"])
        c = cnt.get(r["gateway_id"])
        chans = _j(r["channels"]) or []
        out.append(GatewayItem(
            gateway_id=r["gateway_id"],
            name=(i["short_name"] or i["long_name"]), long_name=i["long_name"], kind=r["kind"], trust=r["trust"],
            zone="own" if r["trust"] == "trusted" else "external",
            node_status=r["node_status"] or "unknown", packets=int(r["packets"] or 0),
            channels=[GatewayChannel(channel=x["channel"], packets=int(x["packets"]), last_ts=_iso(x.get("last_ts"))) for x in chans],
            counters=GatewayCounters(packets=int(c["packets"] or 0), unique_pkts=int(c["unique_pkts"] or 0),
                                     first_wins=int(c["first_wins"] or 0), dup_copies=int(c["dup_copies"] or 0)) if c else GatewayCounters(),
            first_seen=_iso(r["first_seen"]), last_heard=_iso(r["last_heard"])))
    return GatewayList(data=out, hours=hours)


# ----------------------------------------------------------------------------------- bridges ----
@router.get("/bridges", response_model=BridgeList, summary="Мостове: здраве и обобщени броячи на защитите (без адреси/пароли)")
async def bridges(request: Request, p: ExtPrincipal = needs("read:bridges")):
    from ..bridge.guards import GUARD_NAMES
    pool, engine = request.app.state.pool, request.app.state.bridge
    rows = await pool.fetch("SELECT id, name, enabled, direction, role, region_filter FROM bridge_configs ORDER BY created_at")
    state = {b["id"]: b for b in engine.summary()}
    cfg: dict[str, dict] = {}
    for g in await pool.fetch("SELECT bridge_id, guard, enabled, mode FROM bridge_guards"):
        cfg.setdefault(str(g["bridge_id"]), {})[g["guard"]] = g
    now = time.time()
    out = []
    for r in rows:
        bid = str(r["id"])
        st = engine.stats.get(bid)
        snap = st.snapshot(GUARD_NAMES, now) if st is not None else None
        guards = {}
        for gname, g in (cfg.get(bid) or {}).items():
            h24 = {k: int(v) for k, v in (snap["guards"].get(gname, {}).get("h24", {}) if snap else {}).items()}
            guards[gname] = GuardSummary(enabled=g["enabled"], mode=g["mode"], h24=h24)
        s = state.get(bid, {})
        out.append(BridgeItem(
            id=bid, name=r["name"], enabled=r["enabled"], direction=r["direction"], role=r["role"],
            region_filter=r["region_filter"], health=s.get("health"),
            counters={k: int(v) for k, v in (s.get("counters") or {}).items() if isinstance(v, (int, float))},
            totals={w: {k: int(v) for k, v in t.items()} for w, t in (snap["totals"] if snap else {}).items()},
            guards=guards))
    return BridgeList(data=out)


# ----------------------------------------------------------------------------------- packets ----
@router.get("/packets", response_model=PacketPage, summary="Mesh пакети (mg.packet.v1), курсорно страниране към по-старите")
async def packets(request: Request,
                  before: str | None = Query(None, description="курсор (next_cursor) или ISO-8601 време"),
                  limit: int = Query(100, ge=1, le=500),
                  from_: str | None = Query(None, alias="from", description="само от този подател (!hex)"),
                  channel: str | None = None, portnum: int | None = None,
                  gateway: str | None = Query(None, description="само чути през този гейт (!hex)"),
                  p: ExtPrincipal = needs("read:packets")):
    pool = request.app.state.pool
    where = ["from_node IS NOT NULL", "mesh_packet_id IS NOT NULL"]
    args: list = []
    if before:
        cdt, cid = decode_cursor(before)
        args.append(cdt)
        if cid:
            try:
                uuid.UUID(cid)
            except ValueError:
                raise HTTPException(status_code=422, detail="invalid_cursor")
            args.append(cid)
            where.append(f"(ts, id) < (${len(args) - 1}, ${len(args)}::uuid)")
        else:
            where.append(f"ts < ${len(args)}")
    if from_:
        args.append(_node_id(from_))
        where.append(f"from_node = ${len(args)}")
    if channel:
        args.append(channel)
        where.append(f"channel = ${len(args)}")
    if portnum is not None:
        args.append(portnum)
        where.append(f"portnum = ${len(args)}")
    if gateway:
        args.append(gateway.strip().lower())
        where.append(f"gateway_node = ${len(args)}")
    args.append(limit)
    rows = await pool.fetch(
        "SELECT id, ts, from_node, mesh_packet_id, gateway_node, channel, portnum, hop_start, hop_limit,"
        " via_mqtt, payload_size, origin, bridge_id, zone FROM packets"
        f" WHERE {' AND '.join(where)} ORDER BY ts DESC, id DESC LIMIT ${len(args)}", *args)
    heard: dict[tuple, int] = {}
    if rows:
        froms = sorted({int(r["from_node"][1:], 16) for r in rows})
        pids = sorted({int(r["mesh_packet_id"]) for r in rows})
        lo = min(r["ts"] for r in rows)
        for h in await pool.fetch(
                "SELECT mesh_from, packet_id, count(DISTINCT gateway_id) AS n FROM packet_obs"
                " WHERE day >= (($1::timestamptz - interval '1 day') AT TIME ZONE 'UTC')::date"
                " AND mesh_from = ANY($2::bigint[]) AND packet_id = ANY($3::bigint[]) GROUP BY 1, 2", lo, froms, pids):
            heard[(h["mesh_from"], h["packet_id"])] = int(h["n"])
    data = []
    for r in rows:
        n = heard.get((int(r["from_node"][1:], 16), int(r["mesh_packet_id"])), 0)
        data.append(packet_event(
            from_node=r["from_node"], packet_id=r["mesh_packet_id"], ts=iso(r["ts"]), channel=r["channel"],
            portnum=r["portnum"], hop_start=r["hop_start"], hop_limit=r["hop_limit"], via_mqtt=r["via_mqtt"],
            size=r["payload_size"], origin=r["origin"], zone=r["zone"], gateway_id=r["gateway_node"],
            heard_by_count=max(n, 1), bridge_id=str(r["bridge_id"]) if r["bridge_id"] else None))
    nxt = encode_cursor(rows[-1]["ts"], rows[-1]["id"]) if rows and len(rows) == limit else None
    return {"data": data, "next_cursor": nxt}


@router.get("/packets/{from_node}/{packet_id}/heard", summary="Кой гейт през кой мост е чул пакета (по ключ from+id)",
            responses={422: {"description": "bad_node_id"}})
async def packet_heard(from_node: str, packet_id: int, request: Request, p: ExtPrincipal = needs("read:packets")):
    nid = _node_id(from_node)
    res = await packets_routes.packet_heard(request, packet_id, from_=nid, user=_viewer(p))
    res["data"]["key"] = {"from": nid, "packet_id": packet_id}
    return res


# -------------------------------------------------------------------------------- analytics ----
@router.get("/anomalies", summary="Аномалии (active | open | ack | resolved | all)")
async def anomalies(request: Request, status: str | None = None, kind: str | None = None,
                    limit: int = Query(100, ge=1, le=500), p: ExtPrincipal = needs("read:analytics")):
    return await analytics_routes.anomalies(request, status, kind, limit, user=_viewer(p))


@router.post("/anomalies/{anomaly_id}/ack", summary="Потвърждава аномалия (ack) — обхват write:anomalies (№16)",
             responses={404: {"description": "anomaly_not_found"}, 409: {"description": "already_ack | already_resolved"}})
async def anomaly_ack(anomaly_id: int, request: Request, p: ExtPrincipal = needs("write:anomalies")):
    return await analytics_routes._transition(request, anomaly_id, "ack", _operator(p))


@router.get("/critical", summary="Критични събития (active | open | resolved | all) — обхват read:critical (№16)")
async def critical_events(request: Request, status: str = "active", kind: str | None = None,
                          hours: int = Query(168, ge=1, le=720), limit: int = Query(100, ge=1, le=500),
                          offset: int = Query(0, ge=0), p: ExtPrincipal = needs("read:critical")):
    from . import critical as critical_routes
    return await critical_routes.list_critical_events(request, status, kind, hours, limit, offset, user=_viewer(p))


@router.get("/timeline", summary="Времева линия: час по час гейтове, защити, зони, маркери на промени и дупки (№16)")
async def timeline_ep(request: Request, hours: int = Query(24, ge=1, le=72), p: ExtPrincipal = needs("read:analytics")):
    from . import timeline as timeline_routes
    return await timeline_routes.timeline(request, hours, user=_viewer(p))


@router.get("/bridges/{bridge_id}/counters", summary="Броячи на защитите на моста по минути (№16)",
            responses={404: {"description": "not_found"}, 422: {"description": "bad hours/guard"}})
async def bridge_counters(bridge_id: str, request: Request, hours: int = Query(1, ge=1, le=720),
                          guard: str | None = None, p: ExtPrincipal = needs("read:bridges")):
    return await bridges_routes.get_counters(bridge_id, request, hours, guard, user=_viewer(p))


@router.get("/analytics/{metric}", summary="Метрика на анализатора (summary, traffic, dup_ratio, …)",
            responses={404: {"description": "unknown_metric"}})
async def analytics_metric(metric: str, request: Request, hours: int = Query(24, ge=1, le=720),
                           gateway: str | None = None, bridge: str | None = None, channel: str | None = None,
                           zone: str | None = None, by: str | None = None,
                           p: ExtPrincipal = needs("read:analytics")):
    if metric == "summary":
        return await analytics_routes.summary(request, hours, user=_viewer(p))
    return await analytics_routes.metric(metric, request, hours, gateway, bridge, channel, zone, by, user=_viewer(p))


@router.get("/zones/flows", summary="Потоци между зоните (allow/deny/monitor)")
async def zone_flows(request: Request, hours: int = Query(24, ge=1, le=720), p: ExtPrincipal = needs("read:zones")):
    return await zones_routes.flows(request, hours, user=_viewer(p))


# ------------------------------------------------------------------------------------ filters ----
@router.post("/filters/from-context", summary="Чернова на филтър от контекста на реда (изключена, с preview)")
async def filters_from_context(body: FiltersFromContextIn, request: Request, p: ExtPrincipal = needs("write:filters")):
    res = await filters_routes.from_context(
        filters_routes.FromContextIn(context=body.context, action=body.action, params=body.params, name=body.name),
        request, user=_operator(p))
    await audit(request.app.state.pool, _operator(p), "ext.filter.from_context", "filter_rule",
                res["data"]["rule"]["id"], {"token": p.name})
    return res


@router.post("/filters/{rule_id}/activate", summary="Пуска СВОЯ чернова като dry_run (enforce — само от админ в MeshGate)",
             responses={403: {"description": "enforce не е разрешен през /v1/ext"}, 404: {"description": "не е твоя чернова"}})
async def filters_activate(rule_id: str, body: FilterActivateIn, request: Request, p: ExtPrincipal = needs("write:filters")):
    if body.mode != "dry_run":
        raise HTTPException(status_code=403, detail="forbidden: през /v1/ext се пуска само dry_run; enforce — от администратор в MeshGate")
    pool = request.app.state.pool
    try:
        uuid.UUID(rule_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="not_found")
    owner = await pool.fetchval("SELECT created_by FROM filter_rules WHERE id = $1::uuid", rule_id)
    if owner != p.actor:
        raise HTTPException(status_code=404, detail="not_found")          # само собствените чернови на токена
    return await filters_routes.activate_filter(
        rule_id, filters_routes.ActivateIn(mode="dry_run", ttl_hours=body.ttl_hours), request, user=_operator(p))


# ------------------------------------------------------------------------------------ notify ----
@router.post("/notify", summary="Известие от друг продукт през каналите на Гейта — обхват write:notify",
             responses={404: {"description": "channel_not_found"}, 422: {"description": "лош channel/kind/severity/link"},
                        429: {"description": "rate_limited"}, 502: {"description": "нито един канал не доставя; data.results казва защо"}})
async def notify_send(body: NotifyIn, request: Request, p: ExtPrincipal = needs("write:notify")):
    from fastapi.responses import JSONResponse
    from ..ext import notify_send as ns
    notify = getattr(request.app.state, "notify", None)
    if notify is None:
        raise HTTPException(status_code=503, detail="notify_unavailable")
    try:
        res = await ns.send(request.app.state.pool, notify, channel=body.channel, kind=body.kind, title=body.title,
                            text=body.text, severity=body.severity, link=body.link, token_name=p.name)
    except ns.NotifyError as e:
        raise HTTPException(status_code=e.status, detail=e.code)
    await audit(request.app.state.pool, _operator(p), "ext.notify.send", "notification", None,
                {"token": p.name, "delivered": res["delivered"], "failed": res["failed"],
                 "channels": [r["channel"] for r in res["results"]], "severity": body.severity})
    if not res["ok"]:
        first = next((r["error"] for r in res["results"] if r["error"]), "не е доставено")
        return JSONResponse(status_code=502, content={"error": {"code": "delivery_failed", "message": first}, "data": res})
    return {"data": res}


# ------------------------------------------------------------------------------------ OpenAPI ----
@router.get("/openapi.json", include_in_schema=False)
async def openapi_json(request: Request):
    from ..ext.openapi import ext_openapi
    return ext_openapi(request.app)


# ----------------------------------------------------------------------------------------- WS ----
async def _ws_error(ws: WebSocket, code: int, error: str) -> None:
    try:
        await ws.send_json({"type": "error", "error": error})
        await ws.close(code=code)
    except Exception:
        pass


@router.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    """Автентикацията е ПЪРВОТО съобщение `{"auth":"<token>"}` до 5 s (никога в URL).
    После: `{"sub":["packet","anomaly"]}` добавя канали, `{"unsub":[…]}` маха, `{"ping":1}` → `{"type":"pong"}`."""
    await ws.accept()
    hub = ws.app.state.ext_hub
    try:
        msg = await asyncio.wait_for(ws.receive(), WS_AUTH_TIMEOUT_S)
    except asyncio.TimeoutError:
        await _ws_error(ws, 4408, "auth_timeout")
        return
    if msg.get("type") == "websocket.disconnect":
        return
    raw = msg.get("text")
    try:
        first = json.loads(raw) if raw and len(raw) <= WS_MAX_MSG else None
    except ValueError:
        first = None
    token = first.get("auth") if isinstance(first, dict) else None
    if not isinstance(token, str):
        await _ws_error(ws, 4400, "first_message_must_be_auth")
        return
    principal = await authenticate(ws.app.state.pool, token, client_ip(ws))
    if principal is None:
        hub.counters["auth_failed"] += 1
        await _ws_error(ws, 4401, "unauthorized")
        return
    if not principal.can("events:subscribe"):
        await _ws_error(ws, 4403, "forbidden: липсва обхват events:subscribe")
        return
    if len(hub.clients) >= WS_MAX_CLIENTS:
        await _ws_error(ws, 4429, "too_many_clients")
        return
    client = ExtClient(principal)
    hub.add(client)
    try:
        await ws.send_json({"type": "ready", "version": EXT_VERSION, "token": principal.name,
                            "scopes": expand(principal.scopes),
                            "channels": [c for c in CHANNELS if hub.can_subscribe(client, c)]})
    except BaseException as exc:         # №23: клиентът се е разкачил веднага (или отмяна) — не остава в hub-а
        hub.remove(client)
        if not isinstance(exc, Exception):
            raise
        return

    async def reader():
        while True:
            m = await ws.receive()
            if m.get("type") == "websocket.disconnect":
                return
            txt = m.get("text")
            if txt is None:
                continue
            if len(txt) > WS_MAX_MSG:
                await ws.close(code=1009)
                return
            try:
                d = json.loads(txt)
            except ValueError:
                await ws.send_json({"type": "error", "error": "bad_json"})
                continue
            if not isinstance(d, dict):
                await ws.send_json({"type": "error", "error": "bad_message"})
                continue
            if "ping" in d:
                await ws.send_json({"type": "pong"})
            for key in ("sub", "unsub"):
                if key not in d:
                    continue
                chans = d[key]
                if not isinstance(chans, list) or len(chans) > 16 or not all(isinstance(c, str) for c in chans):
                    await ws.send_json({"type": "error", "error": f"{key}_must_be_list_of_channels"})
                    continue
                for c in chans:
                    if c not in CHANNELS:
                        await ws.send_json({"type": "error", "error": "unknown_channel", "channel": c})
                    elif key == "unsub":
                        client.subs.discard(c)
                    elif not hub.can_subscribe(client, c):
                        await ws.send_json({"type": "error", "error": "forbidden_channel", "channel": c, "need": CHANNELS[c]})
                    else:
                        client.subs.add(c)
                await ws.send_json({"type": "subscribed", "channels": sorted(client.subs)})

    async def writer():
        while True:
            try:
                await asyncio.wait_for(client.wake.wait(), WS_HEARTBEAT_S)
            except asyncio.TimeoutError:
                await ws.send_json({"type": "ping", "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
                continue
            lag = client.take_lag()
            items = client.drain()
            if lag:
                await ws.send_json({"type": "lag", "dropped": lag, "dropped_total": client.dropped_total})
            for it in items:
                await ws.send_json(it)
                client.sent += 1

    async def guard():
        # токенът може да бъде изтрит, да изтече или човекът да бъде спрян, докато връзката стои отворена
        while True:
            await asyncio.sleep(WS_RECHECK_S)
            try:
                ok = await authenticate(ws.app.state.pool, token, client_ip(ws))
            except Exception:                # базата я няма за малко — не е причина за разкачане
                continue
            if ok is None:
                await _ws_error(ws, 4401, "unauthorized")
                return

    tasks = [asyncio.create_task(reader()), asyncio.create_task(writer()), asyncio.create_task(guard())]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    except WebSocketDisconnect:
        pass
    finally:
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        hub.remove(client)
