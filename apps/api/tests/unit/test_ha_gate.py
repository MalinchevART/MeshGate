"""№21: HA 2.0 — обекти на Гейта (discovery, състояния, kill switch)."""
import asyncio
import json

from app.integrations import ha_engine as H


def test_gate_discovery_bridge_uses_given_name():
    t, c = H.gate_discovery("bridge", "abcd1234-0000-0000-0000-000000000000", "Мост-А")
    assert t.endswith("/bridge_abcd1234/config") and "Мост-А" in c["name"] and c["device_class"] == "problem"


def test_gate_states():
    st = H.gate_states({"gateways_online": 0, "anomalies_open": 2, "tokens": 5.55, "airtime_pct": 12.34,
                        "outbound_paused": True, "bridges": [{"id": "abcd1234-x", "name": "B", "health": "down"},
                                                              {"id": "ffff0000-x", "name": "C", "health": "up"}]})
    assert st["quiet_gate"] == "ON" and st["anomalies_open"] == "2"
    assert st["bridge_abcd1234"] == "ON" and st["bridge_ffff0000"] == "OFF"


def test_parse_switch():
    assert H.parse_switch(b" on ") is True and H.parse_switch(b"OFF") is False and H.parse_switch(b"x") is None


