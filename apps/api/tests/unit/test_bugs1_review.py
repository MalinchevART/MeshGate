"""Преглед 2, бъгове №1–№9: регресионни тестове."""
import asyncio
import json
import struct
import types

import asyncpg
import pytest

from app.ingest.mesh_decode import (
    decode_envelope_protobuf, decrypt_mesh_payload, envelope_info, expand_psk,
)
from app.ingest.obs_writer import Obs, ObsWriter, obs_from_mesh
from app.policy.downlink import downlink_violation
from app.policy.engine import PolicyEngine, Rule
from app.policy.match import PolicyCtx, parse_match


# ---- помощници за protobuf ----
def _v(n):
    b = bytearray()
    while True:
        x = n & 0x7F
        n >>= 7
        if n:
            b.append(x | 0x80)
        else:
            b.append(x)
            return bytes(b)


def _ld(f, bs): return _v(f << 3 | 2) + _v(len(bs)) + bs
def _vi(f, n): return _v(f << 3) + _v(n)
def _f32(f, n): return _v(f << 3 | 5) + n.to_bytes(4, "little")


def _encrypt(key, from_id, pkt_id, clear):
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    nonce = pkt_id.to_bytes(8, "little") + from_id.to_bytes(4, "little") + b"\x00" * 4
    e = Cipher(algorithms.AES(key), modes.CTR(nonce)).encryptor()
    return e.update(clear) + e.finalize()


# ---- №1 ----
def test_n1_obs_from_mesh_sanitizes_and_rejects_out_of_range():
    base = {"packet_id": 5, "node_id": "!2c1a5b3c", "gateway_id": "!aa\x00bb", "channel_id": "Lo\x00ng",
            "rssi": 10 ** 12, "size": 10 ** 12, "snr": 5.0}
    o = obs_from_mesh(base, "msh/EU_868/2/e/LongFast/!aabbccdd", "local")
    assert o.gateway_id == "!aabb" and o.channel == "LongFast"   # канал от темата
    assert o.rssi is None and o.size is None
    assert obs_from_mesh({**base, "packet_id": 2 ** 70}, "msh/EU/2/e/c/!aa", "local") is None
    assert obs_from_mesh({**base, "node_id": "!" + "f" * 17}, "msh/EU/2/e/c/!aa", "local") is None


class _Conn:
    def __init__(self, log, bad):
        self.log, self.bad = log, bad

    async def executemany(self, sql, rows):
        if any(r[2] == self.bad for r in rows):
            raise asyncpg.exceptions.DataError("bad row")
        self.log.extend(r[2] for r in rows)

    async def execute(self, sql, *r):
        if r and len(r) > 2 and r[2] == self.bad:
            raise asyncpg.exceptions.DataError("bad row")
        if "INSERT INTO packet_obs" in sql:
            self.log.append(r[2])

    def transaction(self):
        class T:
            async def __aenter__(s): return s
            async def __aexit__(s, *a): return False
        return T()


async def test_n1_one_bad_row_does_not_poison_batch():
    log = []
    conn = _Conn(log, bad="!bad")

    class Pool:
        def acquire(self):
            class A:
                async def __aenter__(s): return conn
                async def __aexit__(s, *a): return False
            return A()

    w = ObsWriter(Pool())
    for i, gw in enumerate(["!good1", "!bad", "!good2"]):
        w.record(Obs(mesh_from=1, packet_id=i + 1, gateway_id=gw, bridge_id=None, ts=1_800_000_000.0))
    await w.flush()
    assert sorted(x for x in log if x.startswith("!good")) == ["!good1", "!good2"]
    assert w.pending == 0 and w.counters["dropped_bad_rows"] >= 1
    w.record(Obs(mesh_from=1, packet_id=9, gateway_id="!good3", bridge_id=None, ts=1_800_000_000.0))
    await w.flush()
    assert "!good3" in log


# ---- №2 ----
def test_n2_wrong_psk_stays_encrypted_partial():
    keyA, keyB = expand_psk(b"\x01"), expand_psk(bytes(range(16)))
    clear = _vi(1, 1) + _ld(2, b"hello")
    enc = _encrypt(keyA, 0x2C1A5B3C, 0x1234, clear)
    pkt = _vi(1, 0x2C1A5B3C) + _vi(2, 0xFFFFFFFF) + _ld(5, enc) + _f32(6, 0x1234)
    env = _ld(1, pkt) + _ld(2, b"MyChan") + _ld(3, b"!aabbccdd")
    ok = decode_envelope_protobuf(env, {"MyChan": keyA})
    assert ok["packet_type"] == "meshtastic-text" and ok["text"] == "hello"
    bad = decode_envelope_protobuf(env, {"MyChan": keyB})
    assert bad is not None
    assert bad["packet_type"] == "meshtastic-encrypted" and bad["decode_status"] == "partial"
    assert bad["node_id"] == "!2c1a5b3c" and bad["packet_id"] == 0x1234


# ---- №3 ----
async def test_n3_mg_origin_from_foreign_user_is_ignored(monkeypatch):
    from app.ingest.service import IngestService

    class Zones:
        trust_user_property = True

        def username_of(self, ups):
            return next((v for k, v in ups if k == "mg_user"), None)

        def count(self, *a): pass

    class Props:
        def __init__(self, ups): self.UserProperty = ups

    def run(user):
        ing = IngestService(pool=None, bridge=None)
        ing.zones = Zones()
        seen = {}
        ing._classify = lambda topic, username, origin, gw: (seen.setdefault("origin", origin),
                                                             (_ for _ in ()).throw(RuntimeError("stop")))[1]
        pkt = _vi(1, 0x2C1A5B3C) + _ld(4, _vi(1, 1) + _ld(2, b"hi")) + _f32(6, 7)
        env = _ld(1, pkt) + _ld(2, b"LongFast") + _ld(3, b"!aabbccdd")
        msg = types.SimpleNamespace(
            topic="msh/EU_868/2/e/LongFast/!aabbccdd", payload=env, retain=False,
            properties=Props([("mg_user", user), ("mg_origin", "routing:x")]))
        return ing, msg, seen

    from app.config import settings
    ing, msg, seen = run("attacker")
    try:
        await ing._handle(None, msg)
    except RuntimeError:
        pass
    assert seen["origin"] == "local"
    ing, msg, seen = run(settings().emqx_ingest_user)
    try:
        await ing._handle(None, msg)
    except RuntimeError:
        pass
    assert seen["origin"] == "routing:x"


# ---- №4 ----
@pytest.mark.parametrize("topic,expect", [
    ("msh/EU_868/2/json/mqtt/!aabbccdd", True), ("msh/EU_868/2/e/LongFast/!aabbccdd", True),
    ("alerts/x", False), ("msh/EU_868/2/stat/!aabbccdd", False)])
def test_n4_downlink_violation(topic, expect):
    msg = downlink_violation(topic)
    assert bool(msg) is expect
    if expect:
        assert "не се допуска" in msg


async def test_n4_routing_local_blocked_even_with_egress_allow():
    from app.routing.service import RoutingEngine

    allow = Rule(id="e1", name="e1", stage="egress", action="allow",
                 match=parse_match({"topics": ["msh/#"]}))
    eng = RoutingEngine.__new__(RoutingEngine)
    eng.policy = PolicyEngine([allow])
    eng.egress_denied, eng._egress_logged, eng.pool = 0, {}, None
    out = types.SimpleNamespace(type="mqtt", target="local", topic="msh/EU_868/2/json/mqtt/!aabbccdd")
    msg = await RoutingEngine._egress_check(eng, "r1", out)
    assert msg and "не се допуска" in msg


async def test_n4_test_publish_and_integration_refuse(monkeypatch):
    from fastapi import HTTPException
    from app.routes import broker

    async def noaudit(*a, **k): pass
    monkeypatch.setattr(broker, "audit", noaudit)
    publ = []
    allow = Rule(id="e1", name="e1", stage="egress", action="allow",
                 match=parse_match({"topics": ["msh/#"]}))
    state = types.SimpleNamespace(policy=PolicyEngine([allow]), pool=None,
                                  adapter=types.SimpleNamespace(publish=lambda *a: publ.append(a)))
    req = types.SimpleNamespace(app=types.SimpleNamespace(state=state))
    body = broker.TestPublishIn(topic="msh/EU_868/2/json/mqtt/!aabbccdd", payload="{}")
    with pytest.raises(HTTPException) as ei:
        await broker.test_publish(body, req, user=None)
    assert ei.value.status_code == 422 and not publ


# ---- №5 ----
async def test_n5_inbound_bridge_survives_bad_message(monkeypatch):
    from app.bridge import engine as E

    class Msg:
        def __init__(self, t): self.topic, self.payload, self.properties = t, b"x", None

    msgs = [Msg("a/1"), Msg("a/2")]

    class Client:
        def __init__(self, **kw): self.messages = self._gen()
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def subscribe(self, p): pass
        async def _gen(self):
            for m in msgs:
                yield m

    calls = []

    def decode_ctx(topic, *a, **k):
        calls.append(topic)
        if topic == "a/1":
            raise RecursionError("boom")
        raise asyncio.CancelledError   # второто съобщение стигна до обработка → край на теста

    monkeypatch.setattr(E.aiomqtt, "Client", Client)
    monkeypatch.setattr(E, "decode_ctx", decode_ctx)
    eng = E.BridgeEngine.__new__(E.BridgeEngine)
    st = E.BridgeState(id="b", name="b", remote_host="h", remote_port=1, direction="inbound")
    st.new_counters()
    eng.bridges, eng._stop = {"b": st}, asyncio.Event()
    eng.guard_sets, eng.policy, eng.psk_map_fn = {"b": object()}, None, lambda: {}

    async def ens(bid): return types.SimpleNamespace()
    eng.ensure_stats = ens

    async def noop(*a, **k): pass
    eng._state_event = eng._set_health_db = eng._record = noop
    with pytest.raises(asyncio.CancelledError):
        await eng._inbound_loop("b")
    assert calls == ["a/1", "a/2"] and st.counters["error"] == 1 and st.health == "up"


# ---- №6 ----
def test_n6_flat_firmware_json():
    gw = {"sender": "!aabbccdd", "from": 0x2C1A5B3C, "to": 0xFFFFFFFF, "channel": 0, "rssi": -90, "snr": 6.0}
    t = envelope_info(json.dumps({**gw, "id": 11, "type": "text", "payload": {"text": "Здравей"}}))
    assert t["packet_type"] == "meshtastic-text" and t["text"] == "Здравей"
    assert t["node_id"] == "!2c1a5b3c" and t["gateway_id"] == "!aabbccdd"
    p = envelope_info(json.dumps({**gw, "id": 12, "type": "position",
                                  "payload": {"latitude_i": 425000000, "longitude_i": 235000000, "altitude": 600}}))
    assert (p["lat"], p["lng"]) == (42.5, 23.5)
    tl = envelope_info(json.dumps({**gw, "id": 13, "type": "telemetry",
                                   "payload": {"battery_level": 87, "voltage": 4.1}}))
    assert tl["battery"] == 87
    ni = envelope_info(json.dumps({**gw, "id": 14, "type": "nodeinfo",
                                   "payload": {"id": "!2c1a5b3c", "longname": "Nodo", "shortname": "ND"}}))
    assert ni["user"]["long_name"] == "Nodo" and ni["user"]["short_name"] == "ND"
    # сегашният формат (decoded{}) още работи
    cur = envelope_info(json.dumps({"packet": {"from": 5, "id": 3, "decoded": {"portnum": "TEXT_MESSAGE_APP", "text": "x"}}}))
    assert cur["text"] == "x"


# ---- №7 ----
def test_n7_ack_request_id_from_data_field_6():
    data = _vi(1, 5) + _f32(6, 0xDEADBEEF)            # ROUTING_APP, празен Routing, request_id
    pkt = _vi(1, 0x1234) + _vi(2, 0x5678) + _ld(4, data) + _f32(6, 99)
    o = decode_envelope_protobuf(_ld(1, pkt) + _ld(2, b"LongFast") + _ld(3, b"!aabbccdd"))
    assert o["ack_request_id"] == 0xDEADBEEF and o["ack_error_reason"] == 0
    err = _vi(1, 5) + _ld(2, _vi(3, 3)) + _f32(6, 77)   # Routing.error_reason=3 (varint)
    pkt = _vi(1, 1) + _vi(2, 2) + _ld(4, err) + _f32(6, 99)
    o = decode_envelope_protobuf(_ld(1, pkt) + _ld(2, b"c") + _ld(3, b"!aabbccdd"))
    assert o["ack_request_id"] == 77 and o["ack_error_reason"] == 3


# ---- №8 ----
def test_n8_json_and_protobuf_copy_is_one_ear():
    from app.ingest.service import IngestService

    ing = IngestService(pool=None, bridge=None)
    o = Obs(mesh_from=1, packet_id=2, gateway_id="!aa", bridge_id=None, ts=1.0)
    assert ing._same_ear_other_transport(o, "msh/EU/2/e/c/!aa") is False
    assert ing._same_ear_other_transport(o, "msh/EU/2/json/c/!aa") is True
    assert ing._same_ear_other_transport(o, "msh/EU/2/e/c/!aa") is False      # същият транспорт = истинско повторение
    o2 = Obs(mesh_from=1, packet_id=2, gateway_id="!bb", bridge_id=None, ts=1.0)
    assert ing._same_ear_other_transport(o2, "msh/EU/2/json/c/!bb") is False  # друг гейт = ново ухо


# ---- №9 ----
def test_n9_rate_counts_packets_not_ears():
    r = Rule(id="r", name="r", stage="core", action="rate", match=parse_match({"channels": ["LongFast"]}),
             params={"per_min": 10})
    e = PolicyEngine([r])
    for gw in range(5):
        d = e.evaluate(PolicyCtx(channel="LongFast", from_node=0x11, packet_id=1,
                                 gateway_id=f"!g{gw}", now=1000.0), "core")
        assert not d.blocked
    assert len(e._rate["r"]) == 1
    for pid in range(2, 12):   # още 9 различни пакета → общо 10 минават, 11-ият не
        e.evaluate(PolicyCtx(channel="LongFast", from_node=0x11, packet_id=pid, now=1001.0), "core")
    assert e.evaluate(PolicyCtx(channel="LongFast", from_node=0x11, packet_id=99, now=1002.0), "core").blocked
