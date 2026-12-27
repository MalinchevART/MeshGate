"""Модулни тестове на Meshtastic разпознаването (docs/10-meshtastic-mqtt.md)."""

from app.ingest.mesh_decode import (
    envelope_info,
    is_meshtastic_topic,
    topic_parts,
)


def test_topic_detection_and_parts():
    assert is_meshtastic_topic("msh/EU_868/2/e/LongFast/!a4b1c2d3e4f5")
    assert not is_meshtastic_topic("mesh/emul/node1/up")
    parts = topic_parts("msh/emul/2/e/LongFast/!a4b1c2d3e4f5")
    assert parts == {"region": "emul", "channel": "LongFast", "node": "!a4b1c2d3e4f5"}
    # JSON вариант и старият /c/
    assert topic_parts("msh/US/2/json/admin/!abcd1234")["channel"] == "admin"
    assert topic_parts("msh/US/2/c/LongFast/!abcd1234")["channel"] == "LongFast"
    # тема без канал
    assert topic_parts("msh/US/2/map/")["channel"] is None


def _env(portnum, decoded_extra=None, **top):
    import json

    doc = {
        "id": 1, "timestamp": 1700000000, "to": -1, "from": 123456789,
        "sender": "!abcd1234", "channel": 0,
        "decoded": {"portnum": portnum, **(decoded_extra or {})},
        **top,
    }
    return json.dumps(doc)


def test_text_message_plain_and_base64():
    info = envelope_info(_env("TEXT_MESSAGE_APP", {"text": "здравей"}))
    assert info["packet_type"] == "meshtastic-text"
    assert info["text"] == "здравей"
    # N1b: подател = from (123456789 = 0x075bcd15); sender е гейтът
    assert info["node_id"] == "!075bcd15"
    assert info["gateway_id"] == "!abcd1234"

    import base64

    b64 = base64.b64encode("пакет от хълма".encode()).decode()
    info2 = envelope_info(_env("TEXT_MESSAGE_APP", {"payload": b64}))
    assert info2["text"] == "пакет от хълма"

    info3 = envelope_info(_env("TEXT_MESSAGE_APP", {"payload": "%%%"}))
    assert info3["decode_status"] == "partial"


def test_telemetry_battery_snake_and_camel():
    snake = envelope_info(_env("TELEMETRY_APP", {
        "telemetry": {"device_metrics": {"battery_level": 77}},
    }))
    assert snake["packet_type"] == "meshtastic-telemetry"
    assert snake["battery"] == 77

    camel = envelope_info(_env("TELEMETRY_APP", {
        "telemetry": {"deviceMetrics": {"batteryLevel": 12}},
    }))
    assert camel["battery"] == 12


def test_position_degrees():
    info = envelope_info(_env("POSITION_APP", {
        "position": {"latitude_i": 426977000, "longitude_i": 233219000},
    }))
    assert info["packet_type"] == "meshtastic-position"
    assert abs(info["lat"] - 42.6977) < 1e-4
    assert abs(info["lng"] - 23.3219) < 1e-4


def test_unknown_portnum_and_non_json():
    info = envelope_info(_env("PAXCOUNTER_APP", {"pax": 3}))
    assert info["packet_type"] == "meshtastic-paxcounter"
    assert envelope_info("не json") is None
    assert envelope_info('{"друго": 1}') is None


# ---------- 3b: бинарен protobuf ServiceEnvelope ----------

def _varint(n: int) -> bytes:
    out = b""
    while True:
        b = n & 0x7F
        n >>= 7
        out += bytes([b | (0x80 if n else 0)])
        if not n:
            return out


def _fld(no: int, wt: int) -> bytes:
    return _varint((no << 3) | wt)


def _pb_env(portnum: int, inner: bytes, from_id=0x2C1A5B3C, to=0xFFFFFFFF, pkt_id=77) -> bytes:
    data = _fld(1, 0) + _varint(portnum) + _fld(2, 2) + _varint(len(inner)) + inner
    pkt = (
        _fld(1, 5) + from_id.to_bytes(4, "little")
        + _fld(2, 5) + to.to_bytes(4, "little")
        + _fld(4, 0) + _varint(pkt_id)
        + _fld(12, 2) + _varint(len(data)) + data
    )
    return _fld(1, 2) + _varint(len(pkt)) + pkt


def test_protobuf_text_message_decoded_fully():
    from app.ingest.mesh_decode import decode_envelope_protobuf

    info = decode_envelope_protobuf(_pb_env(1, "пакет от реална мрежа".encode()))
    assert info["packet_type"] == "meshtastic-text"
    assert info["node_id"] == "!2c1a5b3c"
    assert info["text"] == "пакет от реална мрежа"
    assert info["packet_id"] == 77
    assert info["broadcast"] is True
    assert info["decoder_id"] == "meshtastic-protobuf"


def test_protobuf_telemetry_battery_full():
    from app.ingest.mesh_decode import decode_envelope_protobuf

    dm = _fld(1, 0) + _varint(81)  # DeviceMetrics.battery_level = 81
    tele = _fld(1, 2) + _varint(len(dm)) + dm  # Telemetry.device_metrics
    # TELEMETRY_APP = 67 (автентичният номер от firmware portnums)
    info = decode_envelope_protobuf(_pb_env(67, tele))
    assert info["packet_type"] == "meshtastic-telemetry"
    assert info["battery"] == 81
    assert info["decode_status"] == "decoded"


def test_protobuf_telemetry_environment_partial_and_garbage_none():
    from app.ingest.mesh_decode import decode_envelope_protobuf

    env_metrics = _fld(2, 2) + _varint(0)  # EnvironmentMetrics (без батерия)
    info = decode_envelope_protobuf(_pb_env(67, env_metrics))
    assert info["packet_type"] == "meshtastic-telemetry"
    assert info["decode_status"] == "partial"
    assert "без device_metrics" in info["decode_error"]
    # боклук не се преструва, че е envelope
    assert decode_envelope_protobuf(b"\xff\xfe\x99garbage") is None
    assert decode_envelope_protobuf(b"") is None


def _varint_i32(n: int) -> bytes:
    # protobuf кодира отрицателно int32 sign-extended до 64 бита
    return _varint(n if n >= 0 else n + (1 << 64))


def test_protobuf_position_with_negative_longitude():
    from app.ingest.mesh_decode import decode_envelope_protobuf

    inner = (
        _fld(1, 0) + _varint_i32(426977000)
        + _fld(2, 0) + _varint_i32(-233219000)
    )
    info = decode_envelope_protobuf(_pb_env(3, inner))
    assert info["packet_type"] == "meshtastic-position"
    assert abs(info["lat"] - 42.6977) < 1e-4
    assert abs(info["lng"] + 23.3219) < 1e-4
    assert info["decode_status"] == "decoded"


def test_protobuf_rssi_negative():
    from app.ingest.mesh_decode import decode_envelope_protobuf

    inner = b"pos"
    data = _fld(1, 0) + _varint(3) + _fld(2, 2) + _varint(len(inner)) + inner
    pkt = (
        _fld(1, 5) + (0x2C1A5B3C).to_bytes(4, "little")
        + _fld(7, 0) + _varint_i32(-102)
        + _fld(12, 2) + _varint(len(data)) + data
    )
    info = decode_envelope_protobuf(_fld(1, 2) + _varint(len(pkt)) + pkt)
    assert info["rssi"] == -102


def test_nested_proto3_json_envelope():
    """proto3-JSON форма: {packet:{from,id,rx_snr,decoded{...}}, channel_id, gateway_id}."""
    import json as _json

    doc = {
        "channel_id": "LongFast", "gateway_id": "gw-1",
        "packet": {
            "from": 739523260, "to": 4294967295, "id": 512,
            "rx_snr": 8.5, "rx_rssi": -97,
            "decoded": {"portnum": "TEXT_MESSAGE_APP", "text": "от вложен json"},
        },
    }
    info = envelope_info(_json.dumps(doc))
    assert info["packet_type"] == "meshtastic-text"
    assert info["text"] == "от вложен json"
    assert info["node_id"] == f"!{739523260:08x}"
    assert info["packet_id"] == 512
    assert info["snr"] == 8.5
    assert info["rssi"] == -97
    assert info["channel_id"] == "LongFast"
    assert info["gateway_id"] == "gw-1"
    assert info["broadcast"] is True


def test_flat_json_envelope_packet_id_and_broadcast():
    import json as _json

    doc = {
        "id": 99, "to": -1, "from": 123456789, "sender": "!abcd1234",
        "decoded": {"portnum": "POSITION_APP",
                    "position": {"latitude_i": 426977000, "longitude_i": 233219000}},
    }
    info = envelope_info(_json.dumps(doc))
    assert info["packet_id"] == 99
    assert info["broadcast"] is True
    assert abs(info["lat"] - 42.6977) < 1e-4


# ---------- 3b: дедупликация по packet id в ingest ----------

def test_mesh_duplicate_logic():
    from app.ingest.service import IngestService

    svc = IngestService(pool=None, bridge=None)
    mesh = {"packet_id": 55, "node_id": "!abcd1234"}

    # чисти входящи (local/bridge:*) → повторът се реже
    assert svc.mesh_duplicate("local", mesh) is False      # първо копие
    assert svc.mesh_deduped == 0
    assert svc.mesh_duplicate("local", mesh) is True       # повтор
    assert svc.mesh_deduped == 1
    assert svc.mesh_duplicate("bridge:7", mesh) is True     # друг мост, същият пакет

    # препращания от собствените правила са легитимни нови публикации
    assert svc.mesh_duplicate("routing:3", mesh) is False

    # без packet id няма какво да се дедупликира
    assert svc.mesh_duplicate("local", {"packet_id": None}) is False
    assert svc.mesh_duplicate("local", None) is False

    # различен възел със същото id е различен пакет (32-битовите id се въртят)
    assert svc.mesh_duplicate("local", {"packet_id": 55, "node_id": "!eeee1111"}) is False


# ---------- firmware 2.6+ wire формат + реални прихванати пакети ----------

def _pb_env_v2(portnum: int, inner: bytes, from_id=0x2C1A5B3C, pkt_id=0xA1B2C3D4,
               snr_bits=0x41700000, rssi=-106) -> bytes:
    """Нова номерация: decoded=4, id=6 (fixed32), rx_snr=8 (float),
    rx_rssi=12 (int32, sign-extended varint)."""
    import struct as _s

    data = _fld(1, 0) + _varint(portnum) + _fld(2, 2) + _varint(len(inner)) + inner
    pkt = (
        _fld(1, 5) + from_id.to_bytes(4, "little")
        + _fld(2, 5) + (0xFFFFFFFF).to_bytes(4, "little")
        + _fld(4, 2) + _varint(len(data)) + data
        + _fld(6, 5) + pkt_id.to_bytes(4, "little")
        + _fld(8, 5) + _s.pack("<I", snr_bits)
        + _fld(12, 0) + _varint_i32(rssi)
    )
    return _fld(1, 2) + _varint(len(pkt)) + pkt


def test_protobuf_v2_text_message_and_snr():
    from app.ingest.mesh_decode import decode_envelope_protobuf

    info = decode_envelope_protobuf(_pb_env_v2(1, "нов формат".encode()))
    assert info["packet_type"] == "meshtastic-text"
    assert info["text"] == "нов формат"
    assert info["node_id"] == "!2c1a5b3c"
    assert info["packet_id"] == 0xA1B2C3D4
    assert abs(info["snr"] - 15.0) < 0.1
    assert info["rssi"] == -106
    assert info["decode_status"] == "decoded"


def test_protobuf_v2_telemetry_battery():
    from app.ingest.mesh_decode import decode_envelope_protobuf

    dm = _fld(1, 0) + _varint(64)
    tele = _fld(1, 2) + _varint(len(dm)) + dm
    info = decode_envelope_protobuf(_pb_env_v2(67, tele))
    assert info["packet_type"] == "meshtastic-telemetry"
    assert info["battery"] == 64
    assert info["decode_status"] == "decoded"


# ---------- топология: NeighborInfo (71) и Routing route_reply ----------

def test_neighborinfo_json_flat_and_camel():
    info = envelope_info(_env("NEIGHBORINFO_APP", {
        "neighborinfo": {
            "node_id": 123456789,
            "neighbors": [
                {"node_id": 739523260, "snr": -9.24},
                {"nodeId": 111111, "snr": 5.5},
                {"node_id": "не-число"},  # боклук се прескача
            ],
        },
    }))
    assert info["packet_type"] == "meshtastic-neighbor"
    assert info["neighbors"][0] == {"node": f"!{739523260:08x}", "snr": -9.2}
    assert info["neighbors"][1]["node"] == f"!{111111:08x}"
    assert len(info["neighbors"]) == 2
    assert info["decode_status"] == "decoded"

    # празен neighborinfo → честен partial
    empty = envelope_info(_env("NEIGHBORINFO_APP", {"neighborinfo": {}}))
    assert empty["decode_status"] == "partial"
    assert "съседи" in empty["decode_error"]


def test_neighborinfo_protobuf_v2():
    import struct as _s
    from app.ingest.mesh_decode import decode_envelope_protobuf

    def _nb(nid: int, snr: float) -> bytes:
        return (_fld(1, 0) + _varint(nid)
                + _fld(2, 5) + _s.pack("<I", _s.unpack("<I", _s.pack("<f", snr))[0]))

    n1, n2 = 0x2C1A5B3C, 0x12345678
    inner = (
        _fld(1, 0) + _varint(0x2C1A5B3C)
        + _fld(4, 2) + _varint(len(_nb(n1, -7.5))) + _nb(n1, -7.5)
        + _fld(4, 2) + _varint(len(_nb(n2, 3.0))) + _nb(n2, 3.0)
    )
    info = decode_envelope_protobuf(_pb_env_v2(71, inner))
    assert info["packet_type"] == "meshtastic-neighbor"
    assert info["node_id"] == f"!{0x2C1A5B3C:08x}"
    assert info["neighbors"] == [
        {"node": f"!{n1:08x}", "snr": -7.5},
        {"node": f"!{n2:08x}", "snr": 3.0},
    ]
    assert info["decode_status"] == "decoded"


def test_routing_route_reply_protobuf():
    from app.ingest.mesh_decode import decode_envelope_protobuf

    # RouteDiscovery{route=1: [hop1, hop2]} в Routing.route_reply=2
    route = _fld(1, 0) + _varint(0x2C1A5B3C) + _fld(1, 0) + _varint(0x12345678)
    inner = _fld(2, 2) + _varint(len(route)) + route
    info = decode_envelope_protobuf(_pb_env_v2(5, inner))
    assert info["packet_type"] == "meshtastic-routing"
    assert info["route"] == [f"!{0x2C1A5B3C:08x}", f"!{0x12345678:08x}"]


# реални прихванати пакети от mqtt.meshtastic.vip (мост BG-Mesh, 2026-10-17):
# криптирани канали Bulgaria/Sofia — без PSK ключ, но възел/id/SNR/RSSI се виждат
REAL_ENCRYPTED_V2 = [
    ("0a550d70361eb815ffffffff18252a231b6ba86b0733703c9602a60d5146b2311138d10a44ae2a"
     "b7530cb810da5df35f173fc635b21d70933d43b2d36a4500005841480260e1ffffffffffffffff01"
     "7802980170a80101120842756c67617269611a09216261366137663634",
     "!b81e3670", "Bulgaria", 13.5, -31),
    ("0a8b010d043f3bb015ffffffff18502a587219d3a5f739ce170583b4926a27b904002c9f48cf05"
     "cace2b66f9f8767b8d0bcae4c8bf12f045b38bd8fc5ad0d91bae20b578241f42de7de73658a78f6"
     "9e7c4b47afca2f7dc5583712cc15b903b25e88b20dea45b01b9563509748d623d3cb2d36a450000"
     "c0bf48026096ffffffffffffffff0178029801e401a801011205536f6669611a09213164653964633030",
     "!b03b3f04", "Sofia", -1.5, -106),
]


def test_real_encrypted_packets_recognized():
    from app.ingest.mesh_decode import decode_envelope_protobuf

    for hx, node, channel, snr, rssi in REAL_ENCRYPTED_V2:
        info = decode_envelope_protobuf(bytes.fromhex(hx))
        assert info is not None, hx[:20]
        assert info["packet_type"] == "meshtastic-encrypted", info
        assert info["node_id"] == node, info
        assert info["channel_id"] == channel, info
        assert info["decode_status"] == "partial"
        assert info["snr"] == snr, info
        assert info["rssi"] == rssi, info
        assert info["packet_id"], info


# ---------- Ф0b N1/N1b: подател (from) ≠ гейт (sender / gateway_id) ----------

def test_json_sender_is_gateway_not_sender_node():
    import json as _json

    doc = {"id": 5, "to": -1, "from": 0x11223344, "sender": "!AABBCCDD",
           "decoded": {"portnum": "TEXT_MESSAGE_APP", "text": "x"}}
    info = envelope_info(_json.dumps(doc))
    assert info["node_id"] == "!11223344"
    assert info["gateway_id"] == "!aabbccdd"


def test_json_explicit_nodeid_wins_and_no_from_leaves_none():
    import json as _json

    d1 = {"nodeId": "!0000ABCD", "sender": "!aabbccdd",
          "decoded": {"portnum": "TEXT_MESSAGE_APP", "text": "x"}}
    assert envelope_info(_json.dumps(d1))["node_id"] == "!0000abcd"
    d2 = {"sender": "!aabbccdd", "decoded": {"portnum": "TEXT_MESSAGE_APP", "text": "x"}}
    i2 = envelope_info(_json.dumps(d2))
    assert i2["node_id"] is None and i2["gateway_id"] == "!aabbccdd"


def test_nested_json_envelope_gateway_separate_from_from():
    import json as _json

    doc = {"packet": {"from": 0x01020304, "id": 9, "to": -1,
                      "decoded": {"portnum": "TEXT_MESSAGE_APP", "text": "hi"}},
           "channel_id": "LongFast", "gateway_id": "!deadbeef"}
    info = envelope_info(_json.dumps(doc))
    assert info["node_id"] == "!01020304"
    assert info["gateway_id"] == "!deadbeef"


def test_protobuf_envelope_gateway_id_separate_from_sender():
    from app.ingest.mesh_decode import decode_envelope_protobuf

    raw = _pb_env(1, b"hi", from_id=0x2C1A5B3C)
    gw = b"!cafe0001"
    raw += _fld(3, 2) + _varint(len(gw)) + gw
    info = decode_envelope_protobuf(raw)
    assert info["node_id"] == "!2c1a5b3c"
    assert info["gateway_id"] == "!cafe0001"


# ---------- Ф1: hop/via_mqtt/rx_time/relay/next_hop/portnum/size ----------

def _pb_env_hops(portnum=1, inner=b"hello", enc=False, **kw) -> bytes:
    """mesh.proto (fw 2.6+): to=2, decoded=4, encrypted=5, id=6, rx_time=7,
    rx_snr=8, hop_limit=9, want_ack=10, rx_rssi=12, via_mqtt=14, hop_start=15,
    next_hop=18, relay_node=19."""
    import struct as _s

    data = _fld(1, 0) + _varint(portnum) + _fld(2, 2) + _varint(len(inner)) + inner
    pkt = (
        _fld(1, 5) + (0x2C1A5B3C).to_bytes(4, "little")
        + _fld(2, 5) + kw.get("to", 0xFFFFFFFF).to_bytes(4, "little")
        + (_fld(5, 2) + _varint(len(inner)) + inner if enc
           else _fld(4, 2) + _varint(len(data)) + data)
        + _fld(6, 5) + (0xA1B2C3D4).to_bytes(4, "little")
        + _fld(7, 5) + kw.get("rx_time", 1700000123).to_bytes(4, "little")
        + _fld(8, 5) + _s.pack("<f", 6.5)
        + _fld(9, 0) + _varint(kw.get("hop_limit", 2))
        + _fld(10, 0) + _varint(1 if kw.get("want_ack") else 0)
        + _fld(12, 0) + _varint_i32(-97)
        + _fld(14, 0) + _varint(1 if kw.get("via_mqtt") else 0)
        + _fld(15, 0) + _varint(kw.get("hop_start", 3))
        + _fld(18, 0) + _varint(kw.get("next_hop", 0x5A))
        + _fld(19, 0) + _varint(kw.get("relay_node", 0xC4))
        + (_fld(17, 0) + _varint(1) if kw.get("pki") else b"")
    )
    env = _fld(1, 2) + _varint(len(pkt)) + pkt
    env += _fld(2, 2) + _varint(len(kw.get("chan", "LongFast"))) + kw.get("chan", "LongFast").encode()
    env += _fld(3, 2) + _varint(9) + b"!deadbeef"
    return env


def test_protobuf_hop_fields_all():
    from app.ingest.mesh_decode import decode_envelope_protobuf

    info = decode_envelope_protobuf(_pb_env_hops(
        portnum=67, inner=b"\x0a\x02\x08\x37", via_mqtt=True, want_ack=True))
    assert info["to"] == 0xFFFFFFFF
    assert info["hop_start"] == 3 and info["hop_limit"] == 2
    assert info["via_mqtt"] is True and info["want_ack"] is True
    assert info["rx_time"] == 1700000123
    assert info["relay_node"] == 0xC4 and info["next_hop"] == 0x5A
    assert info["portnum_num"] == 67
    assert info["size"] == 4
    assert info["snr"] == 6.5 and info["rssi"] == -97
    assert info["packet_id"] == 0xA1B2C3D4


def test_protobuf_hop_fields_unicast_and_false_flags():
    from app.ingest.mesh_decode import decode_envelope_protobuf

    info = decode_envelope_protobuf(_pb_env_hops(to=0x11223344, hop_limit=0, hop_start=0))
    assert info["to"] == 0x11223344 and info["broadcast"] is False
    assert info["hop_limit"] == 0 and info["hop_start"] == 0
    assert info["via_mqtt"] is False and info["want_ack"] is False
    assert info["portnum_num"] == 1 and info["size"] == 5


def test_protobuf_encrypted_keeps_hop_fields_no_portnum():
    from app.ingest.mesh_decode import decode_envelope_protobuf

    info = decode_envelope_protobuf(_pb_env_hops(enc=True, inner=b"\x01" * 11))
    assert info["packet_type"] == "meshtastic-encrypted"
    assert info["portnum_num"] is None
    assert info["size"] == 11
    assert info["hop_start"] == 3 and info["relay_node"] == 0xC4


def test_protobuf_legacy_numbering_has_no_hop_fields():
    from app.ingest.mesh_decode import decode_envelope_protobuf

    info = decode_envelope_protobuf(_pb_env(1, b"hi"))
    assert info["hop_start"] is None and info["hop_limit"] is None
    assert info["via_mqtt"] is None and info["relay_node"] is None
    assert info["to"] == 0xFFFFFFFF and info["portnum_num"] == 1 and info["size"] == 2


def test_json_hop_fields_snake_camel_flat():
    import json

    snake = envelope_info(_env("TEXT_MESSAGE_APP", {"text": "abc"},
                               hop_start=3, hop_limit=1, via_mqtt=True,
                               rx_time=1700000001, relay_node=7, next_hop=9, want_ack=True))
    assert snake["to"] == 0xFFFFFFFF  # -1 → broadcast
    assert (snake["hop_start"], snake["hop_limit"]) == (3, 1)
    assert snake["via_mqtt"] is True and snake["want_ack"] is True
    assert snake["rx_time"] == 1700000001
    assert snake["relay_node"] == 7 and snake["next_hop"] == 9
    assert snake["portnum_num"] == 1 and snake["size"] == 3

    nested = envelope_info(json.dumps({"packet": {
        "from": 5, "to": 6, "id": 9, "hopStart": 4, "hopLimit": 4, "viaMqtt": False,
        "rxTime": 1700000002, "relayNode": 255, "nextHop": 0, "wantAck": False,
        "decoded": {"portnum": 4, "payload": "AAEC"}}, "channelId": "X", "gateway_id": "!aa"}))
    assert nested["packet_type"] == "meshtastic-nodeinfo"  # числов portnum
    assert nested["portnum_num"] == 4 and nested["size"] == 3
    assert nested["to"] == 6 and nested["hop_start"] == 4 and nested["via_mqtt"] is False
    assert nested["relay_node"] == 255 and nested["next_hop"] == 0

    flat = envelope_info(json.dumps({"id": 1, "from": 5, "to": 6, "type": "text",
                                     "hop_start": 3, "hops_away": 1, "timestamp": 1700000003,
                                     "sender": "!aa", "payload": {"text": "x"}}))
    assert flat["hop_limit"] == 2 and flat["rx_time"] == 1700000003
    assert flat["portnum_num"] == 1


def test_json_missing_hop_fields_are_none():
    info = envelope_info(_env("TEXT_MESSAGE_APP", {"text": "a"}))
    for k in ("hop_start", "hop_limit", "via_mqtt", "relay_node", "next_hop", "want_ack"):
        assert info[k] is None, k


# ---------- №26: непознат порт ----------

def test_protobuf_unknown_portnum_is_kept_and_flagged():
    from app.ingest.mesh_decode import decode_envelope_protobuf
    info = decode_envelope_protobuf(_pb_env(300, b"\x01\x02"))
    assert info is not None and info["unknown_port"] == 300 and info["portnum_num"] == 300
    assert info["packet_type"] == "meshtastic-port_300" and info["decode_status"] == "partial"
    assert info["node_id"] == "!2c1a5b3c"
    known = decode_envelope_protobuf(_pb_env(1, b"hi"))
    assert known["unknown_port"] is None and known["decode_status"] == "decoded"
    assert decode_envelope_protobuf(_pb_env(0, b"x")) is None   # няма portnum → не е валиден


def test_json_unknown_port_rules():
    unk = envelope_info(_env("NEWTHING_APP", {"x": 1}))
    assert unk["unknown_port"] == "NEWTHING_APP"
    assert envelope_info(_env("PAXCOUNTER_APP", {"pax": 3}))["unknown_port"] is None
    assert envelope_info(_env("200", {"x": 1}))["unknown_port"] == 200
    assert envelope_info(_env("TEXT_MESSAGE_APP", {"text": "x"}))["unknown_port"] is None


# --- №27: PKI = непрозрачно, без опит за разшифроване ---
def test_pki_flag_makes_dm_opaque_and_skips_psk():
    from app.ingest import mesh_decode as md

    seen = []
    orig = md.decrypt_mesh_payload
    md.decrypt_mesh_payload = lambda *a, **k: seen.append(1) or b"x"
    try:
        info = md.decode_envelope_protobuf(_pb_env_hops(enc=True, inner=b"\x07" * 30, to=0x11223344, pki=True),
                                           {"LongFast": "AQ=="})
    finally:
        md.decrypt_mesh_payload = orig
    assert info["pki"] is True and info["packet_type"] == "meshtastic-encrypted" and info["decode_status"] == "partial"
    assert "PKI" in info["decode_error"] and info["portnum_num"] is None and info["to"] == 0x11223344
    assert seen == []                                  # разшифроване НЕ е пробвано


def test_pki_by_channel_name_and_normal_packets_not_flagged():
    from app.ingest import mesh_decode as md

    assert md.decode_envelope_protobuf(_pb_env_hops(enc=True, inner=b"\x01" * 11, chan="PKI"))["pki"] is True
    assert md.decode_envelope_protobuf(_pb_env_hops(enc=True, inner=b"\x01" * 11))["pki"] is False
    assert md.decode_envelope_protobuf(_pb_env_hops())["pki"] is False
