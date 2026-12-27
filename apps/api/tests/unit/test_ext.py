"""Ф9: обхвати, курсори, ExtHub (drop-oldest), CORS нормализация, форма на mg.packet.v1."""
from datetime import datetime, timezone

import pytest
from fastapi import HTTPException

from app.ext import cors
from app.ext.hub import ExtClient, ExtHub, hops_of, iso, packet_event
from app.ext.scopes import ALL_SCOPES, has_scope, normalize_scopes
from app.routes.ext import decode_cursor, encode_cursor, parse_since


def test_scope_wildcard_covers_read_only():
    assert has_scope(["read:*"], "read:nodes")
    assert not has_scope(["read:*"], "write:outbound")
    assert not has_scope(["read:*"], "events:subscribe")
    assert not has_scope([], "read:nodes")
    assert has_scope(["write:filters"], "write:filters")
    assert not has_scope(["read:nodes"], "read:packets")


def test_normalize_scopes():
    assert normalize_scopes(None) == ["read:*"]
    assert normalize_scopes(["read:nodes", "read:nodes"]) == ["read:nodes"]
    with pytest.raises(ValueError):
        normalize_scopes(["admin"])
    with pytest.raises(ValueError):
        normalize_scopes("read:nodes")
    assert set(ALL_SCOPES) >= {"events:subscribe"}


def test_cursor_roundtrip_and_errors():
    ts = datetime(2026, 11, 11, 10, 0, 0, 123456, tzinfo=timezone.utc)
    c = encode_cursor(ts, "abc")
    assert decode_cursor(c) == (ts, "abc")
    dt, ident = decode_cursor("2026-11-11T10:00:00Z")
    assert ident is None and dt.tzinfo is not None
    for bad in ("", "!!!", "bm90LWEtY3Vyc29y"):
        with pytest.raises(HTTPException) as e:
            decode_cursor(bad)
        assert e.value.status_code == 422
    with pytest.raises(HTTPException):
        parse_since("вчера")
    assert parse_since(None) is None


def test_iso_format_and_hops():
    assert iso(0) == "1970-01-01T00:00:00.000Z"
    assert iso(datetime(2026, 1, 1, 2, 0, tzinfo=timezone(__import__("datetime").timedelta(hours=2)))) == "2026-01-01T00:00:00.000Z"
    assert hops_of(3, 1) == 2 and hops_of(0, 0) is None and hops_of(1, 3) is None


def test_packet_event_shape():
    e = packet_event(from_node="!aabbccdd", packet_id=5, ts="t", channel="LongFast", portnum=1, hop_start=3, hop_limit=2,
                     via_mqtt=False, size=40, origin="bridge:b1", zone="bridge:b1", gateway_id="!11111111", heard_by_count=2)
    assert e["key"] == {"from": "!aabbccdd", "packet_id": 5}
    assert e["attribution"] == {"source_kind": "bridge", "zone": "bridge:b1", "bridge_id": "b1", "gateway_id": "!11111111"}
    assert e["hops"] == 1 and e["verdict"] == "accepted"


def test_hub_drop_oldest_and_scopes():
    class P:
        scopes = ["events:subscribe", "read:packets"]
    hub = ExtHub()
    c = ExtClient(P(), maxlen=3)
    hub.add(c)
    assert hub.can_subscribe(c, "packet") and not hub.can_subscribe(c, "anomaly")
    assert hub.emit("packet", {"n": 0}) == 0          # без абонамент — никому
    c.subs.add("packet")
    for i in range(5):
        hub.emit("packet", {"n": i})
    assert [m["data"]["n"] for m in c.drain()] == [2, 3, 4]
    assert c.dropped_total == 2 and c.take_lag() == 2 and c.take_lag() == 0


def test_hub_ears_lru():
    hub = ExtHub(ears_max=2)
    assert hub.ear("!a", 1, "g1") == 1 and hub.ear("!a", 1, "g2") == 2 and hub.ear("!a", 1, "g1") == 2
    hub.ear("!b", 1, "g"); hub.ear("!c", 1, "g")
    assert hub.heard_count("!a", 1) == 0


def test_cors_normalize():
    assert cors.normalize_origins(["HTTPS://MC.example/", "http://10.0.0.5:8080"]) == ["https://mc.example", "http://10.0.0.5:8080"]
    for bad in ("*", "https://a.b/path", "ftp://x", "mc.example"):
        with pytest.raises(ValueError):
            cors.normalize_origins([bad])
    assert cors.normalize_origins(None) == []


# --- №5 capabilities / №6 nm.entity.v1 ---------------------------------------

def test_entity_color_slot_matches_web_colors_ts():
    """Вектори от web/src/core/colors.ts (node, hash32 → %12+1), пуснати през node."""
    from app.ext.entity import color_slot, hash32
    assert hash32("node:!2c1a5b3c") == 1807374476 and color_slot("node", "!2c1a5b3c") == 9
    assert color_slot("gateway", "!aaaa0001") == 4
    assert color_slot("bridge", "мост-1") == 6
    assert color_slot("zone", "public") == 3
    assert hash32("node:😀x") == 2509583536 and color_slot("node", "😀x") == 5   # суррогатни двойки


def test_read_names_scope_covered_by_wildcard():
    assert "read:names" in ALL_SCOPES and has_scope(["read:*"], "read:names")
    assert not has_scope(["read:nodes"], "read:names")


def test_capabilities_build_and_status_fields():
    from types import SimpleNamespace
    from app.ext import capabilities as caps
    st = SimpleNamespace(ingest=object(), bridge=object(),
                         ha=SimpleNamespace(enabled=False), ext_hub=object())
    d = caps.build(st, "main", "0.1.0")
    assert d["contracts"]["packet"] == "mg.packet.v1" and d["contracts"]["event"] == "nm.event.v1"
    assert d["contracts"]["entity"] == "nm.entity.v1" and d["contracts"]["ext"] == "v1"
    assert d["modules"]["ingest"] and d["modules"]["bridges"] and not d["modules"]["automation"]
    assert not d["modules"]["home_assistant"] and d["mode_outbound"] == "off"
    f = caps.status_fields(st)
    assert "ingest" in f["capabilities"] and "automation" not in f["capabilities"] and f["mode_outbound"] == "off"


def test_nm_status_payload_carries_capabilities():
    import json
    from app.automation.events import nm_status_payload
    p = json.loads(nm_status_payload("main", "online", extra={
        "health": "ok", "capabilities": ["ingest"], "contracts": {"ext": "v1"}, "mode_outbound": "simulate",
        "backup_age_s": 3600}))
    assert p["capabilities"] == ["ingest"] and p["contracts"]["ext"] == "v1"
    assert p["mode_outbound"] == "simulate" and p["backup_age_s"] == 3600 and p["product"] == "meshgate"
