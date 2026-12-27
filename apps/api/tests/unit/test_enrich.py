"""Ф6: чиста логика на обогатяването — извличане, доверие, статус, центроид."""
import base64
import json
import struct

from app.enrich.observations import (CONF, Observation, derive_status, extract, merge_current,
                                     missing_attrs, snr_weighted_centroid, value_key, valid_position)
from app.ingest.mesh_decode import envelope_info, parse_map_report

G, X = "!aaaa0001", "!bbbb0002"


def _vi(n):
    out = b""
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out += bytes([b | 0x80])
        else:
            return out + bytes([b])


def _ld(f, data):
    return _vi(f << 3 | 2) + _vi(len(data)) + data


def _vf(f, n):
    return _vi(f << 3) + _vi(n)


def _f32(f, n):
    return _vi(f << 3 | 5) + struct.pack("<i", n)


def _map_report():
    return (_ld(1, "Хълм".encode()) + _ld(2, b"HLM") + _vf(3, 2) + _vf(4, 43) + _ld(5, b"2.5.9.abc")
            + _vf(6, 5) + _vf(7, 3) + _f32(9, 429000000) + _f32(10, 253000000) + _vf(11, 600)
            + _vf(13, 7))


def test_map_report_numbers():
    mr = parse_map_report(_map_report())
    assert mr["long_name"] == "Хълм" and mr["short_name"] == "HLM"
    assert mr["role"] == 2 and mr["hw_model"] == 43
    assert mr["firmware"] == "2.5.9.abc" and mr["region"] == 5 and mr["modem_preset"] == 3
    assert mr["lat"] == 42.9 and mr["lng"] == 25.3 and mr["alt"] == 600 and mr["num_online"] == 7


def test_map_report_json_base64_payload():
    doc = {"packet": {"from": int(G[1:], 16), "id": 5,
                      "decoded": {"portnum": "MAP_REPORT_APP",
                                  "payload": base64.b64encode(_map_report()).decode()}},
           "gateway_id": G}
    m = envelope_info(json.dumps(doc))
    assert m["map_report"]["firmware"] == "2.5.9.abc"
    assert m["user"]["long_name"] == "Хълм" and m["user"]["hw_model"] == 43


def _mesh(ptype, **kw):
    return {"packet_type": ptype, **kw}


def test_extract_nodeinfo_and_mismatch():
    m = _mesh("meshtastic-nodeinfo", user={"long_name": "Ник", "short_name": "NK", "hw_model": 4,
                                           "role": 1, "pubkey_fp": "deadbeef"})
    obs, seen = extract(m, X, G, None, "own", 100.0)
    by = {o.attr: o for o in obs}
    assert set(by) == {"long_name", "short_name", "hw_model", "role", "pubkey_fp"}
    assert all(o.source == "nodeinfo" and o.confidence == 1.0 and o.node_id == X
               and o.gateway_id == G and o.zone == "own" for o in obs)
    assert seen == {X, G}
    m["user"]["id_mismatch"] = True
    assert extract(m, X, G)[0] == []


def test_extract_mapreport_targets_gateway():
    m = _mesh("meshtastic-map", user={"long_name": "GW", "short_name": "GW"},
              map_report={"long_name": "GW", "firmware": "2.5", "region": 5, "lat": 42.1, "lng": 25.2,
                          "num_online": 3})
    obs, _ = extract(m, X, G)
    assert {o.node_id for o in obs} == {G}
    by = {o.attr: o for o in obs}
    assert by["position"].source == "mapreport" and by["position"].confidence == 0.9
    assert by["position"].value == {"lat": 42.1, "lng": 25.2}
    assert by["firmware"].value == "2.5" and "position" in by and by["position"].vkey == ""


def test_extract_position_neighbors_traceroute_telemetry():
    obs, _ = extract(_mesh("meshtastic-position", lat=0.0, lng=0.0), X, G)
    assert obs == []   # (0,0) не е позиция
    obs, _ = extract(_mesh("meshtastic-position", lat=42.123456789, lng=25.0, alt=500), X, G)
    assert obs[0].value == {"lat": 42.12346, "lng": 25.0, "alt": 500}
    nb = _mesh("meshtastic-neighbor", neighbors=[{"node": "!cccc0003", "snr": 5.5}, {"node": "bad"}])
    obs, seen = extract(nb, X, G)
    assert {(o.node_id, o.attr) for o in obs} == {(X, "neighbors"), ("!cccc0003", "neighbor_of")}
    assert all(o.confidence == 0.6 for o in obs) and "!cccc0003" in seen
    tr = _mesh("meshtastic-traceroute", route=["!dddd0004", "!eeee0005"])
    obs, seen = extract(tr, X, G)
    assert obs[0].attr == "route" and obs[0].confidence == 0.7 and "!eeee0005" in seen
    obs, _ = extract(_mesh("meshtastic-telemetry", battery=80, voltage=4.1, channel_util=3.5), X, G)
    assert obs[0].value == {"battery": 80, "voltage": 4.1, "channel_util": 3.5}
    assert extract(_mesh("meshtastic-telemetry"), X, G)[0] == []


def test_state_vs_volatile_keys():
    a = Observation(X, "long_name", "A", "nodeinfo")
    b = Observation(X, "long_name", "B", "nodeinfo")
    c = Observation(X, "position", {"lat": 1, "lng": 2}, "position")
    d = Observation(X, "position", {"lat": 3, "lng": 4}, "position")
    assert a.key() != b.key()          # различно състояние → отделен ред (история)
    assert c.key() == d.key()          # летливо → замества се
    assert value_key({"a": 1, "b": 2}) == value_key({"b": 2, "a": 1})


def test_confidence_merge_prefers_trusted_then_newest():
    rows = [
        {"attr": "long_name", "value": "map", "source": "mapreport", "confidence": 0.9, "ts": 300.0},
        {"attr": "long_name", "value": "info", "source": "nodeinfo", "confidence": 1.0, "ts": 100.0},
        {"attr": "position", "value": "old", "source": "position", "confidence": 0.9, "ts": 100.0},
        {"attr": "position", "value": "new", "source": "mapreport", "confidence": 0.9, "ts": 200.0},
        {"attr": "position", "value": "inf", "source": "inferred", "confidence": 0.3, "ts": 900.0},
    ]
    cur = merge_current(rows)
    assert cur["long_name"]["value"] == "info"     # доверието бие времето
    assert cur["position"]["value"] == "new"       # при равно доверие — по-новото; изведеното не бие реалното
    assert CONF["inferred"] <= 0.5


def test_status_transitions():
    assert derive_status(False, False, False, False) == "unknown"
    assert derive_status(False, True, False, False) == "partial"       # име от MAP_REPORT
    assert derive_status(False, False, True, False) == "partial"       # само hw
    assert derive_status(False, False, False, True) == "partial"       # реална позиция
    assert derive_status(True, True, True, True) == "known"            # NODEINFO
    assert derive_status(False, False, False, False, has_firmware=True) == "partial"


def test_missing_attrs():
    assert missing_attrs({}) == ["name", "hw_model", "role", "pubkey", "position"]
    assert missing_attrs({"long_name": "x", "hw_model": 1, "role": 0, "pubkey_fp": "a",
                          "last_position": {"lat": 1}}) == []


def test_centroid_snr_weighted():
    assert snr_weighted_centroid([]) is None
    assert snr_weighted_centroid([(42.0, 25.0, None)]) is None
    one = snr_weighted_centroid([(42.0, 25.0, 3.0)])
    assert one == (42.0, 25.0)
    # два гейта: по-силният (SNR 10 → w30) дърпа центроида към себе си спрямо слабия (−10 → w10)
    lat, lng = snr_weighted_centroid([(42.0, 25.0, 10.0), (43.0, 26.0, -10.0)])
    assert 42.0 < lat < 42.5 and 25.0 < lng < 25.5
    eq_lat, eq_lng = snr_weighted_centroid([(42.0, 25.0, 0.0), (43.0, 26.0, 0.0)])
    assert abs(eq_lat - 42.5) < 0.01 and abs(eq_lng - 25.5) < 0.01
    assert valid_position(42, 25) and not valid_position(0, 0) and not valid_position(91, 0)
