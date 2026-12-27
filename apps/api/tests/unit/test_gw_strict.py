"""Ф5: чисти помощници на строгите анализи + ACL на собствен гейт + декодер DeviceMetrics."""
import struct

from app.gw_strict import availability, histogram, stats
from app.routes.gateways import gateway_acl_rules


def test_histogram_and_stats():
    h = histogram([-3.5, -3.0, 0.1, 4.9, 5.0], 2.0)
    assert h == [{"lo": -4.0, "hi": -2.0, "n": 2}, {"lo": 0.0, "hi": 2.0, "n": 1},
                 {"lo": 4.0, "hi": 6.0, "n": 2}]
    s = stats([1, 2, 3, 10])
    assert s["n"] == 4 and s["min"] == 1 and s["max"] == 10 and s["p50"] == 2.5
    assert stats([]) is None


def test_availability_silences():
    # ритъм 60 s, после 1 час мълчание
    ts = [i * 60.0 for i in range(0, 20)] + [1140 + 3600 + i * 60.0 for i in range(0, 20)]
    a = availability(ts, 0, ts[-1], n_times=5)
    assert a["rhythm_s"] == 60.0 and a["threshold_s"] == 300.0
    assert a["silence_count"] == 1 and a["silences"][0]["seconds"] == 3600
    assert 0 < a["availability_pct"] < 70
    steady = availability([i * 60.0 for i in range(100)], 0, 99 * 60.0)
    assert steady["silence_count"] == 0 and steady["availability_pct"] == 100.0


def test_availability_too_little_data():
    a = availability([1.0, 2.0], 0, 10)
    assert a["availability_pct"] is None and a["silences"] == []


def test_gateway_acl_only_own_topics():
    gw = "!aabbccdd"
    rules = gateway_acl_rules(gw)
    pubs = [r["topic"] for r in rules if r["action"] == "publish"]
    assert pubs and all(t.endswith(gw) for t in pubs)
    assert "msh/+/2/e/+/!aabbccdd" in pubs and "msh/+/2/json/+/!aabbccdd" in pubs
    assert rules[-1] == {"permission": "deny", "action": "all", "topic": "#"}
    assert not any(r["permission"] == "allow" and r["topic"] in ("#", "msh/#") for r in rules)


def _fld(num, wire):
    return bytes([(num << 3) | wire])


def _varint(n):
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)


def _f32(num, v):
    return _fld(num, 5) + struct.pack("<f", v)


def test_decoder_device_metrics_field2_air_util_uptime():
    from tests.unit.test_mesh_decode import _pb_env
    from app.ingest.mesh_decode import decode_envelope_protobuf
    dm = (_fld(1, 0) + _varint(77) + _f32(2, 4.1) + _f32(3, 12.5) + _f32(4, 1.75)
          + _fld(5, 0) + _varint(86400))
    tele = _fld(1, 5) + struct.pack("<I", 1700000000) + _fld(2, 2) + _varint(len(dm)) + dm  # time + device_metrics=2
    info = decode_envelope_protobuf(_pb_env(67, tele))
    assert info["battery"] == 77 and info["decode_status"] == "decoded"
    assert abs(info["channel_util"] - 12.5) < 1e-5
    assert abs(info["air_util_tx"] - 1.75) < 1e-5
    assert info["uptime"] == 86400


def test_decoder_json_air_util():
    import json
    from app.ingest.mesh_decode import envelope_info
    doc = {"id": 5, "from": 1, "to": -1, "sender": "!00000001",
           "decoded": {"portnum": "TELEMETRY_APP", "telemetry": {"device_metrics": {
               "battery_level": 50, "channel_utilization": 8.5, "air_util_tx": 2.25,
               "uptime_seconds": 99}}}}
    m = envelope_info(json.dumps(doc))
    assert m["air_util_tx"] == 2.25 and m["channel_util"] == 8.5 and m["uptime"] == 99
