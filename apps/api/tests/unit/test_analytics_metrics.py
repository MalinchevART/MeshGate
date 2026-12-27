"""Ф7a: airtime (Semtech), uniqueness, квантили/хистограма, оценка на airtime, филтри, находки."""
import datetime as dt

import pytest

from app.analytics import metrics as M
from app.analytics.airtime import PRESETS, airtime_ms, mesh_airtime_ms, preset_for_channel


# ---- airtime: известни стойности от Semtech калкулатора (AN1200.13) ----
def test_airtime_sf7_bw125_10b_is_41ms():
    assert airtime_ms(10, 7, 125_000, 1) == pytest.approx(41.216, abs=0.01)


def test_airtime_sf12_bw125_10b_is_991ms():
    # Tsym = 32.768 ms > 16 ms → автоматично low data rate optimize
    assert airtime_ms(10, 12, 125_000, 1) == pytest.approx(991.232, abs=0.01)


def test_airtime_sf12_bw125_51b_by_hand():
    # на ръка по формулата: Tsym 32.768; преамбюл 12.25 сим.; payload 8 + ceil(404/40)*5 = 63 сим. → 2465.792 ms
    assert airtime_ms(51, 12, 125_000, 1) == pytest.approx(2465.792, abs=0.01)


def test_airtime_grows_with_payload_and_sf():
    assert airtime_ms(50, 9, 125_000) > airtime_ms(10, 9, 125_000)
    assert airtime_ms(20, 12, 125_000) > airtime_ms(20, 7, 125_000)


def test_airtime_invalid_params():
    with pytest.raises(ValueError):
        airtime_ms(10, 5, 125_000)
    with pytest.raises(ValueError):
        airtime_ms(10, 7, 0)
    with pytest.raises(ValueError):
        airtime_ms(10, 7, 125_000, cr=5)


def test_mesh_airtime_longfast_36b():
    # LongFast: SF11/250k, CR4/5, преамбюл 16; 16 B хедър + 20 B payload = 36 B
    assert mesh_airtime_ms(20, "LongFast") == pytest.approx(518.144, abs=0.01)
    assert mesh_airtime_ms(20, "ShortFast") < 60


def test_preset_for_channel():
    assert preset_for_channel("LongFast") == ("LONG_FAST", True)
    assert preset_for_channel("short_slow") == ("SHORT_SLOW", True)
    assert preset_for_channel("MyPrivate") == ("LONG_FAST", False)
    assert preset_for_channel(None) == ("LONG_FAST", False)
    assert "LONG_FAST" in PRESETS


# ---- uniqueness (чист еталон) ----
EARS = [
    {"mesh_from": 1, "packet_id": 10, "gateway_id": "!a"},
    {"mesh_from": 1, "packet_id": 10, "gateway_id": "!b"},     # (1,10) чут от двата
    {"mesh_from": 1, "packet_id": 11, "gateway_id": "!a"},     # само !a
    {"mesh_from": 2, "packet_id": 10, "gateway_id": "!b"},     # друг подател, същото id → друг пакет, само !b
    {"mesh_from": 3, "packet_id": 5, "gateway_id": "!b"},
    {"mesh_from": 3, "packet_id": 5, "gateway_id": "!b"},      # повторено ухо не брои два пъти
]


def test_uniqueness_math():
    r = M.uniqueness_from_ears(EARS)
    assert r["packets"] == 4 and r["nodes"] == 3
    assert r["gateways"]["!a"] == {"total": 2, "only_here": 1, "only_nodes": 0}
    assert r["gateways"]["!b"] == {"total": 3, "only_here": 2, "only_nodes": 2}   # възли 2 и 3 са само през !b


def test_uniqueness_single_gateway_everything_unique():
    r = M.uniqueness_from_ears([{"mesh_from": 1, "packet_id": i, "gateway_id": "!x"} for i in range(5)])
    assert r["gateways"]["!x"]["only_here"] == 5 and r["gateways"]["!x"]["only_nodes"] == 1


def test_uniqueness_agrees_with_rollup_reference():
    """unique_pkts на Ф3 rollup-а = същото определение (чут през един гейт)."""
    from app.ingest.gw_rollup import compute_rollup
    t0 = dt.datetime(2026, 11, 11, 10, 0, tzinfo=dt.timezone.utc)
    ears = [dict(e, bridge_id=None, first_ts=t0, copies=1) for e in EARS]
    roll = compute_rollup(ears)
    uniq = {}
    for (gw, _b, _h), cell in roll.items():
        uniq[gw] = uniq.get(gw, 0) + cell["unique_pkts"]
    ref = M.uniqueness_from_ears(EARS)["gateways"]
    # rollup брои уши (повторено ухо = 1 ред във вход, затова сравняваме само !a и общия брой)
    assert uniq["!a"] == ref["!a"]["only_here"]


# ---- квантили / хистограма ----
def test_quantiles_linear_interpolation():
    q = M.quantiles([1, 2, 3, 4, 5])
    assert q["p50"] == 3 and q["p5"] == 1.2 and q["p95"] == 4.8
    assert M.quantiles([]) == {}
    assert M.quantiles([7]) == {"p5": 7, "p25": 7, "p50": 7, "p75": 7, "p95": 7}


def test_histogram_bins():
    h = M.histogram([-3.1, -2.9, 0.1, 1.9, 2.0], 2.0)
    assert h == [{"lo": -4.0, "hi": -2.0, "n": 2}, {"lo": 0.0, "hi": 2.0, "n": 2}, {"lo": 2.0, "hi": 4.0, "n": 1}]


def test_share():
    assert M.share(1, 3) == 33.3 and M.share(0, 0) is None


# ---- оценка на airtime ----
def test_estimate_airtime_counts_retransmissions():
    rows = [{"hour": "H1", "channel": "LongFast", "size": 20, "hops": 0, "n": 10},
            {"hour": "H1", "channel": "LongFast", "size": 20, "hops": 2, "n": 1}]
    out = M.estimate_airtime(rows)
    one = mesh_airtime_ms(20, "LongFast") / 1000.0
    assert out["H1"]["LongFast"] == pytest.approx(one * 10 + one * 3, rel=1e-6)


def test_estimate_airtime_unknown_size_uses_header_only():
    out = M.estimate_airtime([{"hour": "H", "channel": None, "size": 0, "hops": 0, "n": 1}])
    assert out["H"]["?"] == pytest.approx(mesh_airtime_ms(0, None) / 1000.0)


# ---- филтри ----
def test_ears_where_builds_params():
    now = dt.datetime(2026, 11, 11, 12, 0, tzinfo=dt.timezone.utc)
    sql, p = M.ears_where(6, gateway="!AB", bridge="direct", channel="LongFast", zone="own", now=now)
    assert p[0] == dt.date(2026, 11, 11) and p[1] == now - dt.timedelta(hours=6)
    assert "o.gateway_id = $3" in sql and p[2] == "!ab"
    assert "o.bridge_id IS NULL" in sql
    assert "o.channel = $4" in sql and "o.zone = $5" in sql


def test_ears_where_bridge_uuid_validated():
    with pytest.raises(M.BadFilter):
        M.ears_where(1, bridge="not-a-uuid")
    sql, p = M.ears_where(1, bridge="00000000-0000-0000-0000-000000000001")
    assert "::uuid" in sql and len(p) == 3


def test_ears_where_gateway_not_applied_when_disabled():
    sql, p = M.ears_where(1, gateway="!ab", use_gateway=False)
    assert "gateway_id" not in sql and len(p) == 2


def test_clamp_hours():
    assert M.clamp_h(0) == 1 and M.clamp_h(10**6) == M.MAX_HOURS and M.clamp_h("x") == 24 and M.clamp_h(None) == 24


# ---- находки ----
def test_build_findings_orders_anomalies_first():
    uq = {"gateways": [{"gateway_id": "!a", "name": "А", "only_here": 30, "unique_share_pct": 60.0}]}
    dp = {"items": [{"key": "!b", "name": None, "copies": 100, "dup_ratio_pct": 45.0}]}
    an = [{"id": 7, "score": 5.0, "explain": "наводнение от !x"}]
    im = [{"bridge": {"id": "b1", "name": "Публичен"}, "lose": {"packets": 20, "packets_pct": 10.0, "gateways": 2, "nodes": 4}}]
    f = M.build_findings(uq, dp, an, im, {"last": {"channel_util_avg": 31.0}})
    assert f[0]["kind"] == "anomaly"
    kinds = {x["kind"] for x in f}
    assert {"bridge_impact", "uniqueness", "dup_ratio", "channel_util"} <= kinds
    assert any("Публичен" in x["text"] and "20 пакета" in x["text"] for x in f)


def test_build_findings_quiet_network_is_empty():
    uq = {"gateways": [{"gateway_id": "!a", "name": None, "only_here": 1, "unique_share_pct": 2.0}]}
    dp = {"items": [{"key": "!a", "name": None, "copies": 500, "dup_ratio_pct": 3.0}]}
    assert M.build_findings(uq, dp, [], [], {"last": {"channel_util_avg": 8.0}}) == []


def test_portnum_label():
    assert M.portnum_label(1).endswith("(1)") and M.portnum_label(None) == "?"


def test_deep_link_for_templates():
    """№31: {link} в шаблоните на известията."""
    from app.automation.events import deep_link
    assert deep_link({"anomaly_id": 42, "node_id": "!a1b2c3d4"}, "http://gate/") == "http://gate/anomalies/42"
    assert deep_link({"node_id": "!a1b2c3d4"}, "http://gate") == "http://gate/nodes/!a1b2c3d4"
    assert deep_link({"gateway": "!0badcafe"}, "") == "/gateways/!0badcafe"
    assert deep_link({"node_id": "unknown"}, None) == "/"
    from app.automation.template import render
    assert "http://g/nodes/!x1" in render("Виж {link}", {"link": "http://g/nodes/!x1"}).text
