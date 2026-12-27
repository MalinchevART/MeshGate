"""Етап 1 API: точки на връзка — гейтове, локални и външни мостове в един списък.

GET   /v1/endpoints          списък с доверие, акаунт, зона, трафик за 24 ч
GET   /v1/endpoints/{id}     картата на точката
PATCH /v1/endpoints/{id}     смяна на нивото на доверие (1..7) / бележка;
                             trust_level = null → обратно към предложението на системата
"""
from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
import json

from pydantic import BaseModel

from ..endpoints.local_bridge import PRODUCTS
from ..endpoints.model import LEVELS, ZONE_BAND, account_of, is_live, state_of, valid_level, zone_of
from ..endpoints.sync import apply_factory, behind_sql, sync_endpoints, sync_if_stale
from ..security import CurrentUser, audit, require_perm

router = APIRouter(prefix="/v1/endpoints", tags=["endpoints"])

LIST_SQL = """
SELECT e.id, e.kind, e.ref_id, e.name, e.trust_level, e.trust_default, e.trust_set_by,
       e.trust_set_at, e.notes, e.created_at, e.credential_id, e.factory_off, c.username AS cred_user,
       g.trust AS gw_trust, g.quarantine_state, g.first_seen, g.last_heard,
       e.read_all, r.long_name, r.short_name, b.owner AS b_owner, s.owner AS s_owner,
       coalesce(g.owner, (SELECT x.owner FROM mqtt_credentials x WHERE x.id = g.credential_id OR (g.credential_id IS NULL AND x.username = g.last_user AND x.kind = 'client')
                 ORDER BY (x.id = g.credential_id) DESC NULLS LAST LIMIT 1)) AS g_owner,
       b.name AS bridge_name, b.role AS bridge_role, b.direction AS bridge_direction,
       b.enabled AS bridge_enabled, b.health AS bridge_health,
       s.product, s.instance, s.write_channels, s.read_channels, s.acl_error, s.acl_applied_at
  FROM endpoints e
  LEFT JOIN mqtt_credentials c ON c.id = e.credential_id
  LEFT JOIN gateways g ON e.kind = 'gateway' AND g.gateway_id = e.ref_id
  LEFT JOIN node_registry r ON e.kind = 'gateway' AND r.node_id = lower(e.ref_id)
  LEFT JOIN bridge_configs b ON e.kind = 'remote_bridge' AND b.id::text = e.ref_id
  LEFT JOIN mqtt_credentials s ON e.kind = 'local_bridge' AND s.id::text = e.ref_id
"""

TRAFFIC_GW_SQL = (
    "SELECT gateway_id AS k, sum(packets)::bigint AS n, max(hour) AS last FROM gw_bridge_1h"
    " WHERE hour > now() - interval '24 hours' GROUP BY gateway_id")
TRAFFIC_BR_SQL = (
    "SELECT bridge_id::text AS k, sum(packets)::bigint AS n, max(hour) AS last FROM gw_bridge_1h"
    " WHERE bridge_id IS NOT NULL AND hour > now() - interval '24 hours' GROUP BY bridge_id")
# последният пакет през всеки мост — точно време (за „Последно“), прозорец 24 ч по индекса на first_ts
LAST_BR_SQL = (
    "SELECT bridge_id::text AS k, max(last_ts) AS last FROM packet_obs"
    " WHERE bridge_id IS NOT NULL AND first_ts > now() - interval '24 hours' AND day >= (now() - interval '24 hours')::date"
    " GROUP BY bridge_id")
CHANNELS_GW_SQL = (
    "SELECT gateway_id AS k, count(*)::int AS n FROM gateway_channels"
    " WHERE last_ts > now() - interval '24 hours' GROUP BY gateway_id")


async def _connected_users(request: Request) -> set[str] | None:
    """MQTT потребителите, свързани сега (EMQX). None = брокерът не отговаря."""
    adapter = getattr(request.app.state, "adapter", None)
    if adapter is None:
        return None
    try:
        clients = await asyncio.wait_for(adapter.clients(limit=1000), timeout=2.0)
    except Exception:          # noqa: BLE001 — показваме „неизвестно“, не грешка
        return None
    return {c.get("username") for c in clients if c.get("connected", True) and c.get("username")}


# Е1: радиата зад локален мост (собствения MeshControl) — показват се в картата на моста, не като точки
RADIOS_SQL = (
    "SELECT g.via_suite::text AS cid, g.gateway_id, r.long_name, r.short_name, g.last_heard"
    "  FROM gateways g LEFT JOIN node_registry r ON r.node_id = lower(g.gateway_id)"
    " WHERE g.kind = 'mqtt' AND {behind}"
    " ORDER BY coalesce(r.long_name, r.short_name, g.gateway_id)"
)


async def radios_by_suite(pool) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for r in await pool.fetch(RADIOS_SQL.format(behind=behind_sql())):
        out.setdefault(r["cid"], []).append({
            "id": r["gateway_id"], "name": r["long_name"] or r["short_name"], "short_name": r["short_name"],
            "last_heard": r["last_heard"].isoformat() if r["last_heard"] else None})
    return out


def _view(r, *, traffic: dict, channels: dict, connected: set[str] | None,
          bridge_state: dict, now: datetime) -> dict:
    kind, ref = r["kind"], r["ref_id"]
    t = traffic.get((kind, ref)) or {}
    if kind == "gateway":
        name, short = r["long_name"] or r["short_name"], r["short_name"]
        last_seen = r["last_heard"]
    elif kind == "remote_bridge":
        name, short = r["bridge_name"] or r["name"], None
        last_seen = t.get("last_pkt")      # не max(hour) — той е началото на часа
    else:
        # етап 4: локален мост = продукт + име на копието („MeshControl · шкаф“)
        prod = PRODUCTS.get((r["product"] or "").lower(), r["product"] or r["name"])
        name = f"{prod} · {r['instance']}" if r["instance"] else prod
        short = None
        last_seen = None
    cred_user = r["cred_user"]
    # състояние: live | idle | silent | unknown (еднакви думи на BG и EN)
    if kind == "local_bridge":
        state = "unknown" if connected is None else ("live" if cred_user in connected else "silent")
    elif kind == "remote_bridge":
        st = bridge_state.get(ref, {})
        healthy = r["bridge_enabled"] and (st.get("health") or r["bridge_health"]) in ("ok", "up")
        state = "silent" if not healthy else ("live" if is_live(last_seen, now) else "idle")
    else:
        state = state_of(last_seen, now)
    live = None if state == "unknown" else state == "live"
    return {
        "id": str(r["id"]),
        "kind": kind,
        "ref_id": ref,
        "name": name,                       # истинското име; None → интерфейсът показва ref_id
        "short_name": short,
        "trust_level": r["trust_level"],
        "trust_default": r["trust_default"],
        "trust_label": LEVELS.get(r["trust_level"]),
        "trust_band": ZONE_BAND.get(r["trust_level"]),
        "trust_custom": r["trust_set_by"] is not None,
        "trust_set_by": r["trust_set_by"],
        "trust_set_at": r["trust_set_at"].isoformat() if r["trust_set_at"] else None,
        "trust_active": True,               # етап 3: нивото носи фабричните филтри на зоната
        "factory_off": r["factory_off"],
        "account": account_of(r["credential_id"]),
        "credential": cred_user,
        "zone": zone_of(kind, ref, gateway_trust=r["gw_trust"], quarantine_state=r["quarantine_state"]),
        "quarantine": r["quarantine_state"] if kind == "gateway" else None,
        "role": r["bridge_role"],
        "direction": r["bridge_direction"],
        "enabled": r["bridge_enabled"] if kind == "remote_bridge" else None,
        "product": r["product"],
        "live": live,
        "state": state,
        "last_seen": last_seen.isoformat() if last_seen else None,
        "packets_24h": int(t.get("n") or 0) if kind != "local_bridge" else None,
        "channels_24h": channels.get(ref) if kind == "gateway" else None,
        "notes": r["notes"],
        "created_at": r["created_at"].isoformat(),
        **(_lb_account(r) if kind == "local_bridge" else {}),
    }


def _jl(v):
    if v is None:
        return None
    return json.loads(v) if isinstance(v, str) else list(v)


def _lb_account(r) -> dict:
    """Етап 4: правата на личния акаунт — какво пише и какво чете."""
    return {"instance": r["instance"],
            "write_channels": _jl(r["write_channels"]) or [],
            "read_channels": _jl(r["read_channels"]),          # None = всички канали
            "acl_ok": r["acl_error"] is None and (r["acl_applied_at"] is not None or r["instance"] is None),
            "acl_error": r["acl_error"],
            "personal": r["instance"] is not None}


async def _load(request: Request, where: str = "", *args) -> list[dict]:
    pool = request.app.state.pool
    rows = await pool.fetch(LIST_SQL + where, *args)
    traffic: dict = {}
    for r in await pool.fetch(TRAFFIC_GW_SQL):
        traffic[("gateway", r["k"])] = dict(r)
    for r in await pool.fetch(TRAFFIC_BR_SQL):
        traffic[("remote_bridge", r["k"])] = dict(r)
    for r in await pool.fetch(LAST_BR_SQL):
        traffic.setdefault(("remote_bridge", r["k"]), {})["last_pkt"] = r["last"]
    channels = {r["k"]: r["n"] for r in await pool.fetch(CHANNELS_GW_SQL)}
    connected = await _connected_users(request) if any(r["kind"] == "local_bridge" for r in rows) else set()
    bridge = getattr(request.app.state, "bridge", None)
    bridge_state = {b["id"]: b for b in bridge.summary()} if bridge is not None else {}
    now = datetime.now(timezone.utc)
    bars = await filter_bars(pool)
    radios = await radios_by_suite(pool) if any(r["kind"] == "local_bridge" for r in rows) else {}
    return [{**_view(r, traffic=traffic, channels=channels, connected=connected,
                  bridge_state=bridge_state, now=now),
             "read_all": r["read_all"], "owner": {"gateway": r["g_owner"], "remote_bridge": r["b_owner"], "local_bridge": r["s_owner"]}.get(r["kind"]),
             "filters": bars.get(str(r["id"]), {"in": 0, "out": 0, "off": 0, "watch": 0}),
             **({"radios": radios.get(r["ref_id"], [])} if r["kind"] == "local_bridge" else {})}
            for r in rows]


ORDER = {"local_bridge": 0, "gateway": 1, "remote_bridge": 2, "iot": 3}


@router.get("")
async def list_endpoints(request: Request, user: CurrentUser = Depends(require_perm("zones", "view"))):
    await sync_if_stale(request.app.state.pool)
    items = await _load(request)
    items.sort(key=lambda x: (x["trust_level"], ORDER.get(x["kind"], 9), -(x["packets_24h"] or 0),
                              (x["name"] or x["ref_id"]).lower()))
    summary = {
        "total": len(items),
        "by_kind": {k: sum(1 for x in items if x["kind"] == k) for k in ORDER},
        "by_level": {str(lv): sum(1 for x in items if x["trust_level"] == lv) for lv in range(1, 8)},
        "own_account": sum(1 for x in items if x["account"] == "own"),
        "live": sum(1 for x in items if x["live"]),
    }
    return {"data": {"summary": summary, "levels": LEVELS, "endpoints": items}}


def _uuid(endpoint_id: str) -> str:
    try:
        return str(uuid.UUID(endpoint_id))
    except ValueError:
        raise HTTPException(404, "няма такава точка")


@router.get("/{endpoint_id}")
async def get_endpoint(endpoint_id: str, request: Request,
                       user: CurrentUser = Depends(require_perm("zones", "view"))):
    eid = _uuid(endpoint_id)
    items = await _load(request, " WHERE e.id = $1::uuid", eid)
    if not items:
        raise HTTPException(404, "няма такава точка")
    ep = items[0]
    pool = request.app.state.pool
    if ep["kind"] == "gateway":
        ep["channels"] = [dict(channel=r["channel"], packets=int(r["packets"]), last_ts=r["last_ts"].isoformat())
                          for r in await pool.fetch(
                              "SELECT channel, packets, last_ts FROM gateway_channels WHERE gateway_id = $1"
                              " AND last_ts > now() - interval '24 hours' ORDER BY packets DESC LIMIT 50",
                              ep["ref_id"])]
        ep["via_bridges"] = [dict(bridge_id=r["bid"], bridge=r["bname"], packets=int(r["n"]))
                             for r in await pool.fetch(
                                 "SELECT h.bridge_id::text AS bid, b.name AS bname, sum(h.packets) AS n"
                                 "  FROM gw_bridge_1h h LEFT JOIN bridge_configs b ON b.id = h.bridge_id"
                                 " WHERE h.gateway_id = $1 AND h.hour > now() - interval '24 hours'"
                                 " GROUP BY h.bridge_id, b.name ORDER BY n DESC", ep["ref_id"])]
    elif ep["kind"] == "remote_bridge":
        ep["gateways"] = [dict(gateway_id=r["gateway_id"], name=r["name"], packets=int(r["n"]))
                          for r in await pool.fetch(
                              "SELECT h.gateway_id, coalesce(nr.long_name, nr.short_name) AS name,"
                              "       sum(h.packets) AS n"
                              "  FROM gw_bridge_1h h LEFT JOIN node_registry nr ON nr.node_id = lower(h.gateway_id)"
                              " WHERE h.bridge_id::text = $1 AND h.hour > now() - interval '24 hours'"
                              " GROUP BY h.gateway_id, nr.long_name, nr.short_name ORDER BY n DESC LIMIT 50",
                              ep["ref_id"])]
    return {"data": ep}


async def _set_owner(request: Request, user, eid: str, row, owner: str) -> None:
    """Приятелски и обществен → правилата на нивото важат и навътре („четем всичко“ се маха); обществен → опознаването започва сега."""
    from ..broker.accounts import OWNERS, apply_account
    from ..broker.adapter import BrokerUnavailable
    pool = request.app.state.pool
    if owner not in OWNERS:
        raise HTTPException(422, "Чий е? — мой, на приятел, непознат или обществен")
    if row["kind"] == "remote_bridge":
        await pool.execute("UPDATE bridge_configs SET owner = $2 WHERE id::text = $1", row["ref_id"], owner)
    elif row["kind"] == "gateway":
        g = await pool.fetchrow("SELECT g.credential_id, c.username, c.kind FROM gateways g LEFT JOIN mqtt_credentials c ON c.id = g.credential_id"
                                " WHERE g.gateway_id = $1", row["ref_id"])
        if owner == "mine" and (g is None or g["credential_id"] is None):
            raise HTTPException(422, "за „Мой“ гейтът трябва да има собствен акаунт — направи му го оттук")
        if g is not None and g["username"] and g["kind"] == "client":
            try:
                await apply_account(pool, request.app.state.adapter, g["username"], owner)
            except BrokerUnavailable as exc:
                raise HTTPException(503, f"broker_unavailable: {exc}")
            await pool.execute("UPDATE mqtt_credentials SET owner = $2 WHERE id = $1", g["credential_id"], owner)
        await pool.execute("UPDATE gateways SET owner = $2 WHERE gateway_id = $1", row["ref_id"], owner)
    else:
        raise HTTPException(422, "програмата е твоя — нивото ѝ се сменя отделно")
    await sync_endpoints(pool)
    await pool.execute(
        "UPDATE endpoints SET trust_level = trust_default, trust_set_by = NULL, trust_set_at = NULL, updated_at = now(),"
        " read_all = read_all AND $2 IN ('mine', 'unknown'), learn_hold = false,"
        " learn_full_at = CASE WHEN $2 = 'public' THEN NULL ELSE learn_full_at END,"
        " learn_since = CASE WHEN $2 = 'public' THEN now() ELSE learn_since END WHERE id = $1::uuid", eid, owner)
    await apply_factory(pool)
    policy = getattr(request.app.state, "policy", None)
    if policy is not None:
        await policy.reload()
    await audit(pool, user, "endpoint.owner", "endpoint", eid, {"ref_id": row["ref_id"], "owner": owner})


class EndpointPatch(BaseModel):
    trust_level: int | None = None      # null → обратно към предложението на системата
    notes: str | None = None
    reset_trust: bool = False
    owner: str | None = None            # „Чий е?“ — нивото, профилът и правата следват от отговора


@router.patch("/{endpoint_id}")
async def patch_endpoint(endpoint_id: str, body: EndpointPatch, request: Request,
                         user: CurrentUser = Depends(require_perm("zones", "configure"))):
    eid = _uuid(endpoint_id)
    pool = request.app.state.pool
    row = await pool.fetchrow("SELECT kind, ref_id, trust_level, trust_default FROM endpoints WHERE id = $1::uuid", eid)
    if row is None:
        raise HTTPException(404, "няма такава точка")
    fields = body.model_fields_set
    if body.owner is not None:
        await _set_owner(request, user, eid, row, body.owner)
    details: dict = {"kind": row["kind"], "ref_id": row["ref_id"]}
    if body.reset_trust or ("trust_level" in fields and body.trust_level is None):
        await pool.execute(
            "UPDATE endpoints SET trust_level = trust_default, trust_set_by = NULL, trust_set_at = NULL,"
            " updated_at = now() WHERE id = $1::uuid", eid)
        details.update(trust_from=row["trust_level"], trust_to=row["trust_default"], reset=True)
    elif "trust_level" in fields:
        if not valid_level(body.trust_level):
            raise HTTPException(422, "trust_level: 1..7 (0 е само ядрото)")
        await pool.execute(
            "UPDATE endpoints SET trust_level = $2, trust_set_by = $3, trust_set_at = now(), updated_at = now()"
            " WHERE id = $1::uuid", eid, body.trust_level, user.username)
        details.update(trust_from=row["trust_level"], trust_to=body.trust_level)
    if "notes" in fields:
        note = (body.notes or "").strip()[:500] or None
        await pool.execute("UPDATE endpoints SET notes = $2, updated_at = now() WHERE id = $1::uuid", eid, note)
        details["notes"] = True
    await audit(pool, user, "endpoint.update", "endpoint", eid, details)
    if "trust_from" in details:
        # етап 3: новото ниво носи други фабрични правила — веднага, не след минута
        details["factory"] = await apply_factory(pool)
        policy = getattr(request.app.state, "policy", None)
        if policy is not None:
            await policy.reload()
    items = await _load(request, " WHERE e.id = $1::uuid", eid)
    return {"data": items[0]}


@router.post("/sync")
async def force_sync(request: Request, user: CurrentUser = Depends(require_perm("zones", "configure"))):
    n = await sync_endpoints(request.app.state.pool)
    return {"data": {"endpoints": n}}


# ---------------- етап 2: филтри в точка и посока ----------------

from ..endpoints.filters import NotYet, ViaAccount, auto_name, supported, translate   # noqa: E402
from ..policy.preview import compute_preview                              # noqa: E402
from ..routes.filters import COLS as F_COLS, _check, _out as _f_out, _snapshot, _version   # noqa: E402
from ..security import may_set                                          # noqa: E402


class PointFilterIn(BaseModel):
    direction: str                      # in | out
    action: str = "deny"                # deny | allow | rate (rate само навътре)
    what: dict = {}                     # {channels?, portnums?, from_nodes?}
    params: dict = {}                   # rate: {per_min}
    mode: str = "dry_run"               # dry_run (наблюдение) | enforce
    name: str | None = None


async def _point(pool, endpoint_id: str):
    eid = _uuid(endpoint_id)
    r = await pool.fetchrow(
        "SELECT e.id, e.kind, e.ref_id, s.username AS lb_user, s.write_channels AS lb_write,"
        "       coalesce(nr.long_name, nr.short_name, bc.name,"
        "                CASE WHEN s.instance IS NULL THEN s.product ELSE s.product || ' · ' || s.instance END,"
        "                e.name, e.ref_id) AS label"
        "  FROM endpoints e"
        "  LEFT JOIN node_registry nr ON e.kind = 'gateway' AND nr.node_id = lower(e.ref_id)"
        "  LEFT JOIN bridge_configs bc ON e.kind = 'remote_bridge' AND bc.id::text = e.ref_id"
        "  LEFT JOIN mqtt_credentials s ON e.kind = 'local_bridge' AND s.id::text = e.ref_id"
        " WHERE e.id = $1::uuid", eid)
    if r is None:
        raise HTTPException(404, "няма такава точка")
    return r


def _status(r) -> str:
    if not r["enabled"]:
        return "off"
    if r["expires_at"] is not None and r["expires_at"] <= datetime.now(timezone.utc):
        return "expired"
    return r["mode"]


async def filter_bars(pool) -> dict[str, dict]:
    """Лентата „Филтри: N ↓ · N ↑ · M изключени“ за всички точки наведнъж."""
    out: dict[str, dict] = {}
    for r in await pool.fetch(
            "SELECT endpoint_id::text AS eid, direction, enabled, mode, expires_at FROM filter_rules"
            " WHERE endpoint_id IS NOT NULL"):
        b = out.setdefault(r["eid"], {"in": 0, "out": 0, "off": 0, "watch": 0})
        st = _status(r)
        if st in ("off", "expired"):
            b["off"] += 1
        else:
            b[r["direction"]] += 1
            if st == "dry_run":
                b["watch"] += 1
    return out


@router.get("/{endpoint_id}/filters")
async def point_filters(endpoint_id: str, request: Request,
                        user: CurrentUser = Depends(require_perm("filters", "view"))):
    pool = request.app.state.pool
    p = await _point(pool, endpoint_id)
    rows = await pool.fetch(
        f"SELECT {F_COLS}, direction FROM filter_rules WHERE endpoint_id = $1::uuid ORDER BY direction, priority, created_at",
        str(p["id"]))
    cnt: dict = {}
    for c in await pool.fetch(
            "SELECT rule_id::text AS rid, verdict, sum(n)::bigint AS n FROM filter_counters_1m"
            " WHERE minute > now() - interval '24 hours' AND rule_id = ANY($1::uuid[]) GROUP BY 1, 2",
            [r["id"] for r in rows]):
        cnt.setdefault(c["rid"], {})[c["verdict"]] = int(c["n"])
    now = datetime.now(timezone.utc)
    rules = [{**_f_out(r), "direction": r["direction"], "status": _status(r), "last_24h": cnt.get(str(r["id"]), {}),
              **match_verdict(r["created_at"], r["last_hit_at"], cnt.get(str(r["id"]), {}), now)}
             for r in rows]
    sup = {}
    for d in ("in", "out"):
        ok, st, why = supported(p["kind"], d)
        sup[d] = {"ok": ok, "stage": st, "why": why}
    bar = (await filter_bars(pool)).get(str(p["id"]), {"in": 0, "out": 0, "off": 0, "watch": 0})
    return {"data": {"supported": sup, "bar": bar, "rules": rules,
                     "factory": await _factory_view(pool, p, now),
                     "channels": await _point_channels(pool, p)}}


LEARN_S = 3600     # първия час правилото „събира данни“ — после казва хваща ли нещо


def match_verdict(created_at, last_hit_at, c24: dict, now) -> dict:
    """Хваща ли правилото нещо? learning (първия час, без удари) · hits · no_hits."""
    n = sum(int(v) for k, v in (c24 or {}).items() if k != "tag")
    age = (now - created_at).total_seconds() if created_at else 0
    if n > 0 or last_hit_at is not None and (now - last_hit_at).total_seconds() <= 86400:
        v = "hits"
    elif age < LEARN_S:
        v = "learning"
    else:
        v = "no_hits"
    return {"verdict": v, "hits_24h": n, "age_s": int(age),
            "last_hit_at": last_hit_at.isoformat() if last_hit_at else None,
            "learn_left_s": max(0, int(LEARN_S - age)) if v == "learning" else 0}


async def _factory_view(pool, p, now) -> dict:
    """Фабричните правила на нивото, които важат за тази точка (общи броячи за нивото)."""
    from ..endpoints.factory import WATCH_MIN_H, applies_to
    from .zone_levels import _tpl, enforce_from, rule_counters
    e = await pool.fetchrow("SELECT trust_level, factory_off FROM endpoints WHERE id = $1::uuid", str(p["id"]))
    z = await pool.fetchrow("SELECT mode, enabled, watch_since FROM zone_levels WHERE level = $1", e["trust_level"])
    from ..endpoints.factory import KIND_VARIANT
    var = KIND_VARIANT.get(p["kind"], "br")
    rows = await pool.fetch(
        "SELECT id, factory_key, name, action, mode, enabled, params, match, created_at, last_hit_at FROM filter_rules"
        " WHERE factory_level = $1 AND (factory_key LIKE $2 OR ($2 = '%:gw' AND factory_key LIKE '%:air'))"
        " ORDER BY priority", e["trust_level"], f"%:{var}")   # гейтът носи и правилото си навън (ефир)
    # етап 7: правилата на опознаването са по фаза и по точка — показват се само тези, които носят ТАЗИ точка
    member = str(p["ref_id"]).lower() if p["kind"] == "gateway" else str(p["ref_id"])
    if p["kind"] == "local_bridge":
        member = await pool.fetchval("SELECT username FROM mqtt_credentials WHERE id::text = $1", str(p["ref_id"])) or ""

    def carries(r) -> bool:
        m = r["match"] if isinstance(r["match"], dict) else json.loads(r["match"] or "{}")
        ids = m.get("gateway_ids") or m.get("bridge_ids") or m.get("usernames") or []
        zones = m.get("dst_zones") or []
        return member in ids or f"bridge:{member}" in zones or f"air:{member}" in zones
    rows = [r for r in rows if carries(r)]
    cnt = await rule_counters(pool, [r["id"] for r in rows])
    known = await pool.fetchval("SELECT count(*) FROM known_channels")
    items = []
    for r in rows:
        c = cnt.get(str(r["id"]), {})
        items.append({"id": str(r["id"]), "tpl": _tpl(r["factory_key"]), "name": r["name"],
                      "action": r["action"], "status": r["mode"] if r["enabled"] else "off",
                      "params": r["params"] if isinstance(r["params"], dict) else json.loads(r["params"] or "{}"),
                      "last_24h": c, **match_verdict(r["created_at"], r["last_hit_at"], c, now)})
    ws = z["watch_since"] if z else now
    return {"level": e["trust_level"], "off": e["factory_off"], "supported": p["kind"] in KIND_VARIANT,
            "mode": z["mode"] if z else "dry_run", "enabled": z["enabled"] if z else True,
            "enforce_from": enforce_from(ws).isoformat(), "watch_min_h": WATCH_MIN_H,
            "templates": applies_to(e["trust_level"], p["kind"], bool(known)),
            "known_channels": int(known or 0), "rules": items}


async def _point_channels(pool, p) -> list[dict]:
    """Каналите на точката за 24 ч (за избора в строителя) + дали са познати."""
    if p["kind"] == "gateway":
        rows = await pool.fetch(
            "SELECT channel, packets::bigint AS n FROM gateway_channels WHERE gateway_id = $1"
            " AND last_ts > now() - interval '24 hours' ORDER BY packets DESC LIMIT 200", p["ref_id"])
    elif p["kind"] == "remote_bridge":
        rows = await pool.fetch(
            "SELECT channel, count(*)::bigint AS n FROM packet_obs WHERE bridge_id::text = $1"
            " AND channel IS NOT NULL AND first_ts > now() - interval '24 hours'"
            " AND day >= (now() - interval '24 hours')::date GROUP BY channel ORDER BY n DESC LIMIT 200", p["ref_id"])
    elif p["kind"] == "local_bridge":
        # етап 4: при локален мост пакетите се броят по канал през личния му акаунт —
        # в избора стоят каналите, по които има право да пише, и познатите канали
        known_l = [r["channel"] for r in await pool.fetch("SELECT channel FROM known_channels ORDER BY channel")]
        write = _jl(p["lb_write"]) or []
        rows = [{"channel": c, "n": 0} for c in write + [k for k in known_l if k not in write]]
    else:
        rows = []
    known = {r["channel"] for r in await pool.fetch("SELECT channel FROM known_channels")}
    return [{"channel": r["channel"], "packets_24h": int(r["n"]), "known": r["channel"] in known} for r in rows]


def _translate_or_422(kind, ref, body: PointFilterIn, lb_user: str | None = None):
    if kind == "local_bridge":
        if not lb_user:
            raise HTTPException(409, "локалният мост няма акаунт")
        ref = lb_user              # хваща се по MQTT потребителя на личния акаунт
    try:
        return translate(kind, ref, body.direction, body.what, body.action)
    except NotYet as e:
        raise HTTPException(422, f"not_yet: {e} (етап {e.stage_no})")
    except ViaAccount as e:
        raise HTTPException(422, f"via_account: {e}")
    except ValueError as e:
        raise HTTPException(422, f"validation_failed: {e}")


@router.post("/{endpoint_id}/filters/preview")
async def point_filter_preview(endpoint_id: str, body: PointFilterIn, request: Request,
                               user: CurrentUser = Depends(require_perm("filters", "view"))):
    """Какво щеше да хване за последните 24 ч. Навън няма запис по пакети → честно казано."""
    pool = request.app.state.pool
    p = await _point(pool, endpoint_id)
    stage, match = _translate_or_422(p["kind"], p["ref_id"], body, p["lb_user"])
    m, _ = _check(stage, body.action, "dry_run", body.params, match)
    if body.direction == "out":
        return {"data": {"direction": "out", "note": "out_no_history"}}
    return {"data": {"direction": "in", **(await compute_preview(pool, m))}}


@router.post("/{endpoint_id}/filters", status_code=201)
async def point_filter_create(endpoint_id: str, body: PointFilterIn, request: Request,
                              user: CurrentUser = Depends(require_perm("filters", "operate"))):
    """„Запази“: правилото се записва закачено за точката и посоката и се пуска веднага —
    по подразбиране в наблюдение (dry_run: брои, не спира). enforce иска администратор."""
    pool = request.app.state.pool
    if body.mode not in ("dry_run", "enforce"):
        raise HTTPException(422, "validation_failed: mode е dry_run или enforce")
    if body.mode == "enforce" and not may_set(user, "filters"):
        raise HTTPException(403, "forbidden: спирането наистина (enforce) иска администратор")
    p = await _point(pool, endpoint_id)
    stage, match = _translate_or_422(p["kind"], p["ref_id"], body, p["lb_user"])
    m, params = _check(stage, body.action, body.mode, body.params, match)
    name = (body.name or "").strip() or auto_name(body.direction, body.action, p["label"], body.what)
    oc = {"point": {"id": str(p["id"]), "kind": p["kind"], "ref_id": p["ref_id"], "direction": body.direction}}
    async with pool.acquire() as conn:
        async with conn.transaction():
            r = await conn.fetchrow(
                "INSERT INTO filter_rules (name, enabled, mode, stage, priority, match, action, params,"
                " origin_context, created_by, endpoint_id, direction)"
                " VALUES ($1, true, $2, $3, 100, $4::jsonb, $5, $6::jsonb, $7::jsonb, $8, $9::uuid, $10)"
                f" RETURNING {F_COLS}, direction",
                name[:96], body.mode, stage, m.model_dump_json(exclude_defaults=True), body.action,
                json.dumps(params), json.dumps(oc, ensure_ascii=False), user.username, str(p["id"]), body.direction)
            await _version(conn, r["id"], _snapshot(r), user, f"филтър на точка ({body.direction})")
    await audit(pool, user, "filter.point_create", "filter_rule", str(r["id"]),
                {"endpoint": str(p["id"]), "direction": body.direction, "action": body.action, "mode": body.mode})
    await request.app.state.policy.reload()
    return {"data": {**_f_out(r), "direction": r["direction"], "status": _status(r)}}


@router.post("/{endpoint_id}/filters/{rule_id}/off")
async def point_filter_off(endpoint_id: str, rule_id: str, request: Request,
                           user: CurrentUser = Depends(require_perm("filters", "operate"))):
    """Изключва филтъра (остава в списъка като „изключен“; пуска се пак от Филтри)."""
    pool = request.app.state.pool
    p = await _point(pool, endpoint_id)
    r = await pool.fetchrow("SELECT enabled, mode FROM filter_rules WHERE id = $1::uuid AND endpoint_id = $2::uuid",
                            _uuid(rule_id), str(p["id"]))
    if r is None:
        raise HTTPException(404, "няма такъв филтър при тази точка")
    if r["enabled"] and r["mode"] == "enforce" and not may_set(user, "filters"):
        raise HTTPException(403, "forbidden")
    async with pool.acquire() as conn:
        async with conn.transaction():
            nr = await conn.fetchrow(f"UPDATE filter_rules SET enabled = false, updated_at = now() WHERE id = $1::uuid RETURNING {F_COLS}", _uuid(rule_id))
            await _version(conn, nr["id"], _snapshot(nr), user, "изключен от точката")
    await audit(pool, user, "filter.point_off", "filter_rule", rule_id, {"endpoint": str(p["id"])})
    await request.app.state.policy.reload()
    return {"data": {"ok": True}}
