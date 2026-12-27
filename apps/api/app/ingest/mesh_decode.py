"""Разпознаване на Meshtastic по MQTT (docs/10-meshtastic-mqtt.md, фаза 3a/3b).

Чисти функции без I/O: детектор по тема + два декодера на ServiceEnvelope —
JSON (плоският firmware формат и вложеният proto3-JSON) и бинарен protobuf
(минимален wire парсер, ADR-005). Поддържа snake_case / camelCase имена.
Неизвестните структури остават честно „binary / not_attempted“."""

import base64
import hashlib
import json

MESHTASTIC_PREFIX = "msh/"

# portnum → наш packet_type (записва се в packets.packet_type и се вижда в UI)
PORTNUM_TYPES = {
    "TEXT_MESSAGE_APP": "meshtastic-text",
    "TEXT_MESSAGE_COMPRESSED_APP": "meshtastic-text",
    "TELEMETRY_APP": "meshtastic-telemetry",
    "POSITION_APP": "meshtastic-position",
    "NODEINFO_APP": "meshtastic-nodeinfo",
    "MAP_REPORT_APP": "meshtastic-map",
    "ROUTING_APP": "meshtastic-routing",
    "NEIGHBORINFO_APP": "meshtastic-neighbor",
    "TRACEROUTE_APP": "meshtastic-traceroute",
    "WAYPOINT_APP": "meshtastic-waypoint",
    "PAXCOUNTER_APP": "meshtastic-paxcounter",
}


def is_meshtastic_topic(topic: str) -> bool:
    return topic.startswith(MESHTASTIC_PREFIX)


def topic_parts(topic: str) -> dict:
    """msh/<region>/2/e|c|json/<channel>/!<nodehex> → регион/канал/възел."""
    toks = topic.split("/")
    node = next((t for t in toks if t.startswith("!")), None)
    channel = None
    for i, t in enumerate(toks):
        if t in ("e", "c", "json") and i + 1 < len(toks) and not toks[i + 1].startswith("!"):
            channel = toks[i + 1]
            break
    return {"region": toks[1] if len(toks) > 1 else None, "channel": channel, "node": node}


def _get(doc, *paths):
    """Връща първото съществуващо поле по точен path — за snake/camel варианти."""
    for p in paths:
        cur = doc
        ok = True
        for part in p.split("."):
            if isinstance(cur, dict) and part in cur:
                cur = cur[part]
            else:
                ok = False
                break
        if ok and cur is not None:
            return cur
    return None


def _b64_text(value: str) -> str | None:
    try:
        return base64.b64decode(value, validate=True).decode("utf-8")
    except Exception:
        return None


# обратна карта име → номер (за JSON, където portnum идва като име)
PORTNUM_NUMS: dict[str, int] = {}  # попълва се под PORTNUM_ENUM (по-долу)
# плоският firmware JSON носи само "type": text|position|nodeinfo|…
_FLAT_TYPE_PORTNUM = {
    "TEXT": 1, "POSITION": 3, "NODEINFO": 4, "ROUTING": 5, "ADMIN": 6,
    "WAYPOINT": 8, "TELEMETRY": 67, "TRACEROUTE": 70, "NEIGHBORINFO": 71,
    "MAPREPORT": 73,
}

HOP_FIELDS = ("to", "hop_start", "hop_limit", "via_mqtt", "rx_time",
              "relay_node", "next_hop", "want_ack", "portnum_num", "size", "bitfield", "unknown_port", "pki")


def _u32(v) -> int | None:
    """int/ -1 → беззнаков 32-битов; не-число → None."""
    if isinstance(v, bool) or not isinstance(v, int):
        return None
    return v & 0xFFFFFFFF if v < 0 or v > 0xFFFFFFFF else v


def _small(v, hi: int = 255) -> int | None:
    if isinstance(v, bool) or not isinstance(v, int) or v < 0 or v > hi:
        return None
    return v


def payload_fingerprint(data: bytes | None) -> str | None:
    """Ф7: кратък отпечатък на вътрешния payload (за откриване на „един (from,id) с
    различно съдържание"). Еднакъв за JSON и protobuf пътя — хешира се самият payload."""
    if not data:
        return None
    import hashlib
    return hashlib.blake2b(data, digest_size=8).hexdigest()


def _json_payload_bytes(decoded: dict) -> bytes | None:
    pl = decoded.get("payload")
    if isinstance(pl, str) and pl:
        try:
            return base64.b64decode(pl, validate=True)
        except Exception:
            return pl.encode("utf-8", "replace")
    t = decoded.get("text")
    if isinstance(t, str) and t:
        return t.encode("utf-8", "replace")
    return None


def _unknown_port(name: str, num: int | None):
    """№26: портът не е в таблицата (PORTNUM_ENUM) → число (или име, ако е в стила на фърмуера
    `…_APP`/`…_PLUGIN`); иначе None. Плоските типове („text“, „position“…) не са непознати."""
    if num is not None:
        return num if num > 0 and num not in PORTNUM_ENUM else None
    n = (name or "").strip().upper()
    if n and (n.endswith("_APP") or n.endswith("_PLUGIN")) and n not in PORTNUM_NUMS:
        return n[:40]
    return None


def _json_meta(doc: dict, pkt: dict, decoded: dict, portnum: str) -> dict:
    """to / hop_start / hop_limit / via_mqtt / rx_time / relay_node / next_hop /
    want_ack / числов portnum / размер на payload от JSON плика (snake+camel)."""
    def g(*names):
        for n in names:
            if n in pkt:
                return pkt[n]
        return None

    m: dict = dict.fromkeys(HOP_FIELDS)
    to = g("to")
    m["to"] = 0xFFFFFFFF if to == -1 else _u32(to)
    m["hop_start"] = _small(g("hop_start", "hopStart"))
    m["hop_limit"] = _small(g("hop_limit", "hopLimit"))
    if m["hop_limit"] is None and m["hop_start"] is not None:
        away = g("hops_away", "hopsAway")  # плосък формат: hop_limit = start - away
        if _small(away) is not None and away <= m["hop_start"]:
            m["hop_limit"] = m["hop_start"] - away
    vm = g("via_mqtt", "viaMqtt")
    m["via_mqtt"] = vm if isinstance(vm, bool) else None
    wa = g("want_ack", "wantAck")
    m["want_ack"] = wa if isinstance(wa, bool) else None
    rt = g("rx_time", "rxTime", "timestamp")
    m["rx_time"] = _u32(rt) if isinstance(rt, int) and rt > 0 else None
    m["relay_node"] = _small(g("relay_node", "relayNode"))
    m["next_hop"] = _small(g("next_hop", "nextHop"))
    num = None
    if portnum.isdigit():
        num = int(portnum)
    elif portnum in PORTNUM_NUMS:
        num = PORTNUM_NUMS[portnum]
    elif portnum.replace("_", "") in _FLAT_TYPE_PORTNUM:
        num = _FLAT_TYPE_PORTNUM[portnum.replace("_", "")]
    m["portnum_num"] = num
    m["unknown_port"] = _unknown_port(portnum, num)
    size = None
    pl = decoded.get("payload")
    if isinstance(pl, str):
        try:
            size = len(base64.b64decode(pl, validate=True))
        except Exception:
            size = len(pl.encode("utf-8", "replace"))
    elif isinstance(decoded.get("text"), str):
        size = len(decoded["text"].encode("utf-8", "replace"))
    elif isinstance(doc.get("payload"), str):
        size = len(doc["payload"].encode("utf-8", "replace"))
    m["size"] = size
    bf = decoded.get("bitfield")
    m["bitfield"] = _u32(bf) if isinstance(bf, int) and not isinstance(bf, bool) else None
    return m


def _json_map_report(decoded: dict) -> dict | None:
    """MAP_REPORT от готови JSON полета (map_report.* / mapReport.*)."""
    mr: dict = {}
    for dst, paths in (
            ("long_name", ("map_report.long_name", "mapReport.longName")),
            ("short_name", ("map_report.short_name", "mapReport.shortName")),
            ("firmware", ("map_report.firmware_version", "mapReport.firmwareVersion")),
            ("region", ("map_report.region", "mapReport.region")),
            ("modem_preset", ("map_report.modem_preset", "mapReport.modemPreset")),
            ("hw_model", ("map_report.hw_model", "mapReport.hwModel")),
            ("role", ("map_report.role", "mapReport.role")),
            ("alt", ("map_report.altitude", "mapReport.altitude")),
            ("num_online", ("map_report.num_online_local_nodes", "mapReport.numOnlineLocalNodes")),
    ):
        v = _get(decoded, *paths)
        if isinstance(v, (str, int, float)) and not isinstance(v, bool) and v != "":
            mr[dst] = v
    lat_i = _get(decoded, "map_report.latitude_i", "mapReport.latitudeI")
    lng_i = _get(decoded, "map_report.longitude_i", "mapReport.longitudeI")
    if isinstance(lat_i, (int, float)) and isinstance(lng_i, (int, float)) and (lat_i or lng_i):
        mr["lat"], mr["lng"] = round(lat_i / 1e7, 6), round(lng_i / 1e7, 6)
    return mr or None


_FLAT_TYPES = {"text": "TEXT_MESSAGE_APP", "telemetry": "TELEMETRY_APP",
               "position": "POSITION_APP", "nodeinfo": "NODEINFO_APP"}


def _flat_decoded(doc: dict) -> dict:
    """Плосък JSON от firmware-а: {"type":"text","payload":{"text":..},"from":..,"id":..}
    → форма като decoded{} (portnum + text/telemetry/position/user). Празен dict,
    ако не е такъв формат (стойностите на portnum/type остават както досега)."""
    ftype = doc.get("type")
    port = _FLAT_TYPES.get(ftype.lower()) if isinstance(ftype, str) else None
    pl = doc.get("payload")
    if port is None or not isinstance(pl, (dict, str)):
        return {}
    d: dict = {"portnum": port}
    if isinstance(pl, str):
        if port == "TEXT_MESSAGE_APP":
            d["text"] = pl
        return d
    if port == "TEXT_MESSAGE_APP":
        if isinstance(pl.get("text"), str):
            d["text"] = pl["text"]
    elif port == "TELEMETRY_APP":
        d["telemetry"] = {"device_metrics": pl, "environment_metrics": pl}
    elif port == "POSITION_APP":
        d["position"] = pl
    elif port == "NODEINFO_APP":
        u = {}
        for dst, srcs in (("longName", ("longname", "long_name", "longName")),
                          ("shortName", ("shortname", "short_name", "shortName")),
                          ("id", ("id",))):
            for k in srcs:
                if isinstance(pl.get(k), str):
                    u[dst] = pl[k]
                    break
        d["user"] = u
    return d


def envelope_info(payload_text: str) -> dict | None:
    """JSON ServiceEnvelope → разпозната информация или None (не е JSON envelope).

    Поддържа плоския формат на firmware-а (sender/decoded на top level) и
    вложения proto3-JSON (packet.decoded). Връща: packet_type, text, battery,
    lat/lng (градуси), node_id, packet_id, snr/rssi, канал/gateway, decode_status,
    decode_error, decoder_id."""
    try:
        doc = json.loads(payload_text)
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(doc, dict):
        return None
    # вложен proto3-JSON: {packet:{from,id,rx_snr,decoded{...}}, channel_id, gateway_id}
    pkt = doc.get("packet") if isinstance(doc.get("packet"), dict) else doc
    decoded = pkt.get("decoded") if isinstance(pkt.get("decoded"), dict) else {}
    if not decoded:
        decoded = _flat_decoded(doc)   # №6: плосък JSON на firmware-а (type + payload{})
    portnum = str(
        decoded.get("portnum") or doc.get("type") or ""
    ).upper()
    if portnum.isdigit():  # proto3-JSON може да даде числото вместо името
        portnum = PORTNUM_ENUM.get(int(portnum), portnum)
    ptype = PORTNUM_TYPES.get(portnum)
    out = {
        "packet_type": ptype or (f"meshtastic-{portnum.lower()}" if portnum else None),
        "text": None,
        "battery": None,
        "lat": None,
        "lng": None,
        "node_id": None,
        "decode_status": "decoded",
        "decode_error": None,
        "decoder_id": "meshtastic-json",
        "packet_id": None,
        "snr": None,
        "rssi": None,
        "channel_id": doc.get("channel_id"),
        "gateway_id": doc.get("gateway_id"),
        "broadcast": None,
    }
    if isinstance(pkt.get("id"), int) and pkt["id"] > 0:
        out["packet_id"] = pkt["id"]
    for snr_key in ("rx_snr", "snr"):
        if isinstance(pkt.get(snr_key), (int, float)):
            out["snr"] = float(pkt[snr_key])
            break
    for rssi_key in ("rx_rssi", "rssi"):
        if isinstance(pkt.get(rssi_key), int):
            out["rssi"] = pkt[rssi_key]
            break
    to = pkt.get("to")
    out["broadcast"] = to in (0xFFFFFFFF, -1)
    out.update(_json_meta(doc, pkt, decoded, portnum))

    # N1b: ПОДАТЕЛ = MeshPacket.from (или изрично nodeId). Полето `sender` на
    # плоския JSON формат е ГЕЙТЪТ, който е качил пакета в MQTT, не подателят.
    node = _get(doc, "nodeId", "node_id") or (
        pkt.get("nodeId") if pkt is not doc else None
    )
    frm = pkt.get("from")
    if isinstance(frm, int) and not isinstance(frm, bool) and -2**31 <= frm < 2**32 and frm != 0 and not (
            isinstance(node, str) and node):
        node = f"!{frm & 0xFFFFFFFF:08x}"
    if isinstance(node, str) and node:
        out["node_id"] = node.lower() if node.startswith("!") else node
    sender = doc.get("sender")
    gw = out.get("gateway_id")
    if not (isinstance(gw, str) and gw.startswith("!")):
        if isinstance(sender, str) and sender.startswith("!"):
            out["gateway_id"] = sender.lower()
    elif isinstance(gw, str):
        out["gateway_id"] = gw.lower()

    if portnum.startswith("TEXT_MESSAGE"):
        text = decoded.get("text")
        if not isinstance(text, str) and isinstance(decoded.get("payload"), str):
            text = _b64_text(decoded["payload"])
        if isinstance(text, str):
            out["text"] = text
        else:
            out["decode_status"] = "partial"
            out["decode_error"] = "текстовото payload не е нито чисто, нито base64"

    if portnum == "TELEMETRY_APP":
        battery = _get(
            decoded,
            "telemetry.device_metrics.battery_level",
            "telemetry.deviceMetrics.batteryLevel",
        )
        if isinstance(battery, (int, float)):
            out["battery"] = battery
        else:
            out["decode_status"] = "partial"
            out["decode_error"] = "телеметрия без device_metrics (възможно е батар. модул)"
        # Ф11: допълнителни метрики за тригера mesh.telemetry (по желание; липса не е грешка)
        for key, paths in (
            ("voltage", ("telemetry.device_metrics.voltage", "telemetry.deviceMetrics.voltage")),
            ("channel_util", ("telemetry.device_metrics.channel_utilization",
                              "telemetry.deviceMetrics.channelUtilization")),
            ("air_util_tx", ("telemetry.device_metrics.air_util_tx",
                             "telemetry.deviceMetrics.airUtilTx")),
            ("uptime", ("telemetry.device_metrics.uptime_seconds",
                        "telemetry.deviceMetrics.uptimeSeconds")),
            ("temperature", ("telemetry.environment_metrics.temperature",
                             "telemetry.environmentMetrics.temperature")),
        ):
            v = _get(decoded, *paths)
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                out[key] = float(v)

    for src in ("position", "map_report", "mapReport"):
        lat_i = _get(decoded, f"{src}.latitude_i", f"{src}.latitudeI")
        lng_i = _get(decoded, f"{src}.longitude_i", f"{src}.longitudeI")
        if isinstance(lat_i, (int, float)) and isinstance(lng_i, (int, float)):
            out["lat"] = round(lat_i / 1e7, 6)
            out["lng"] = round(lng_i / 1e7, 6)
            break

    if portnum in ("NODEINFO_APP", "MAP_REPORT_APP"):
        # Т36: User protobuf-ът идва като base64 в decoded.payload (JSON
        # пликовете от публичните брокери) или готови полета user.*  —
        # без това регистърът на имената остава празен при JSON трафик.
        u = None
        for path in ("user.longName", "user.long_name"), ("user.shortName", "user.short_name"):
            v = _get(decoded, *path)
            if isinstance(v, str) and v.strip():
                u = u or {}
                u["long_name" if "long" in path[0] else "short_name"] = v.strip()[:64]
        uid = _get(decoded, "user.id")
        if u is not None and isinstance(uid, str) and uid.startswith("!"):
            u["id"] = uid.lower()
        raw_user = decoded.get("payload")
        if u is None and isinstance(raw_user, str) and raw_user:
            try:
                u = _parse_user(base64.b64decode(raw_user),
                                map_report=(portnum == "MAP_REPORT_APP"))
            except Exception:
                u = None
        if portnum == "MAP_REPORT_APP":
            mr = _json_map_report(decoded)
            if mr is None and isinstance(raw_user, str) and raw_user:
                try:
                    mr = parse_map_report(base64.b64decode(raw_user))
                except Exception:
                    mr = None
            if mr:
                out["map_report"] = mr
                if u is None and (mr.get("long_name") or mr.get("short_name")):
                    u = {k: mr[k] for k in ("long_name", "short_name") if mr.get(k)}
                    for k in ("hw_model", "role"):
                        if isinstance(mr.get(k), int) and not isinstance(mr.get(k), bool):
                            u[k] = mr[k]
        if u:
            out["user"] = u
        else:
            out["decode_status"] = "partial"
            out["decode_error"] = "NODEINFO без име (криптиран канал без PSK?)"

    if portnum == "POSITION_APP":
        alt = _get(decoded, "position.altitude")
        if isinstance(alt, (int, float)) and not isinstance(alt, bool):
            out["alt"] = int(alt)

    if portnum == "TRACEROUTE_APP":
        for key, paths in (("route", ("traceroute.route", "routeDiscovery.route", "route_discovery.route")),
                           ("route_back", ("traceroute.route_back", "traceroute.routeBack",
                                           "routeDiscovery.routeBack", "route_discovery.route_back"))):
            lst = _get(decoded, *paths)
            if isinstance(lst, list) and lst and all(isinstance(h, int) and h > 0 for h in lst):
                out[key] = [f"!{h & 0xFFFFFFFF:08x}" for h in lst]

    if portnum == "ROUTING_APP":
        # Т16 Касова бележка: Routing{route_request|route_reply|error_reason}
        # — ACK-ът носи request_id = ИД-ТО на оригиналния пакет → директен
        # JOIN входящ пакет ↔ изпълнение (доставено/без следа). Работи и за
        # криптирани канали (метаданно ниво: типа/ID-тата са видими).
        rid = _get(decoded, "routing.route_reply.request_id",
                   "routing.route_request.request_id",
                   "routing.error_reason.request_id",
                   "routing.request_id", "routing.route_reply", "routing.route_request")
        if isinstance(rid, int) and rid > 0:
            out["ack_request_id"] = rid
            reason = _get(decoded, "routing.error_reason.error_reason",
                          "routing.error_reason")
            out["ack_error_reason"] = reason if isinstance(reason, str) else None

    if portnum == "NEIGHBORINFO_APP":
        # NeighborInfo{neighbors:[{node_id, snr}]} — кой кого чува (топология)
        raw = _get(decoded, "neighborinfo.neighbors", "neighborInfo.neighbors",
                   "neighbors")
        neighbors = []
        if isinstance(raw, list):
            for nb in raw:
                if not isinstance(nb, dict):
                    continue
                nid = _get(nb, "node_id", "nodeId")
                snr = nb.get("snr")
                if isinstance(nid, int):
                    neighbors.append({
                        "node": f"!{nid:08x}",
                        "snr": round(float(snr), 1)
                        if isinstance(snr, (int, float)) else None,
                    })
        if neighbors:
            out["neighbors"] = neighbors
        else:
            out["decode_status"] = "partial"
            out["decode_error"] = "neighborinfo без разпознати съседи"

    if portnum == "ROUTING_APP":
        # RouteDiscovery{route:[node_id]} — маршрут при traceroute/next-hop
        route = _get(decoded, "routing.route_reply.route",
                     "routing.routeReply.route")
        if isinstance(route, list) and route and all(
                isinstance(h, int) and h > 0 for h in route):
            out["route"] = [f"!{h:08x}" for h in route]

    out["payload_hash"] = payload_fingerprint(_json_payload_bytes(decoded))
    out["payload_form"] = "clear"
    if out["packet_type"] is None:
        return None
    return out


# ---------- protobuf ServiceEnvelope — минимален wire парсер (3b, ADR-005) ----------
# Официалните .proto дефиниции са с полета: ServiceEnvelope{1 packet, 2 channel_id,
# 3 gateway_id}; MeshPacket{1 from(f32), 2 to(f32), 3 channel, 4 id, 6 rx_snr(f32),
# 7 rx_rssi, 12 decoded}; Data{1 portnum, 2 payload}; Position{1 latitude_i,
# 2 longitude_i, 3 altitude}; Telemetry{1 time, 2 device_metrics, 3 environment_metrics};
# DeviceMetrics{1 battery_level, 2 voltage, 3 channel_utilization, 4 air_util_tx,
# 5 uptime_seconds} (telemetry.proto, проверено 11.11.2026). Парсерът е умишлено минимален — без protobuf зависимост.

import struct

PORTNUM_ENUM = {
    # автентичните номера от firmware protobufs (portnums.pb.h, 2.6+):
    # TELEMETRY=67, NEIGHBORINFO=71, TRACEROUTE=70, MAP_REPORT=73 …
    1: "TEXT_MESSAGE_APP", 2: "REMOTE_HARDWARE_APP", 3: "POSITION_APP",
    4: "NODEINFO_APP", 5: "ROUTING_APP", 6: "ADMIN_APP",
    7: "TEXT_MESSAGE_COMPRESSED_APP", 8: "WAYPOINT_APP", 9: "AUDIO_APP",
    10: "DETECTION_SENSOR_APP", 11: "ALERT_APP", 12: "KEY_VERIFICATION_APP",
    13: "REMOTE_SHELL_APP", 32: "REPLY_APP", 33: "IP_TUNNEL_APP",
    34: "PAXCOUNTER_APP", 64: "SERIAL_APP", 65: "STORE_FORWARD_APP",
    66: "RANGE_TEST_APP", 67: "TELEMETRY_APP", 68: "ZPS_APP",
    69: "SIMULATOR_APP", 70: "TRACEROUTE_APP", 71: "NEIGHBORINFO_APP",
    72: "ATAK_PLUGIN", 73: "MAP_REPORT_APP", 74: "POWERSTRESS_APP",
}
PORTNUM_NUMS.update({v: k for k, v in PORTNUM_ENUM.items()})


def _read_varint(buf: bytes, i: int) -> tuple[int, int]:
    result = 0
    shift = 0
    while i < len(buf):
        b = buf[i]
        result |= (b & 0x7F) << shift
        i += 1
        if not b & 0x80:
            return result, i
        shift += 7
        if shift > 63:
            raise ValueError("varint твърде дълъг")
    raise ValueError("varint без край")


def _parse_fields(buf: bytes):
    """Итерира (field_no, wire_type, value). value: int за varint, bytes за LEN,
    int за fixed32/64."""
    i = 0
    while i < len(buf):
        tag, i = _read_varint(buf, i)
        field_no, wire = tag >> 3, tag & 0x07
        if wire == 0:
            value, i = _read_varint(buf, i)
        elif wire == 1:  # fixed64
            value = struct.unpack("<Q", buf[i:i + 8])[0]
            i += 8
        elif wire == 2:  # length-delimited
            ln, i = _read_varint(buf, i)
            if i + ln > len(buf):
                raise ValueError("LEN отвъд буфера")
            value = buf[i:i + ln]
            i += ln
        elif wire == 5:  # fixed32
            value = struct.unpack("<I", buf[i:i + 4])[0]
            i += 4
        else:
            raise ValueError(f"неподдържан wire type {wire}")
        yield field_no, wire, value


def _as_i32(v: int) -> int:
    """int32 поле, прочетено като 64-битов varint (protobuf sign-разширява
    отрицателните int32 до 64 бита) → истинската стойност."""
    v &= 0xFFFFFFFF
    return v - 0x100000000 if v > 0x7FFFFFFF else v


def _fixed_list(v) -> list[int]:
    """repeated fixed32/uint32 — запакетирано (LEN) или единичен елемент."""
    if isinstance(v, bytes):
        return [struct.unpack("<I", v[i:i + 4])[0] for i in range(0, len(v) - len(v) % 4, 4)]
    return [v] if isinstance(v, int) else []


def parse_map_report(inner: bytes) -> dict | None:
    """Ф6: MapReport (mqtt.proto): 1 long_name, 2 short_name, 3 role, 4 hw_model,
    5 firmware_version, 6 region, 7 modem_preset, 8 has_default_channel,
    9 latitude_i (sfixed32), 10 longitude_i (sfixed32), 11 altitude, 12 position_precision,
    13 num_online_local_nodes. Връща плосък dict (само наличните полета) или None."""
    out: dict = {}
    try:
        fields = list(_parse_fields(inner))
    except (ValueError, OverflowError, IndexError):
        return None
    lat = lng = None
    for f, w, v in fields:
        if f in (1, 2, 5) and isinstance(v, bytes):
            try:
                txt = v.decode("utf-8").replace(chr(0), "").strip()
            except UnicodeDecodeError:
                continue
            if txt:
                out[{1: "long_name", 2: "short_name", 5: "firmware"}[f]] = txt[:64]
        elif f == 3 and isinstance(v, int):
            out["role"] = v
        elif f == 4 and isinstance(v, int):
            out["hw_model"] = v
        elif f == 6 and isinstance(v, int):
            out["region"] = v
        elif f == 7 and isinstance(v, int):
            out["modem_preset"] = v
        elif f == 9 and isinstance(v, int):
            lat = _as_i32(v)
        elif f == 10 and isinstance(v, int):
            lng = _as_i32(v)
        elif f == 11 and isinstance(v, int):
            out["alt"] = _as_i32(v)
        elif f == 12 and isinstance(v, int):
            out["position_precision"] = v
        elif f == 13 and isinstance(v, int):
            out["num_online"] = v
    if lat is not None and lng is not None and (lat or lng):
        out["lat"] = round(lat / 1e7, 6)
        out["lng"] = round(lng / 1e7, 6)
    return out or None


def _parse_route_discovery(inner: bytes) -> dict:
    """RouteDiscovery{1 route, 2 snr_towards, 3 route_back, 4 snr_back} (fixed32 списъци)."""
    r: dict = {}
    for f, _w, v in _parse_fields(inner):
        if f == 1:
            r.setdefault("route", []).extend(_fixed_list(v))
        elif f == 3:
            r.setdefault("route_back", []).extend(_fixed_list(v))
    return r


def _parse_user(inner: bytes, map_report: bool = False) -> dict | None:
    """User protobuf (meshtastic.mesh.User): 2 long_name, 3 short_name,
    5 hw_model (varint), 7 role (varint), 8 public_key (bytes → sha256
    fingerprint, показани първите 4 байта). MapReport (map протокола) има
    СВОЯ номерация: 1 long_name, 2 short_name, 3 role, 4 hw_model —
    map_report=True превключва схемата. None ако няма нито едно име."""
    import struct as _s  # локално — модулът го ползва само тук при нужда
    out: dict = {}
    try:
        fields = list(_parse_fields(inner))
    except (ValueError, OverflowError, IndexError):
        return None  # осакатен varint/структура — честно „няма име"
    f_long = 1 if map_report else 2
    f_short = 2 if map_report else 3
    f_role = 3 if map_report else 7   # mqtt.proto MapReport: role=3, hw_model=4 (Ф6: поправени)
    f_hw = 4 if map_report else 5
    for f, _w, v in fields:
        if f in (f_long, f_short) and isinstance(v, bytes):
            try:
                txt = v.decode("utf-8").replace(chr(0), "").strip()
            except UnicodeDecodeError:
                continue
            if txt:
                out["long_name" if f == f_long else "short_name"] = txt[:64]
        elif f == 1 and not map_report and isinstance(v, bytes):
            # User.id ("!xxxxxxxx") — за проверката user.id == from (id_mismatch)
            try:
                uid = v.decode("utf-8").replace(chr(0), "").strip().lower()
            except UnicodeDecodeError:
                continue
            if uid.startswith("!"):
                out["id"] = uid[:16]
        elif f == f_hw and isinstance(v, int):
            out["hw_model"] = v
        elif f == f_role and isinstance(v, int):
            out["role"] = v
        elif f == 8 and isinstance(v, bytes) and len(v) >= 4:
            out["pubkey_fp"] = hashlib.sha256(v).hexdigest()[:8]
    if not (out.get("long_name") or out.get("short_name")):
        return None
    # proto3 не праща нулите: липсваща роля в пакет с име = CLIENT (0), не „неизвестна“
    out.setdefault("role", 0)
    return out


# --- Т36 срез 2: PSK декрипция (ADR-007) ------------------------------------
# Източници: firmware CryptoEngine.cpp (nonce = packetId uint64 LE [0..7] +
# fromNode uint32 LE [8..11] + 4 нули; CTR с 4-байтов каунтер = последните
# 4 байта на IV; key 16B → AES-128, 32B → AES-256) и Channels.cpp (1-байтов
# PSK с индекс N се разширява до дефолтния ключ, последен байт += N-1).
# Официалният ключ зад „AQ==“ (firmware Channels.h, defaultpsk; base64 1PG7OiApB1nwvP+rz05pAQ==). Публичен е.
DEFAULT_PSK = bytes.fromhex("d4f1bb3a20290759f0bcffabcf4e6901")


def expand_psk(raw: bytes) -> bytes | None:
    """1-байтов PSK (индекс) → реален ключ; 16/32B → директно; празно → None.
    Индекс 0 = изключено криптиране; N > 1 = дефолтният ключ с последен
    байт повдигнат с N-1 (Channel.cpp::getKey)."""
    if len(raw) == 1:
        idx = raw[0]
        if idx == 0:
            return None
        key = bytearray(DEFAULT_PSK)
        key[-1] = (key[-1] + idx - 1) & 0xFF
        return bytes(key)
    if len(raw) in (16, 32):
        return raw
    return None


def decrypt_mesh_payload(key: bytes, from_id: int, pkt_id: int,
                         encrypted: bytes, extra_nonce: int = 0) -> bytes | None:
    """AES-CTR декрипция на MeshPacket.encrypted. None при крипто грешка
    (грешният ключ НЕ е изключение — просто дава смислен protobuf или не)."""
    if not key or from_id is None or pkt_id is None or not encrypted:
        return None
    try:
        nonce = pkt_id.to_bytes(8, "little") + (from_id & 0xFFFFFFFF).to_bytes(4, "little") + b"\x00" * 4
        if extra_nonce:
            nonce = nonce[:4] + (extra_nonce & 0xFFFFFFFF).to_bytes(4, "little") + nonce[8:]
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
        # CryptoLib CTR(setCounterSize(4)) брои само последните 4 байта от IV —
        # еквивалентно на пълно 16-байтово BE каунър-блоково нарастване,
        # докато горните 12 байта не прелеят (при ≤256B payload — никога)
        c = Cipher(algorithms.AES(key), modes.CTR(nonce))
        return c.decryptor().update(encrypted)
    except Exception:
        return None


def _plausible_data(clear: bytes) -> bool:
    """Декриптираният Data е годен само ако се разчита и portnum е познат."""
    try:
        port = None
        for f, _w, v in _parse_fields(clear):
            if f == 1:
                port = v
    except Exception:
        return False
    return isinstance(port, int) and port in PORTNUM_ENUM


class KeyBag:
    """Торба с всички известни ключове (фабричен AQ==, ключовете от настройка
    'psk', свои ключове 'psk_extra'). Затворен пакет, чийто канал няма ключ или
    ключът не го отваря, се пробва с ключовете от торбата (най-много `limit`).
    Научена карта channel_id → ключ и „не се отваря" за `closed_ttl` секунди
    пестят CPU; пълнят се само при успех/неуспех на реални пакети."""

    def __init__(self, limit: int = 8, closed_ttl: float = 1800.0):
        self.limit = max(1, int(limit))
        self.closed_ttl = float(closed_ttl)
        self.keys: list[tuple[str, bytes]] = []      # (име, expand-нат ключ)
        self.reset()

    def set_keys(self, keys: list[tuple[str, bytes]]) -> None:
        seen: set[bytes] = set()
        out = []
        for name, k in keys:
            if k and k not in seen:
                seen.add(k)
                out.append((name, k))
        self.keys = out
        self.reset()

    def reset(self) -> None:
        self.learned: dict[str, bytes] = {}
        self.closed: dict[str, float] = {}           # channel_id → до кога (monotonic)
        self.attempts = 0
        self.opened = 0
        self.opened_by_bag = 0
        self.channel_hits: dict[str, int] = {}
        self.channel_key: dict[str, str] = {}        # channel_id → име на ключа
        self.key_hits: dict[str, int] = {}

    def is_closed(self, channel: str) -> bool:
        import time
        until = self.closed.get(channel)
        if until is None:
            return False
        if until > time.monotonic():
            return True
        self.closed.pop(channel, None)
        return False

    def name_of(self, key: bytes) -> str:
        for n, k in self.keys:
            if k == key:
                return n
        return "канал"

    def stats(self) -> dict:
        import time
        now = time.monotonic()
        return {"attempts": self.attempts, "opened": self.opened,
                "channels_opened_by_bag": self.opened_by_bag,
                "learned_channels": len(self.learned),
                "closed_channels": sum(1 for u in self.closed.values() if u > now),
                "keys": len(self.keys), "limit": self.limit,
                "closed_minutes": round(self.closed_ttl / 60, 1)}


def _open_with_bag(bag: KeyBag, channel: str, first_key: bytes | None,
                   from_id, pkt_id, encrypted: bytes) -> bytes | None:
    """Пробва ключа на канала, после научения, после торбата. None = не се отваря."""
    ch = channel or ""
    if ch and ch not in bag.learned and bag.is_closed(ch):
        return None
    tried: list[bytes] = []

    def attempt(key: bytes | None, from_bag: bool) -> bytes | None:
        if not key or key in tried:
            return None
        tried.append(key)
        bag.attempts += 1
        clear = decrypt_mesh_payload(key, from_id, pkt_id, encrypted)
        if clear is None or not _plausible_data(clear):
            return None
        bag.opened += 1
        nm = bag.name_of(key)
        bag.key_hits[nm] = bag.key_hits.get(nm, 0) + 1
        if ch:
            if from_bag and ch not in bag.learned:
                bag.opened_by_bag += 1
            bag.learned[ch] = key
            bag.channel_key[ch] = nm
            bag.channel_hits[ch] = bag.channel_hits.get(ch, 0) + 1
        return clear

    clear = attempt(bag.learned.get(ch), False) if ch else None
    if clear is None:
        clear = attempt(first_key, False)
    if clear is None:
        for _n, k in bag.keys:
            if len(tried) >= bag.limit:
                break
            clear = attempt(k, True)
            if clear is not None:
                break
    if clear is None and tried and ch and ch not in bag.learned:
        import time
        bag.closed[ch] = time.monotonic() + bag.closed_ttl   # не се отваря — не пробвай пак
    return clear


def decode_envelope_protobuf(payload: bytes, psk_map: dict | None = None,
                             key_bag: "KeyBag | None" = None) -> dict | None:
    """Бинарен ServiceEnvelope → същата форма като envelope_info.

    Поддържа ДВА wire формата на MeshPacket (полето Data смяна номера си в
    firmware 2.6 — автентична схема, потвърдена от реален трафик):
    - fw 2.6+: decoded=4, encrypted=5, id=6(f32), rx_time=7, rx_snr=8(f),
      rx_rssi=12(int32), hop_limit=9, hop_start=15
    - по-стари:  decoded=12, encrypted=13, id=4(varint), rx_snr=6(f),
      rx_rssi=7(int32)
    Разпознаването става по това къде седи LEN блокът Data. Криптиран пакет
    (само encrypted, без decoded) е честен „meshtastic-encrypted / partial“ —
    възел/id/SNR/RSSI се извличат, текст не може без PSK ключ.
    None ако изобщо не е ServiceEnvelope."""
    try:
        packet = channel_id = gateway_id = None
        for f, _w, v in _parse_fields(payload):
            if f == 1 and isinstance(v, bytes):
                packet = v
            elif f == 2 and isinstance(v, bytes):
                channel_id = v.decode("utf-8", "replace")
            elif f == 3 and isinstance(v, bytes):
                gateway_id = v.decode("utf-8", "replace")
        if packet is None:
            return None
        fields: dict[int, tuple[int, object]] = {}
        for f, w, v in _parse_fields(packet):
            fields.setdefault(f, (w, v))

        def fbytes(n: int) -> bytes | None:
            v = fields.get(n, (0, None))[1]
            return v if isinstance(v, bytes) else None

        def fint(n: int) -> int | None:
            v = fields.get(n, (0, None))[1]
            return v if isinstance(v, int) else None

        def ffloat(n: int) -> float | None:
            w, v = fields.get(n, (0, None))
            if w == 5 and isinstance(v, int):
                return struct.unpack("<f", struct.pack("<I", v))[0]
            return None

        data = encrypted = None
        was_encrypted = False
        if fbytes(4) is not None or fbytes(5) is not None:
            # firmware 2.6+ номерация (decoded=4, encrypted=5; при криптиран
            # канал поле 4 липсва — тогава се разпознава по encrypted на 5)
            data, encrypted = fbytes(4), fbytes(5)
            pkt_id = fint(6)
            snr = ffloat(8)
            rssi = fint(12)
        elif fbytes(12) is not None or fbytes(13) is not None:
            # по-стара номерация
            data, encrypted = fbytes(12), fbytes(13)
            pkt_id = fint(4)
            snr = ffloat(6)
            rssi = fint(7)
        else:
            return None  # нито decoded, нито encrypted — не е MeshPacket
        from_id = fint(1)
        to_id = fint(2)
        rssi = _as_i32(rssi) if rssi is not None else None
        # mesh.proto (проверен срещу master): rx_time=7 (fixed32), hop_limit=9,
        # want_ack=10, via_mqtt=14, hop_start=15, next_hop=18, relay_node=19.
        # Само за новата номерация (decoded=4); при старата тези полета не
        # са надеждни → None (честно „неизвестно").
        newfmt = fbytes(4) is not None or fbytes(5) is not None
        meta = dict.fromkeys(HOP_FIELDS)
        meta["to"] = to_id
        if newfmt:
            def _b(n):
                v = fint(n)
                return None if v is None else bool(v)
            meta["hop_limit"] = _small(fint(9))
            meta["hop_start"] = _small(fint(15))
            meta["want_ack"] = _b(10)
            meta["via_mqtt"] = _b(14)
            meta["rx_time"] = fint(7) or None
            meta["next_hop"] = _small(fint(18))
            meta["relay_node"] = _small(fint(19))
            # №27: личен пакет с PKI (MeshPacket.pki_encrypted=17); в темата каналът му е „PKI“ (не е проверено в
            # източник — затова се гледа и флагът). Такъв пакет е непрозрачен: не се опитва PSK разшифроване.
            meta["pki"] = bool(fint(17)) or (channel_id or "").upper() == "PKI"
        meta["size"] = len(encrypted) if encrypted is not None else None
        if data is None:
            if encrypted is not None:
                # Т36 срез 2: PSK декрипция (ADR-007) — ключът е по channel_id
                # на ServiceEnvelope; неуспехът остава честно partial
                key = None
                if meta.get("pki"):
                    return {
                        "packet_type": "meshtastic-encrypted",
                        "text": None, "battery": None, "lat": None, "lng": None,
                        "node_id": f"!{from_id:08x}" if from_id is not None else None,
                        "decode_status": "partial",
                        "decode_error": "лично съобщение с PKI — непрозрачно (разшифрова го само получателят)",
                        "decoder_id": "meshtastic-protobuf",
                        "packet_id": pkt_id, "snr": snr, "rssi": rssi,
                        "channel_id": channel_id, "gateway_id": gateway_id,
                        "broadcast": to_id == 0xFFFFFFFF,
                        **meta, "portnum_num": None,
                        "payload_hash": payload_fingerprint(encrypted), "payload_form": "enc",
                    }
                if psk_map and channel_id:
                    raw = psk_map.get(channel_id) or psk_map.get(channel_id.lower())
                    if isinstance(raw, str) and raw:
                        try:
                            key = expand_psk(base64.b64decode(raw))
                        except Exception:
                            key = None
                    elif isinstance(raw, (bytes, bytearray)):
                        key = expand_psk(bytes(raw))
                if key_bag is not None:
                    clear = _open_with_bag(key_bag, channel_id, key, from_id, pkt_id, encrypted)
                else:
                    clear = decrypt_mesh_payload(key, from_id, pkt_id, encrypted) if key else None
                    if clear is not None and not _plausible_data(clear):
                        clear = None   # грешен PSK → боклук, не „декриптиран" пакет (№2)
                if clear is not None:
                    # декриптирало е — продължи по НОРМАЛНИЯ път с data=clear
                    data = clear
                    was_encrypted = True
                else:
                    out = {
                        "packet_type": "meshtastic-encrypted",
                        "text": None, "battery": None, "lat": None, "lng": None,
                        "node_id": f"!{from_id:08x}" if from_id is not None else None,
                        "decode_status": "partial",
                        "decode_error": "криптиран канал — без PSK ключ съдържанието"
                                        " не се декодира (възел/id/SNR/RSSI са видими)",
                        "decoder_id": "meshtastic-protobuf",
                        "packet_id": pkt_id, "snr": snr, "rssi": rssi,
                        "channel_id": channel_id, "gateway_id": gateway_id,
                        "broadcast": to_id == 0xFFFFFFFF,
                        **meta, "portnum_num": None,
                        "payload_hash": payload_fingerprint(encrypted), "payload_form": "enc",
                    }
                    return out
        if data is None:
            return None  # нито decoded, нито encrypted — не е MeshPacket
        portnum = 0
        inner = None
        bitfield = None
        data_request_id = None
        for f, _w, v in _parse_fields(data):
            if f == 6 and isinstance(v, int) and not isinstance(v, bool):
                data_request_id = v & 0xFFFFFFFF   # Data.request_id (fixed32) — №7
            if f == 1:
                portnum = v
            elif f == 2 and isinstance(v, bytes):
                inner = v
            elif f == 9 and isinstance(v, int) and not isinstance(v, bool):
                bitfield = v & 0xFFFFFFFF  # Data.bitfield (fw 2.5+): бит 0 = ok_to_mqtt
        pname = PORTNUM_ENUM.get(portnum)
        unknown_port = None
        if pname is None:
            if not (isinstance(portnum, int) and portnum > 0):
                return None  # невалидна структура (няма portnum) — не се преструваме
            # №26: валиден, но непознат на таблицата порт — пакетът се пази и брои
            unknown_port = portnum
            pname = f"PORT_{portnum}"
        out = {
            "packet_type": PORTNUM_TYPES.get(pname, f"meshtastic-{pname.lower()}"),
            "text": None,
            "battery": None,
            "lat": None,
            "lng": None,
            "node_id": f"!{from_id:08x}" if from_id is not None else None,
            "decode_status": "decoded" if unknown_port is None else "partial",
            "decode_error": None if unknown_port is None else f"непознат порт {unknown_port} (само envelope)",
            "decoder_id": "meshtastic-protobuf+psk" if was_encrypted else "meshtastic-protobuf",
            "packet_id": pkt_id,
            "snr": snr,
            "rssi": rssi,
            "channel_id": channel_id,
            "gateway_id": gateway_id,
            "broadcast": to_id == 0xFFFFFFFF,
            **{**meta, "portnum_num": portnum, "bitfield": bitfield, "unknown_port": unknown_port,
               "size": len(inner) if inner is not None else 0},
            "payload_hash": payload_fingerprint(inner), "payload_form": "clear",
        }
        # вътрешният payload е чужд — грешка в него прави пакета partial, не
        # фатален (envelope-ът е валиден: тип/източник/id са вече извлечени)
        try:
            if pname == "TEXT_MESSAGE_APP" and inner is not None:
                try:
                    out["text"] = inner.decode("utf-8")
                except UnicodeDecodeError:
                    out["decode_error"] = "текстовото payload не е UTF-8"
                    out["decode_status"] = "partial"
            elif pname == "TELEMETRY_APP" and inner is not None:
                # Telemetry{1 device_metrics{1 battery_level, 2 voltage(f32)}};
                # EnvironmentMetrics и другите варианти не носят батерия
                device_metrics = None
                for f, _w, v in _parse_fields(inner):
                    # Telemetry{1 time(fixed32), 2 device_metrics, 3 environment_metrics, …}
                    # (проверено срещу telemetry.proto). f==1 с bytes е старият/тестов
                    # формат — запазен за обратна съвместимост (time никога не е bytes).
                    if f in (1, 2) and isinstance(v, bytes):
                        device_metrics = v
                    elif f == 3 and isinstance(v, bytes):  # Ф11: EnvironmentMetrics{1 temperature f32}
                        for ef, ew, ev in _parse_fields(v):
                            if ef == 1 and ew == 5:
                                out["temperature"] = struct.unpack("<f", struct.pack("<I", ev))[0]
                if device_metrics is not None:
                    for df, _dw, dv in _parse_fields(device_metrics):
                        if df == 1:
                            out["battery"] = dv
                        elif df == 2 and _dw == 5:
                            out["voltage"] = struct.unpack("<f", struct.pack("<I", dv))[0]
                        elif df == 3 and _dw == 5:  # channel_utilization (f32, %)
                            out["channel_util"] = struct.unpack("<f", struct.pack("<I", dv))[0]
                        elif df == 4 and _dw == 5:  # air_util_tx (f32, %)
                            out["air_util_tx"] = struct.unpack("<f", struct.pack("<I", dv))[0]
                        elif df == 5 and _dw == 0:  # uptime_seconds (uint32)
                            out["uptime"] = dv
                if out["battery"] is None:
                    out["decode_error"] = "телеметрия без device_metrics (възможно е батар. модул)"
                    out["decode_status"] = "partial"
            elif pname == "POSITION_APP" and inner is not None:
                # Position{1 latitude_i, 2 longitude_i, 3 altitude} — int32 ×1e7
                lat_i = lng_i = None
                for f, _w, v in _parse_fields(inner):
                    if f == 3 and isinstance(v, int):
                        out["alt"] = _as_i32(v)
                    if f in (1, 2) and isinstance(v, int):
                        if f == 1:
                            lat_i = _as_i32(v)
                        else:
                            lng_i = _as_i32(v)
                if isinstance(lat_i, int) and isinstance(lng_i, int):
                    out["lat"] = round(lat_i / 1e7, 6)
                    out["lng"] = round(lng_i / 1e7, 6)
                else:
                    out["decode_error"] = "позиция без координати"
                    out["decode_status"] = "partial"
            elif pname in ("NODEINFO_APP", "MAP_REPORT_APP"):
                # Т36: User{2 long_name, 3 short_name, 5 hw_model, 7 role,
                # 8 public_key} — номерата от generated user.pb.h. Plaintext
                # при канали без PSK (дефолтният AQ== не криптира); криптиран
                # канал без ключ → честно „без име", не грешка.
                user = (_parse_user(inner, map_report=(pname == "MAP_REPORT_APP"))
                        if inner is not None else None)
                if pname == "MAP_REPORT_APP" and inner is not None:
                    out["map_report"] = parse_map_report(inner)
                if user:
                    out["user"] = user
                else:
                    out["decode_error"] = ("NODEINFO без разпознаваем User "
                                           "(криптиран канал без PSK?)")
                    out["decode_status"] = "partial"
            elif pname == "NEIGHBORINFO_APP" and inner is not None:
                # NeighborInfo{1 node_id, 2 last_sent_by_id, 3 interval,
                # 4 repeated Neighbor{1 node_id, 2 snr(f32)}} — топология
                neighbors = []
                for f, _w, v in _parse_fields(inner):
                    if f != 4 or not isinstance(v, bytes):
                        continue
                    nid = snr = None
                    for nf, nw, nv in _parse_fields(v):
                        if nf == 1 and isinstance(nv, int):
                            nid = nv
                        elif nf == 2 and nw == 5:
                            snr = struct.unpack("<f", struct.pack("<I", nv))[0]
                    if nid is not None:
                        neighbors.append({
                            "node": f"!{nid:08x}",
                            "snr": round(snr, 1) if snr is not None else None,
                        })
                if neighbors:
                    out["neighbors"] = neighbors
                else:
                    out["decode_error"] = "neighborinfo без разпознати съседи"
                    out["decode_status"] = "partial"
            elif pname == "TRACEROUTE_APP" and inner is not None:
                rd = _parse_route_discovery(inner)
                if rd.get("route"):
                    out["route"] = [f"!{h:08x}" for h in rd["route"]]
                if rd.get("route_back"):
                    out["route_back"] = [f"!{h:08x}" for h in rd["route_back"]]
            elif pname == "ROUTING_APP":
                # Routing{1 route_request, 2 route_reply, 3 error_reason (varint)};
                # ACK-ът сочи оригинала с Data.request_id (поле 6, fixed32) — №7.
                # Празен Routing (error NONE) идва без payload → inner е None.
                route = None
                ack_reason = 0 if inner is not None or data_request_id else None
                for f, _w, v in (_parse_fields(inner) if inner is not None else ()):
                    if f in (1, 2) and isinstance(v, bytes):
                        hops = [hv for hf, _hw, hv in _parse_fields(v)
                                if hf == 1 and isinstance(hv, int) and hv > 0]
                        if len(hops) > 1:
                            route = [f"!{h:08x}" for h in hops]
                    elif f == 3 and isinstance(v, int) and not isinstance(v, bool):
                        ack_reason = v
                if data_request_id:
                    out["ack_request_id"] = data_request_id
                    out["ack_error_reason"] = ack_reason
                if route:
                    out["route"] = route
        except ValueError:
            out["decode_error"] = "вътрешният payload не се парсира като protobuf"
            out["decode_status"] = "partial"
        return out
    except (ValueError, struct.error):
        return None
