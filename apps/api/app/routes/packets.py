import asyncio
import json
import re
import time

from fastapi import APIRouter, Depends, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse

from ..permissions import allows
from ..readcache import cached_read
from ..bus import bus
from ..ingest.mesh_decode import topic_parts
from ..security import current_user, require_viewer, CurrentUser
from ..util import parse_before

router = APIRouter(prefix="/v1/packets", tags=["packets"])


def _packet_row(r) -> dict:
    parts = topic_parts(r["topic"])
    return {
        "id": str(r["id"]),
        "ts": r["ts"].isoformat(),
        "topic": r["topic"],
        "packet_type": r["packet_type"],
        "decode_status": r["decode_status"],
        "payload_size": r["payload_size"],
        "origin": r["origin"],
        "channel": parts["channel"],
        "node": parts["node"],      # гейтът, качил пакета (опашката на темата)
        "from": r["from_node"] if "from_node" in r.keys() else None,  # подателят (радиото, което го е пратило)
        "pki": bool(r["pki"]) if "pki" in r.keys() else False,
    }


SAY_KEYS = ("text", "battery", "lat", "lng", "temperature", "voltage", "neighbors", "route", "user", "snr", "rssi", "hop_start", "hop_limit",
            "ack_request_id", "ack_error_reason")


async def _enrich(pool, rows, out: list[dict]) -> list[dict]:
    """Към редовете: какво казва пакетът (say) и от колко гейта е чут (ears, най-силният сигнал). Две заявки за цялата страница."""
    if not rows:
        return out
    ev = {e["packet_id"]: e["d"] for e in await pool.fetch(
        "SELECT packet_id, payload->'decoded' AS d FROM events WHERE packet_id = ANY($1::uuid[])", [r["id"] for r in rows])}
    def num(r):
        try:
            return int(r["from_node"][1:], 16)
        except (TypeError, ValueError):
            return None
    ids = [(num(r), r["mesh_packet_id"]) for r in rows if r["mesh_packet_id"] is not None and num(r) is not None]
    ears = {}
    if ids:
        ears = {(e["mesh_from"], e["packet_id"]): e for e in await pool.fetch(
            "SELECT o.mesh_from, o.packet_id, count(DISTINCT o.gateway_id) AS n, max(o.rx_snr) AS snr FROM packet_obs o"
            " JOIN (SELECT DISTINCT * FROM unnest($1::bigint[], $2::bigint[]) AS u(f, p)) x ON x.p = o.packet_id AND x.f = o.mesh_from"
            " GROUP BY 1, 2", [i[0] for i in ids], [i[1] for i in ids])}
    for r, item in zip(rows, out):
        d = ev.get(r["id"])
        d = json.loads(d) if isinstance(d, str) else d
        d = d if isinstance(d, dict) else {}
        say = {k: d[k] for k in SAY_KEYS if d.get(k) is not None}
        u = say.pop("user", None)
        if isinstance(u, dict):
            say["name"] = u.get("long_name") or u.get("short_name")
        for k in ("neighbors", "route"):
            if isinstance(say.get(k), list):
                say[k] = len(say[k])
        if isinstance(say.get("text"), str):
            say["text"] = say["text"][:300]
        item["say"] = say
        item["pid"] = r["mesh_packet_id"]
        e = ears.get((num(r), r["mesh_packet_id"]))
        item["ears"] = e["n"] if e else (1 if item["node"] else 0)
        item["snr"] = round(float(e["snr"]), 1) if e and e["snr"] is not None else None
    return out


@router.get("")
async def list_packets(
    request: Request,
    topic: str | None = None,
    packet_type: str | None = None,
    decode_status: str | None = None,
    origin: str | None = None,
    channel: str | None = None,
    node: str | None = None,
    sender: str | None = Query(None, alias="from"),
    pki: bool | None = None,
    group: str | None = None,
    full: bool = False,
    before: str | None = None,
    dedupe: bool = False,
    limit: int = 50,
    user: CurrentUser = Depends(require_viewer),
):
    limit = min(max(limit, 1), 200)
    where = ["TRUE"]
    args: list = []
    if topic:
        args.append(f"%{topic}%")
        where.append(f"topic ILIKE ${len(args)}")  # ILIKE: drill-down по възел с различен регистър
    if packet_type:
        args.append(packet_type)
        where.append(f"packet_type = ${len(args)}")
    if decode_status:
        args.append(decode_status)
        where.append(f"decode_status = ${len(args)}")
    if origin:
        args.append(origin)
        where.append(f"origin = ${len(args)}")
    if channel:
        # Meshtastic логически канал: msh/<регион>/2/e|c|json/<канал>/!<възел>
        args.append(f"%/2/e/{channel}/%")
        a1 = len(args)
        args.append(f"%/2/json/{channel}/%")
        a2 = len(args)
        where.append(f"(topic LIKE ${a1} OR topic LIKE ${a2})")
    if node:
        if re.match(r"^![0-9a-fA-F]{8}$", node):      # гейтът: по колоната (и с индекс), не по края на темата
            args.append(node.lower())
            where.append(f"gateway_node = ${len(args)}")
        else:
            args.append(f"%/{node}")
            where.append(f"topic LIKE ${len(args)}")
    if sender:                       # подателят (from_node, '!hex' с малки букви), не гейтът
        args.append(sender.strip().lower())
        where.append(f"from_node = ${len(args)}")
    if pki is not None:              # №27: фасет „PKI“ — лични непрозрачни съобщения
        where.append("pki" if pki else "NOT pki")
    if group in ("net", "mine", "suite", "fav"):
        from ..monitoring import group_sets
        args.append(sorted((await group_sets(request.app.state.pool))[group]))
        where.append(f"(from_node = ANY(${len(args)}::text[]) OR gateway_node = ANY(${len(args)}::text[]))")
    if before:
        args.append(parse_before(before))
        where.append(f"ts < ${len(args)}")
    args.append(limit if not dedupe else limit * 3)
    # при dedupe=1 взимаме и payload_text, за да групираме повторенията
    cols = "id, ts, topic, packet_type, decode_status, payload_size, origin, pki, from_node, mesh_packet_id"
    if dedupe:
        cols += ", payload_text"
    rows = await request.app.state.pool.fetch(
        f"SELECT {cols} FROM packets WHERE {' AND '.join(where)} ORDER BY ts DESC LIMIT ${len(args)}",
        *args,
    )
    if dedupe:
        # повтарящи се (еднаква тема+съдържание) се групират в една линия с
        # брой; данните не се трият — това е ПРОГЛЕДЕН филтър
        out, seen = [], {}
        for r in rows:
            k = (r["topic"], r["payload_text"] or f"#{r['id']}")
            if k in seen:
                seen[k]["dup_count"] += 1
                continue
            item = _packet_row(r)
            item["dup_count"] = 1
            seen[k] = item
            out.append(item)
            if len(out) >= limit:
                break
        next_before = None
        return {"data": out, "next_before": next_before}
    next_before = rows[-1]["ts"].isoformat() if len(rows) == limit else None
    out = [_packet_row(r) for r in rows]
    return {"data": await _enrich(request.app.state.pool, rows, out) if full else out, "next_before": next_before}


def _parse_from(v: str | None) -> int | None:
    """?from=!hex | число → MeshPacket.from (uint32) или 422."""
    if v is None or v == "":
        return None
    try:
        n = int(v[1:], 16) if v.startswith("!") else int(v)
    except ValueError:
        raise HTTPException(status_code=422, detail="from: очаква се !hex или число")
    if not 0 <= n <= 0xFFFFFFFF:
        raise HTTPException(status_code=422, detail="from: извън обхвата на uint32")
    return n


@router.get("/{packet_id}/heard")
async def packet_heard(request: Request, packet_id: int,
                       from_: str | None = Query(None, alias="from"),
                       user: CurrentUser = Depends(require_viewer)):
    """Ф1: „ушите" на ТОЗИ mesh пакет — по един ред на (гейт, мост): кой гейт
    го е чул, през кой мост е стигнал до нас (или „direct"), колко копия,
    първо/последно, хопове (hop_start − hop_limit), SNR/RSSI, via_mqtt.

    Ключът на ухото е (подател, packet_id, гейт, мост): packet_id е само
    32-битов брояч на подателя и колизира между податели — ?from=!hex/число
    го стеснява. Обратно съвместими са `heard_by` (по гейт) и `packet_id`.
    Пакети от преди Ф1 — резерва към packet_heard_legacy, после към events."""
    pool = request.app.state.pool
    names = getattr(request.app.state, "names", None)
    frm = _parse_from(from_)
    args: list = [packet_id]
    cond = ""
    if frm is not None:
        args.append(frm)
        cond = " AND o.mesh_from = $2"
    rows = await pool.fetch(
        "SELECT o.mesh_from, o.gateway_id, o.bridge_id, b.name AS bridge_name,"
        " o.first_ts, o.last_ts, o.copies, o.channel, o.portnum, o.hop_start,"
        " o.hop_limit, o.via_mqtt, o.rx_snr, o.rx_rssi, o.size"
        " FROM packet_obs o LEFT JOIN bridge_configs b ON b.id = o.bridge_id"
        " WHERE o.packet_id = $1" + cond +
        " ORDER BY o.first_ts, o.gateway_id", *args)
    if rows:
        async def nm(node_id: str) -> str | None:
            if names is None:
                return None
            i = await names.info(node_id)
            return i["short_name"] or i["long_name"]

        ears = []
        for r in rows:
            sender = f"!{r['mesh_from']:08x}"
            hs, hl = r["hop_start"], r["hop_limit"]
            # hop_start = 0 → „неизвестно" (стар firmware), не „директно"
            hops = hs - hl if hs and hl is not None and hs >= hl else None
            ears.append({
                "gateway": r["gateway_id"],
                "gateway_name": await nm(r["gateway_id"]),
                "bridge_id": str(r["bridge_id"]) if r["bridge_id"] else None,
                "bridge": (r["bridge_name"] or "?") if r["bridge_id"] else "direct",
                "from": sender,
                "from_name": await nm(sender),
                "copies": r["copies"],
                "first_ts": r["first_ts"].isoformat(),
                "last_ts": r["last_ts"].isoformat(),
                "hops": hops,
                "hop_start": hs, "hop_limit": hl,
                "rx_snr": r["rx_snr"], "rx_rssi": r["rx_rssi"],
                "via_mqtt": r["via_mqtt"], "channel": r["channel"],
                "portnum": r["portnum"], "size": r["size"],
            })
        # обратна съвместимост: по гейт (мостовете се сливат)
        by_gw: dict[str, dict] = {}
        for e, r in zip(ears, rows):
            h = by_gw.get(e["gateway"])
            if h is None:
                by_gw[e["gateway"]] = {
                    "node": e["gateway"], "name": e["gateway_name"],
                    "first_ts": e["first_ts"], "last_ts": e["last_ts"],
                    "copies": e["copies"]}
            else:
                h["copies"] += e["copies"]
                h["first_ts"] = min(h["first_ts"], e["first_ts"])
                h["last_ts"] = max(h["last_ts"], e["last_ts"])
        return {"data": {"packet_id": packet_id, "ears": ears,
                         "heard_by": sorted(by_gw.values(), key=lambda h: h["first_ts"])}}
    # резерва 1: старата таблица от преди Ф1 (само packet_id → без подател/мост)
    rows = await pool.fetch(
        "SELECT h.gateway_id, r.short_name, r.long_name,"
        " h.first_ts, h.last_ts, h.copies"
        " FROM packet_heard_legacy h"
        " LEFT JOIN node_registry r ON r.node_id = lower(h.gateway_id)"
        " WHERE h.packet_id = $1"
        " ORDER BY h.first_ts",
        packet_id)
    if rows:
        return {"data": {
            "packet_id": packet_id,
            "ears": [],
            "heard_by": [
                {
                    "node": r["gateway_id"],
                    "name": r["short_name"] or r["long_name"],
                    "first_ts": r["first_ts"].isoformat(),
                    "last_ts": r["last_ts"].isoformat(),
                    "copies": r["copies"],
                }
                for r in rows
            ],
        }}
    # резерва 2: стари пакети без чутост-записи (events GROUP BY)
    rows = await pool.fetch(
        "SELECT e.device_id, d.external_id, d.protocol,"
        " r.short_name, r.long_name,"
        " min(e.ts) AS first_ts, max(e.ts) AS last_ts, count(*) AS copies"
        " FROM events e"
        " JOIN devices d ON d.id = e.device_id"
        " LEFT JOIN node_registry r ON r.node_id = lower(d.external_id)"
        " WHERE e.payload->'decoded'->>'packet_id' = $1::text"
        " GROUP BY e.device_id, d.external_id, d.protocol, r.short_name, r.long_name"
        " ORDER BY first_ts",
        str(packet_id))
    return {"data": {
        "packet_id": packet_id,
        "ears": [],
        "heard_by": [
            {
                "device_id": str(r["device_id"]),
                "node": r["external_id"],
                "name": r["short_name"] or r["long_name"],
                "protocol": r["protocol"],
                "first_ts": r["first_ts"].isoformat(),
                "copies": r["copies"],
            }
            for r in rows
        ],
    }}


@router.get("/facets")
@cached_read("packets-facets", ttl=10, stale=50)
async def packet_facets(
    request: Request, hours: int = 24,
    user: CurrentUser = Depends(require_viewer),
):
    """Фасети за интуитивна филтрация: брой по тип съобщение, логически
    канал (Bulgaria, Sofia…) и възел (!hex) през последните N часа."""
    hours = min(max(hours, 1), 168)
    rows = await request.app.state.pool.fetch(
        "SELECT topic, packet_type FROM packets"
        " WHERE ts > now() - make_interval(hours => $1)"
        " ORDER BY ts DESC LIMIT 20000",
        hours,
    )
    by_type: dict[str, int] = {}
    by_channel: dict[str, dict] = {}
    by_node: dict[str, dict] = {}
    for r in rows:
        ptype = r["packet_type"] or "unknown"
        by_type[ptype] = by_type.get(ptype, 0) + 1
        parts = topic_parts(r["topic"])
        if parts["channel"]:
            key = parts["channel"]
            ch = by_channel.setdefault(key, {"channel": key, "count": 0,
                                             "types": set()})
            ch["count"] += 1
            ch["types"].add(ptype)
        if parts["node"]:
            key = parts["node"]
            nd = by_node.setdefault(key, {"node": key, "count": 0})
            nd["count"] += 1
    pki_n = await request.app.state.pool.fetchval(
        "SELECT count(*) FROM packets WHERE pki AND ts > now() - make_interval(hours => $1)", hours)
    return {"data": {
        "hours": hours,
        "total": len(rows),
        "pki": {"count": int(pki_n or 0), "share": round((pki_n or 0) / len(rows), 4) if rows else 0.0},
        "types": sorted(
            ({"type": k, "count": v} for k, v in by_type.items()),
            key=lambda x: -x["count"]),
        "channels": sorted(
            ({"channel": c["channel"], "count": c["count"],
              "types": sorted(c["types"])} for c in by_channel.values()),
            key=lambda x: -x["count"])[:60],
        "nodes": sorted(by_node.values(), key=lambda x: -x["count"])[:50],
    }}


@router.get("/{packet_id}/delivery")
async def packet_delivery(request: Request, packet_id: str,
                          user: CurrentUser = Depends(require_viewer)):
    """Т16/Т17 Касова бележка: end-to-end статус по packet ред:
    • sent — пакетът Е изход на правило (origin routing:%)
    • uploaded — качен в msh/ (темата му)
    • acked — мрежата върна Routing ACK с request_id = нашия mesh packet id
      (данните: events.payload.decoded.ack_request_id, записани от ингеста)
    • ack_error — ACK с грешка (напр. NO_RESPONSE → „без следа")
    Работи и за криптирани канали — ACK метаданните са видими."""
    pool = request.app.state.pool
    row = await pool.fetchrow(
        "SELECT topic, origin, mesh_packet_id::text AS mesh_pid"
        " FROM packets WHERE id = $1", packet_id)
    if row is None:
        raise HTTPException(404, "няма такъв пакет")
    mesh_pid = row["mesh_pid"]
    ack = None
    if mesh_pid:
        ack = await pool.fetchrow(
            "SELECT e.ts, d.external_id AS from_node,"
            " e.payload->'decoded'->>'ack_error_reason' AS reason"
            " FROM events e JOIN devices d ON d.id = e.device_id"
            " WHERE e.payload->'decoded'->>'ack_request_id' = $1::text"
            " ORDER BY e.ts DESC LIMIT 1", mesh_pid)
    is_sent = (row["origin"] or "").startswith("routing:")
    status = "не-изходен"
    if is_sent and ack:
        status = "acked" if not ack["reason"] else f"ack_error:{ack['reason']}"
    elif is_sent:
        status = "uploaded"
    return {"data": {
        "packet_id": packet_id,
        "mesh_packet_id": mesh_pid,
        "sent": is_sent,
        "status": status,
        "ack_by": ack["from_node"] if ack else None,
        "ack_at": ack["ts"].isoformat() if ack else None,
        "ack_error": ack["reason"] if ack else None,
    }}


@router.get("/{packet_id}")
async def get_packet(packet_id: str, request: Request, user: CurrentUser = Depends(require_viewer)):
    r = await request.app.state.pool.fetchrow(
        "SELECT * FROM packets WHERE id = $1", packet_id
    )
    if not r:
        raise HTTPException(status_code=404, detail="not_found")
    raw = r["payload_raw"]
    trace = await request.app.state.pool.fetch(
        "SELECT ts, decision, topic, reason FROM bridge_events"
        " WHERE topic = $1 ORDER BY ts DESC LIMIT 20",
        r["topic"],
    )
    # човешка обобщена форма за Meshtastic пакета (текст/батерия/позиция/
    # SNR/съседи/маршрут) — суровината си остава в payload_text/hex
    mesh = None
    if r["topic"].startswith("msh/"):
        from ..ingest.mesh_decode import envelope_info
        from ..ingest.reread import read_envelope
        mesh = envelope_info(r["payload_text"] or "")
        if mesh is None and raw is not None:
            mesh = read_envelope(request, raw)
        if mesh is not None:
            mesh = {k: mesh.get(k) for k in (
                "packet_type", "node_id", "text", "battery", "lat", "lng",
                "snr", "rssi", "packet_id", "neighbors", "route", "user", "temperature", "voltage",
                "hop_start", "hop_limit", "channel_util", "air_util_tx", "uptime", "alt")}
    return {
        "data": {
            **_packet_row(r),
            "payload_text": r["payload_text"],
            "payload_hex": (raw.hex() if raw is not None else None),
            "decode_error": r["decode_error"],
            "decoder_id": r["decoder_id"],
            "mesh": mesh,
            "qos": r["qos"],
            "retain": r["retain"],
            "trace": [
                {
                    "ts": t["ts"].isoformat(),
                    "decision": t["decision"],
                    "reason": t["reason"],
                }
                for t in trace
            ],
        }
    }


@router.post("/export")
async def export_packets(
    body: dict, request: Request, user: CurrentUser = Depends(require_viewer)
):
    limit = min(int(body.get("limit", 1000)), 10000)
    fmt = body.get("format", "json")
    if fmt != "json":
        raise HTTPException(status_code=422, detail="validation_failed: поддържа се json")
    rows = await request.app.state.pool.fetch(
        "SELECT ts, topic, packet_type, decode_status, payload_size, origin, payload_text"
        " FROM packets ORDER BY ts DESC LIMIT $1",
        limit,
    )
    items = [
        {
            "ts": r["ts"].isoformat(),
            "topic": r["topic"],
            "packet_type": r["packet_type"],
            "decode_status": r["decode_status"],
            "payload_size": r["payload_size"],
            "origin": r["origin"],
            "payload_text": r["payload_text"],
        }
        for r in rows
    ]
    return JSONResponse(
        {"data": items},
        headers={"Content-Disposition": f'attachment; filename="packets-export-{limit}.json"'},
    )


@router.websocket("/ws")
async def ws_packets(websocket: WebSocket):
    async def allowed() -> bool:
        u = await current_user_from_ws(websocket)
        return u is not None and not u.must_change_password and allows(u.perms, "packets", "view")
    ok = await allowed()
    # отказът е СЛЕД accept: затваряне преди него стига до браузъра като „1006“ и той опитва пак до безкрай
    await websocket.accept()
    if not ok:
        await websocket.close(code=4401)
        return
    checked = time.monotonic()
    topic_contains = websocket.query_params.get("topic") or None
    packet_type = websocket.query_params.get("packet_type") or None
    q = bus.subscribe()
    try:
        while True:
            if time.monotonic() - checked > 60.0:          # спрян човек или прекратена сесия спира и отворения поток
                checked = time.monotonic()
                if not await allowed():
                    await websocket.close(code=4401)
                    return
            get_task = asyncio.create_task(q.get())
            hb_task = asyncio.create_task(asyncio.sleep(15))
            done, pending = await asyncio.wait(
                {get_task, hb_task}, return_when=asyncio.FIRST_COMPLETED
            )
            for t in pending:
                t.cancel()
            if hb_task in done:
                await websocket.send_json({"type": "heartbeat"})
                continue
            event = get_task.result()
            data = event.get("data", {})
            if topic_contains and topic_contains not in data.get("topic", ""):
                continue
            if packet_type and data.get("packet_type") != packet_type:
                continue
            await websocket.send_json(event)
    except WebSocketDisconnect:
        pass
    finally:
        bus.unsubscribe(q)


async def current_user_from_ws(websocket: WebSocket):
    from ..security import resolve_session

    return await resolve_session(
        websocket.app.state.pool, websocket.cookies.get("mg_session")
    )
