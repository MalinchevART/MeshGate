"""№13: жива проверка за съветниците за първо свързване — GET /v1/wizards/{kind}?since=<iso>."""
import datetime as dt

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from .. import wizards
from ..security import CurrentUser, require_viewer
from ..util import parse_before

router = APIRouter(prefix="/v1/wizards", tags=["wizards"])


async def _name(request: Request, nid: str | None):
    if not nid:
        return None
    try:
        i = await request.app.state.names.info(nid)
        return {"id": nid, "name": i.get("title") if i and i.get("title") != nid else None}
    except Exception:
        return {"id": nid, "name": None}


@router.get("/{kind}")
async def check(kind: str, request: Request, since: str | None = Query(None, description="ISO-8601: от кога чакаме първия пакет"),
                bridge: str | None = Query(None, max_length=64, description="само за bridge: точно този мост"),
                user: CurrentUser = Depends(require_viewer)):
    if kind not in wizards.KINDS:
        raise HTTPException(status_code=404, detail="unknown_wizard")
    try:
        sdt = parse_before(since) if since else dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=10)
    except Exception:
        raise HTTPException(status_code=422, detail="bad_since")
    st = request.app.state
    pool = st.pool
    f: dict = {}
    if kind == "gateway":
        try:
            f["broker"] = bool((await st.adapter.status()).get("node_up"))
        except Exception:
            f["broker"] = False
        f["credential"] = bool(await pool.fetchval("SELECT 1 FROM mqtt_credentials WHERE kind = 'gateway' LIMIT 1")
                               or await pool.fetchval("SELECT 1 FROM gateways WHERE kind = 'mqtt' LIMIT 1"))
        r = await pool.fetchrow("SELECT gateway_node, from_node, ts FROM packets WHERE gateway_node IS NOT NULL"
                                " AND bridge_id IS NULL AND ts >= $1 ORDER BY ts LIMIT 1", sdt)
        f["first_packet"] = r is not None
        if r:
            f["first"] = {"gateway": await _name(request, r["gateway_node"]), "from": await _name(request, r["from_node"]),
                          "ts": r["ts"].isoformat()}
    elif kind == "bridge":
        b = await pool.fetchrow("SELECT id::text AS id, name, enabled, health FROM bridge_configs WHERE $1::text IS NULL OR id::text = $1"
                                " ORDER BY enabled DESC, (health = 'up') DESC, created_at DESC LIMIT 1", bridge)
        f["exists"] = b is not None
        f["enabled"] = bool(b and b["enabled"])
        f["connected"] = bool(b and b["health"] == "up")
        r = await pool.fetchrow("SELECT from_node, ts FROM packets WHERE bridge_id IS NOT NULL AND ts >= $1"
                                " AND ($2::text IS NULL OR bridge_id::text = $2) ORDER BY ts LIMIT 1", sdt, bridge)
        f["first_packet"] = r is not None
        if r:
            f["first"] = {"bridge": b["name"] if b else None, "from": await _name(request, r["from_node"]), "ts": r["ts"].isoformat()}
    elif kind == "ha":
        ha = getattr(st, "ha", None)
        c = ha.counters() if ha is not None else {}
        f["enabled"] = bool(c.get("enabled"))
        from .ha import HA_USER, ha_connected
        f["credential"] = bool(await pool.fetchval("SELECT 1 FROM mqtt_credentials WHERE username = $1", HA_USER))
        f["connected"] = bool(await ha_connected(request))
        f["entities"] = f["connected"] and c.get("entities", 0) > 0
        f["first"] = {"nodes": c.get("nodes", 0), "entities": c.get("entities", 0)}
        f["first_packet"] = f["entities"]
    elif kind == "n8n":
        from . import n8n as n8n_routes
        s = (await n8n_routes.n8n_status(request, user))["data"]
        f["reachable"] = bool(s["reachable"])
        f["mqtt_user"] = bool(await pool.fetchval("SELECT 1 FROM mqtt_credentials WHERE username = $1", n8n_routes.N8N_USER))
        f["token"] = bool(await pool.fetchval("SELECT 1 FROM api_tokens WHERE name = $1", n8n_routes.N8N_TOKEN_NAME))
        pub = getattr(getattr(st, "automation", None), "publisher", None)
        f["event"] = bool(pub is not None and pub.sent > 0)
    else:  # telegram
        ch = await pool.fetchrow("SELECT id, name, enabled FROM notification_channels WHERE kind = 'telegram'"
                                 " ORDER BY enabled DESC, created_at DESC LIMIT 1")
        f["channel"] = ch is not None
        f["enabled"] = bool(ch and ch["enabled"])
        r = await pool.fetchrow("SELECT l.ts FROM notification_log l JOIN notification_channels c ON c.id = l.channel_id"
                                " WHERE c.kind = 'telegram' AND l.status = 'sent' AND l.ts >= $1 ORDER BY l.ts LIMIT 1", sdt)
        f["sent"] = r is not None
        f["first_packet"] = f["sent"]
        if r:
            f["first"] = {"channel": ch["name"], "ts": r["ts"].isoformat()}
    return {"data": wizards.evaluate(kind, f)}
