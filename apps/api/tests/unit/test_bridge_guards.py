"""Ф2: unit тестове на защитите на моста (block / pass / monitor → would_block)."""

import json

from app.bridge.counters import BridgeStats, flush_rows
from app.bridge.guards import (
    BLOCK, GUARD_NAMES, PASS, PRESETS, TOTAL, WOULD_BLOCK, Ctx, GuardSet, Shared,
    decode_ctx, legacy_config, preset_config, validate_params,
)

NOW = 1_800_000_000.0


def mk(**kw):
    base = dict(topic="msh/EU_868/2/json/LongFast/!aaaa0001", payload=b"x", bridge_id="B1",
                now=NOW, from_id=0x1234, packet_id=7, gateway_id="!aaaa0001", channel="LongFast",
                portnum=1, hop_start=3, hop_limit=2, via_mqtt=False, rx_time=int(NOW) - 5, size=20)
    base.update(kw)
    return Ctx(**base)


def gs(overrides=None, shared=None, bridge="B1"):
    """Всички защити изключени освен подадените (за изолиран тест)."""
    cfg = {n: {"enabled": False, "mode": "enforce", "params": {}} for n in GUARD_NAMES}
    for k, v in (overrides or {}).items():
        cfg[k] = {"enabled": True, "mode": "enforce", "params": {}, **v}
    return GuardSet(bridge, shared or Shared(), cfg)


def run(overrides, ctx, expect_block, guard):
    s = gs(overrides)
    r = s.evaluate(ctx)
    assert r.blocked == expect_block, (guard, r)
    if expect_block:
        assert r.blocked_by == guard
    return r


def test_echo():
    run({"echo": {}}, mk(mg_origin="bridge:x"), True, "echo")
    run({"echo": {}}, mk(), False, "echo")


def test_loop_via_mqtt():
    run({"loop_via_mqtt": {}}, mk(via_mqtt=True), True, "loop_via_mqtt")
    run({"loop_via_mqtt": {}}, mk(via_mqtt=False), False, "loop_via_mqtt")
    run({"loop_via_mqtt": {}}, mk(via_mqtt=None), False, "loop_via_mqtt")


def test_own_gateway_echo():
    o = {"own_gateway_echo": {"params": {"gateway_ids": ["!AAAA0001"]}}}
    run(o, mk(), True, "own_gateway_echo")
    run(o, mk(gateway_id="!bbbb"), False, "own_gateway_echo")
    run({"own_gateway_echo": {}}, mk(), False, "own_gateway_echo")  # празен списък


def test_size_max():
    o = {"size_max": {"params": {"max_bytes": 100}}}
    run(o, mk(size=101), True, "size_max")
    run(o, mk(size=100), False, "size_max")


def test_portnum_allow_deny():
    run({"portnum": {"params": {"deny": ["TEXT_MESSAGE_APP"]}}}, mk(portnum=1), True, "portnum")
    run({"portnum": {"params": {"deny": [1]}}}, mk(portnum=3), False, "portnum")
    a = {"portnum": {"params": {"allow": ["POSITION_APP", 67]}}}
    run(a, mk(portnum=3), False, "portnum")
    run(a, mk(portnum=1), True, "portnum")
    run(a, mk(portnum=None), False, "portnum")  # непознат не се блокира


def test_channel_allow_deny():
    run({"channel": {"params": {"deny": ["longfast"]}}}, mk(), True, "channel")
    a = {"channel": {"params": {"allow": ["Public"]}}}
    run(a, mk(channel="Public"), False, "channel")
    run(a, mk(channel="LongFast"), True, "channel")


def test_region():
    run({"region": {}}, mk(region_filter="EU_868"), False, "region")
    run({"region": {}}, mk(region_filter="US"), True, "region")
    run({"region": {}}, mk(region_filter="US, EU_868"), False, "region")
    run({"region": {}}, mk(region_filter="msh/EU_868/#"), False, "region")
    run({"region": {}}, mk(region_filter="msh/US/#"), True, "region")
    run({"region": {}}, mk(region_filter=None), False, "region")


def test_hop_sanity():
    run({"hop_sanity": {}}, mk(hop_start=2, hop_limit=3), True, "hop_sanity")
    run({"hop_sanity": {}}, mk(hop_start=8, hop_limit=2), True, "hop_sanity")
    run({"hop_sanity": {}}, mk(hop_start=7, hop_limit=7), False, "hop_sanity")
    run({"hop_sanity": {}}, mk(hop_start=0, hop_limit=3), False, "hop_sanity")  # 0 = неизвестно
    run({"hop_sanity": {}}, mk(hop_start=None, hop_limit=None), False, "hop_sanity")


def test_stale():
    o = {"stale": {"params": {"max_age_s": 600}}}
    run(o, mk(rx_time=int(NOW) - 601), True, "stale")
    run(o, mk(rx_time=int(NOW) - 599), False, "stale")
    run(o, mk(rx_time=None), False, "stale")


def test_malformed_and_decode():
    run({"malformed": {}}, mk(decoded=False), True, "malformed")
    c = decode_ctx("msh/EU_868/2/json/LongFast/!aaaa0001", b"{not json", "B1", NOW)
    assert c.decoded is False
    c = decode_ctx("msh/EU_868/2/stat/!aaaa0001", b"online", "B1", NOW)
    assert c.decoded is True  # stat е обикновен текст
    c = decode_ctx("mesh/x/up", b"\xff\xfe", "B1", NOW)
    assert c.decoded is True


def test_decode_ctx_fields():
    env = json.dumps({"id": 99, "from": 0x1234, "to": -1, "sender": "!AAAA0001", "channel": 0,
                      "hop_start": 3, "hop_limit": 2, "via_mqtt": True, "rx_time": 1700000000,
                      "decoded": {"portnum": "TEXT_MESSAGE_APP", "text": "hi"}}).encode()
    c = decode_ctx("msh/EU_868/2/json/LongFast/!aaaa0001", env, "B1", NOW,
                   mg_origin="bridge:z", region_filter="EU_868")
    assert (c.from_id, c.packet_id, c.gateway_id, c.channel) == (0x1234, 99, "!aaaa0001", "LongFast")
    assert (c.portnum, c.hop_start, c.hop_limit, c.via_mqtt, c.size) == (1, 3, 2, True, 2)
    assert c.mg_origin == "bridge:z" and c.region_filter == "EU_868" and c.decoded


def test_same_bridge_dup():
    s = gs({"same_bridge_dup": {}})
    c = mk()
    assert not s.evaluate(c).blocked
    r = s.evaluate(mk(now=NOW + 1))
    assert r.blocked_by == "same_bridge_dup"
    assert not s.evaluate(mk(now=NOW + 1, payload=b"y")).blocked
    assert not s.evaluate(mk(now=NOW + 500)).blocked  # TTL изтече


def test_cross_bridge_dup_owner_aware():
    sh = Shared()
    a, b = gs({"cross_bridge_dup": {}}, sh, "A"), gs({"cross_bridge_dup": {}}, sh, "B")
    assert not a.evaluate(mk(bridge_id="A")).blocked
    r = b.evaluate(mk(bridge_id="B", now=NOW + 1))
    assert r.blocked_by == "cross_bridge_dup"
    assert not a.evaluate(mk(bridge_id="A", now=NOW + 2)).blocked  # същият мост не е „кръстосан"


def test_rate_guards():
    for name, key, ok, bad in [
        ("rate_bridge", "n", dict(), dict()),
        ("rate_gateway", "gw", dict(gateway_id="!g2"), dict()),
        ("rate_node", "node", dict(from_id=2), dict()),
    ]:
        s = gs({name: {"params": {"per_min": 5}}})
        for i in range(5):
            assert not s.evaluate(mk(now=NOW + i)).blocked, (name, i)
        r = s.evaluate(mk(now=NOW + 6))
        assert r.blocked_by == name, name
        if name != "rate_bridge":
            assert not s.evaluate(mk(now=NOW + 6, **ok)).blocked  # друг ключ
        assert not s.evaluate(mk(now=NOW + 70)).blocked  # прозорецът се изчисти


def test_rate_not_consumed_by_blocked_message():
    s = gs({"size_max": {"params": {"max_bytes": 10}}, "rate_bridge": {"params": {"per_min": 2}}})
    for i in range(10):
        assert s.evaluate(mk(size=99, now=NOW + i)).blocked_by == "size_max"
    assert not s.evaluate(mk(size=5, now=NOW + 11)).blocked  # бюджетът е непокътнат


def test_monitor_would_block_but_passes():
    s = gs({"echo": {"mode": "monitor"}, "size_max": {"mode": "monitor", "params": {"max_bytes": 1}}})
    r = s.evaluate(mk(mg_origin="bridge:q", size=50))
    assert not r.blocked
    assert [(h.guard, h.verdict) for h in r.hits] == [("echo", WOULD_BLOCK), ("size_max", WOULD_BLOCK)]
    # monitor не спира, а enforce по-надолу — да
    s2 = gs({"echo": {"mode": "monitor"}, "size_max": {"params": {"max_bytes": 1}}})
    r = s2.evaluate(mk(mg_origin="bridge:q", size=50))
    assert r.blocked_by == "size_max" and [h.verdict for h in r.hits] == [WOULD_BLOCK, BLOCK]


def test_disabled_guard_not_evaluated():
    s = gs({"echo": {}})
    s.set("echo", {"enabled": False, "mode": "enforce", "params": {}})
    r = s.evaluate(mk(mg_origin="x"))
    assert not r.blocked and r.passes == []


def test_first_enforce_block_stops_in_fixed_order():
    s = gs({"echo": {}, "malformed": {}, "size_max": {"params": {"max_bytes": 1}}})
    r = s.evaluate(mk(mg_origin="x", decoded=False, size=9))
    assert r.blocked_by == "malformed" and len(r.hits) == 1


def test_legacy_config_keeps_today_behaviour():
    cfg = legacy_config(77)
    enforce = {n for n, c in cfg.items() if c["mode"] == "enforce"}
    assert enforce == {"echo", "same_bridge_dup", "cross_bridge_dup", "rate_bridge"}
    assert cfg["rate_bridge"]["params"]["per_min"] == 77
    assert all(c["enabled"] for c in cfg.values())


def test_presets_valid():
    for name in PRESETS:
        cfg = preset_config(name)
        assert set(cfg) == set(GUARD_NAMES)
        for g, c in cfg.items():
            assert validate_params(g, c["params"]) is None, (name, g)
    assert preset_config("public_feed_safe")["loop_via_mqtt"]["mode"] == "enforce"
    assert preset_config("lab")["loop_via_mqtt"]["mode"] == "monitor"


def test_validate_params():
    assert validate_params("size_max", {"max_bytes": 5}) is None
    assert validate_params("size_max", {"nope": 5})
    assert validate_params("size_max", {"max_bytes": "x"})
    assert validate_params("portnum", {"allow": "x"})


def test_counters_rollup_and_flush():
    st = BridgeStats()
    s = gs({"echo": {}, "size_max": {"mode": "monitor", "params": {"max_bytes": 1}}})
    t = NOW
    for i in range(3):
        st.record(s.evaluate(mk(now=t + i, mg_origin="x", size=9)), mk(now=t + i), t + i)   # block echo
    for i in range(4):
        st.record(s.evaluate(mk(now=t + 3 + i, size=9)), mk(now=t + 3 + i), t + 3 + i)     # would_block size, pass echo
    snap = st.snapshot(["echo", "size_max"], t + 10)
    assert snap["guards"]["echo"]["m1"] == {"pass": 4, "block": 3, "would_block": 0}
    assert snap["guards"]["size_max"]["m1"]["would_block"] == 4
    assert snap["totals"]["m1"] == {"received": 7, "passed": 4, "blocked": 3}
    assert snap["totals"]["h24"]["received"] == 7
    # сумата на блокираните по защити == totals.blocked; passed + blocked == received
    assert sum(snap["guards"][g]["h24"]["block"] for g in snap["guards"]) == snap["totals"]["h24"]["blocked"]
    # прозорци: след 61 s 1m е празна, 15m пази
    later = st.snapshot(["echo"], t + 61 + 7)
    assert later["totals"]["m1"]["received"] == 0 and later["totals"]["m15"]["received"] == 7
    assert st.snapshot(["echo"], t + 16 * 60)["totals"]["m15"]["received"] == 0
    assert st.snapshot(["echo"], t + 16 * 60)["totals"]["h24"]["received"] == 7
    # примери: последни 5, най-новият първи
    for i in range(8):
        st.record(s.evaluate(mk(now=t + 20 + i, mg_origin="x")), mk(now=t + 20 + i, mg_origin="x"), t + 20 + i)
    sm = st.sample_list("echo")
    assert len(sm) == 5 and sm[0]["ts"] >= sm[-1]["ts"] and sm[0]["from"] == "!00001234"
    assert st.last_hit_iso("echo") and st.last_hit_iso("channel") is None
    # flush: делти; повторно взимане е празно
    rows = flush_rows("B1", st.take_pending())
    assert sum(r[4] for r in rows if r[2] == TOTAL) == 15
    assert flush_rows("B1", st.take_pending()) == []
    # event sample ≤1/мин
    assert st.want_event_sample("echo", t) and not st.want_event_sample("echo", t + 30)
    assert st.want_event_sample("echo", t + 61)


# --- №1 ok_to_mqtt ----------------------------------------------------------

def _pb(bitfield):
    from tests.unit.test_mesh_decode import _fld, _varint
    inner = b"hi"
    data = _fld(1, 0) + _varint(1) + _fld(2, 2) + _varint(len(inner)) + inner
    if bitfield is not None:
        data += _fld(9, 0) + _varint(bitfield)
    pkt = (_fld(1, 5) + (0x1234).to_bytes(4, "little") + _fld(2, 5) + (0xFFFFFFFF).to_bytes(4, "little")
           + _fld(4, 2) + _varint(len(data)) + data + _fld(6, 5) + (99).to_bytes(4, "little"))
    return _fld(1, 2) + _varint(len(pkt)) + pkt


def test_ok_to_mqtt_guard_unit():
    o = {"ok_to_mqtt": {}}
    run(o, mk(bitfield=0b10), True, "ok_to_mqtt")      # бит 0 не е вдигнат
    run(o, mk(bitfield=0b11), False, "ok_to_mqtt")
    run(o, mk(bitfield=1), False, "ok_to_mqtt")
    run(o, mk(bitfield=None), False, "ok_to_mqtt")     # липсва → не режем


def test_ok_to_mqtt_decode_protobuf_and_json():
    t = "msh/EU_868/2/e/LongFast/!aaaa0001"
    assert decode_ctx(t, _pb(0b10), "B1").bitfield == 2
    assert decode_ctx(t, _pb(1), "B1").bitfield == 1
    assert decode_ctx(t, _pb(None), "B1").bitfield is None
    js = json.dumps({"from": 4660, "to": -1, "type": "text", "id": 5, "sender": "!aaaa0001",
                     "payload": {"text": "x"}, "channel": 0})
    c = decode_ctx("msh/EU_868/2/json/LongFast/!aaaa0001", js.encode(), "B1")
    assert c.bitfield is None
    pk = {"packet": {"from": 4660, "to": 4294967295, "id": 5,
                     "decoded": {"portnum": "TEXT_MESSAGE_APP", "payload": "aGk=", "bitfield": 2}},
          "channelId": "LongFast", "gatewayId": "!aaaa0001"}
    c = decode_ctx("msh/EU_868/2/json/LongFast/!aaaa0001", json.dumps(pk).encode(), "B1")
    assert c.bitfield == 2


def test_ok_to_mqtt_in_set_and_preset():
    assert "ok_to_mqtt" in GUARD_NAMES and len(GUARD_NAMES) == 18
    assert legacy_config()["ok_to_mqtt"]["mode"] == "monitor"
    assert preset_config("public_feed_safe")["ok_to_mqtt"]["mode"] == "enforce"


# --- №20: sample (1 от N за чужди нодове) ---
def _pos(i, frm=0x1234, topic="msh/EU_868/2/json/LongFast/!aaaa0001", port=3):
    return mk(from_id=frm, portnum=port, packet_id=i, topic=topic)


def test_sample_one_of_n_foreign():
    s = gs({"sample": {"params": {"n": 4}}})
    res = [s.evaluate(_pos(i)).blocked for i in range(12)]
    assert res == [False, True, True, True] * 3          # 1 от 4 минава, 3 спестени


def test_sample_other_port_and_n1_pass_all():
    s = gs({"sample": {"params": {"n": 4}}})
    assert not any(s.evaluate(mk(portnum=1, packet_id=i)).blocked for i in range(8))       # текст не се пресява
    s1 = gs({"sample": {"params": {"n": 1}}})
    assert not any(s1.evaluate(_pos(i)).blocked for i in range(8))


def test_sample_own_nodes_untouched():
    sh = Shared()
    sh.own_nodes.add(0xAAAA)
    s = gs({"sample": {"params": {"n": 5, "own_nodes": ["!0000bbbb"]}}}, shared=sh)
    assert not any(s.evaluate(_pos(i, frm=0xAAAA)).blocked for i in range(10))     # общият набор
    assert not any(s.evaluate(_pos(i, frm=0xBBBB)).blocked for i in range(10))     # ръчният списък
    assert s.evaluate(_pos(1, frm=0xCCCC)).blocked is False and s.evaluate(_pos(2, frm=0xCCCC)).blocked is True


def test_sample_independent_per_region():
    s = gs({"sample": {"params": {"n": 3}}})
    eu, us = "msh/EU_868/2/json/LongFast/!a", "msh/US/2/json/LongFast/!a"
    assert not s.evaluate(_pos(1, topic=eu)).blocked and not s.evaluate(_pos(2, topic=us)).blocked   # по една от всеки регион
    assert s.evaluate(_pos(3, topic=eu)).blocked and s.evaluate(_pos(4, topic=us)).blocked


def test_sample_monitor_counts_once_and_other_guard_does_not_burn_slot():
    s = gs({"sample": {"mode": "monitor", "params": {"n": 2}}})
    v = [s.evaluate(_pos(i)).hits for i in range(4)]
    assert [bool(h) for h in v] == [False, True, False, True]       # would_block през ден, не двойно броене
    s2 = gs({"sample": {"params": {"n": 2}}, "size_max": {"params": {"max_bytes": 5}}})
    assert s2.evaluate(_pos(1)).blocked_by == "size_max"                      # другата защита реже…
    s3 = gs({"size_max": {"params": {"max_bytes": 100}}, "sample": {"params": {"n": 2}}})
    assert not s3.evaluate(_pos(1)).blocked and s3.evaluate(_pos(2)).blocked


def test_sample_defaults_monitor_and_validation():
    assert legacy_config()["sample"]["mode"] == "monitor"
    assert validate_params("sample", {"n": 0}) is not None and validate_params("sample", {"n": 5, "ports": [3]}) is None
    assert "sample" in GUARD_NAMES and GUARD_NAMES.index("sample") > GUARD_NAMES.index("cross_bridge_dup")


# --- №27: pki_private ---
def test_pki_private_guard():
    o = {"pki_private": {}}
    run(o, mk(pki=True), True, "pki_private")
    run(o, mk(pki=False), False, "pki_private")
    assert legacy_config()["pki_private"]["mode"] == "monitor"
    assert PRESETS["public_feed_safe"]["guards"]["pki_private"]["mode"] == "enforce"


def test_decode_ctx_marks_pki():
    from tests.unit.test_mesh_decode import _pb_env_hops
    c = decode_ctx("msh/EU_868/2/e/LongFast/!aaaa0001", _pb_env_hops(enc=True, inner=b"\x01" * 11, to=0x11223344, pki=True), "B1")
    assert c.pki is True
    assert decode_ctx("msh/EU_868/2/e/LongFast/!aaaa0001", _pb_env_hops(enc=True, inner=b"\x01" * 11), "B1").pki is False
