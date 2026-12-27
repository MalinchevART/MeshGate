"""Остатъкът от прегледа за бъгове (план 0.1.0, подетап 1.1): всеки тест пада без своята поправка."""
import asyncio
import datetime as dt
import hashlib
import hmac
import json
import time
import types

import pytest

from app.bridge import engine as E
from app.config import settings
from app.ingest.origin import sign, signed_props
from app.ingest.service import IngestService
from app.zones.runtime import ZoneRuntime


# ---------------------------------------------------------------- №11: режим „симулация“


# ---------------------------------------------------------------- мост → ефир
def _bridge():
    e = E.BridgeEngine(pool=None)
    st = E.BridgeState(id="b", name="b", remote_host="h", remote_port=1, direction="inbound")
    st.new_counters()
    e.bridges["b"] = st
    e._queues["b"] = asyncio.Queue(maxsize=2)
    e.stats["b"] = E.BridgeStats()
    return e, st


async def _through_bridge(monkeypatch, topics, topic_map=()):
    e, st = _bridge()
    st.topic_map = list(topic_map)
    from app.bridge.guards import GuardSet, Shared, legacy_config
    e.guard_sets["b"] = GuardSet("b", Shared(), legacy_config(1000))
    msgs = [types.SimpleNamespace(topic=t, payload=p, properties=None) for t, p in topics]

    class Client:
        def __init__(self, **k): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False

        @property
        def messages(self):
            async def it():
                for m in msgs:
                    yield m
                e._stop.set()
            return it()

    async def nop(*a, **k): pass
    out = []

    async def pub(topic, payload, origin): out.append(topic)
    monkeypatch.setattr(E.aiomqtt, "Client", Client)
    monkeypatch.setattr(E, "subscribe_checked", nop)
    e._state_event = e._set_health_db = e._record = e._guard_events = nop
    e._publish_local = pub
    await asyncio.wait_for(e._inbound_loop("b"), 5)
    return out, st


async def test_bridge_never_commands_the_radio(monkeypatch):
    cmd = json.dumps({"from": 0xAABBCCDD, "type": "sendtext", "payload": "hi", "channel": 0}).encode()
    txt = json.dumps({"from": 5, "id": 9, "sender": "!aabbccdd", "type": "text", "payload": {"text": "x"}}).encode()
    out, st = await _through_bridge(monkeypatch, [
        ("msh/EU_868/2/json/mqtt/!aabbccdd", cmd),
        ("msh/2/json/mqtt/", cmd),
        ("dom/2/json/mqtt/!aabbccdd", cmd),                       # собствен корен
        ("msh/EU_868/2/json/LongFast/!aabbccdd", txt)])           # обикновеният трафик минава
    assert out == ["msh/EU_868/2/json/LongFast/!aabbccdd"]
    assert st.counters["downlink_blocked"] == 3


# ---------------------------------------------------------------- №3: mg_origin
async def _origin(topic, ups, mode, payload=b"{}"):
    z = ZoneRuntime(None)
    z.stamp_active, z.stamp_mode = mode is not None, mode
    ing = IngestService(pool=None, bridge=None)
    ing.zones, seen = z, {}

    def stop(t, u, o, g):
        seen.update(origin=o, user=u)
        raise RuntimeError("stop")
    ing._classify = stop
    m = types.SimpleNamespace(topic=topic, payload=payload, retain=False,
                              properties=types.SimpleNamespace(UserProperty=ups))
    with pytest.raises(RuntimeError, match="stop"):
        await ing._handle(None, m)
    return seen


SVC = settings().emqx_ingest_user


@pytest.mark.parametrize("mode,topic,ups", [
    ("rule", "sensors/t1", [("mg_origin", "routing:z")]),
    ("rule", "sensors/t1", [("mg_origin", "out:z")]),                               # иначе изчезва безследно
    ("rule", "sensors/t1", [("mg_user", SVC), ("mg_origin", "routing:z")]),         # подправен служебен потребител
    ("rule", "mg/stamped/msh/EU/2/e/c/!aabbccdd", [("mg_user", ""), ("mg_origin", "routing:z")]),
    ("rule", "sensors/t1", [("mg_origin", "routing:z"), ("mg_sig", "00" * 32)]),
    ("rule", "sensors/t1", [("mg_origin", "routing:z"), ("mg_sig", sign("routing:z", "sensors/t2", b"{}"))]),
    ("transform", "sensors/t1", [("mg_user", "x"), ("mg_origin", "routing:z")]),
    (None, "sensors/t1", [("mg_origin", "routing:z")]),                             # EMQX не слага mg_user
])
async def test_03_forged_origin(mode, topic, ups):
    s = await _origin(topic, ups, mode)
    assert s["origin"] == "local" and s["user"] != SVC


@pytest.mark.parametrize("mode", ["rule", "transform", None])
async def test_03_platform_origin_is_kept(mode):
    s = await _origin("sensors/t1", signed_props("routing:z", "sensors/t1", b"{}"), mode)
    assert s["origin"] == "routing:z"


async def test_03_both_publishers_sign():
    sent = []

    class C:
        async def publish(self, topic, payload=None, qos=0, retain=False, properties=None):
            sent.append((topic, payload, properties.UserProperty))
    ing = IngestService(pool=None, bridge=None)
    ing._client = C()
    await ing.publish_local("alerts/x", "текст".encode(), "routing:z")
    e, _ = _bridge()
    e._local_pub = C()
    await e._publish_local("msh/a", b"\x00\x01", "bridge:b")
    for (t, p, ups), o in zip(sent, ("routing:z", "bridge:b")):
        assert [tuple(u) for u in ups] == signed_props(o, t, p)


# ---------------------------------------------------------------- №24: входящ hook
def _hook(ts_off, calls):
    from fastapi import FastAPI
    from starlette.testclient import TestClient

    from app.routes import hooks
    hooks._sigs.clear()
    hooks._hits.clear()

    class Pool:
        async def fetchrow(self, *a): return {"secret_enc": "e", "enabled": True}

    async def nop(*a, **k): pass
    app = FastAPI()
    app.include_router(hooks.router)
    app.state.pool, app.state.automation = Pool(), types.SimpleNamespace(fire_hook=lambda *a: None)
    base, now, out = time.time(), [0.0], []
    clock = types.SimpleNamespace(time=lambda: base + now[0], monotonic=lambda: 1e6 + now[0])
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(hooks, "decrypt", lambda e: {"secret": "s"})
        mp.setattr(hooks, "audit", nop)
        mp.setattr("app.channels.adapters.time", clock)
        mp.setattr(hooks, "time", clock)
        ts, body = str(base + ts_off), b'{"a":1}'
        sig = hmac.new(b"s", ts.encode() + b"." + body, hashlib.sha256).hexdigest()
        with TestClient(app) as c:
            for at, form in calls:
                now[0] = at
                out.append(c.post("/v1/hooks/h", content=body, headers={
                    hooks.TIMESTAMP_HEADER: ts, hooks.SIGNATURE_HEADER: form(sig)}).status_code)
    return out


def test_24_replay_window_and_spelling():
    full = "sha256={}".format
    assert _hook(0, [(0, full), (299, full), (310, full)]) == [202, 409, 401]
    assert _hook(290, [(0, full), (310, full), (580, full)]) == [202, 409, 409]          # час напред
    assert _hook(0, [(0, full), (1, str), (2, lambda s: full(s.upper()))]) == [202, 409, 409]


async def test_24_body_without_length_is_capped():
    from starlette.requests import Request

    from app.routes import hooks
    read = [0]

    async def recv():
        read[0] += 65536
        return {"type": "http.request", "body": b"x" * 65536, "more_body": read[0] < 20 * 2**20}
    rq = Request({"type": "http", "method": "POST", "path": "/", "headers": [], "query_string": b""}, recv)
    with pytest.raises(hooks.HTTPException) as ei:
        await hooks.incoming("h", rq)
    assert ei.value.status_code == 413 and read[0] <= 2 * 65536


# ---------------------------------------------------------------- №17, №30, B22…: отмяна при спиране
class _Cancel:
    """База, в която записът е отменен."""
    def acquire(self): return self
    def transaction(self): return self
    async def __aenter__(self): return self
    async def __aexit__(self, *a): return False
    async def executemany(self, *a): raise asyncio.CancelledError()
    execute = executemany


async def _cancelled(coro):
    with pytest.raises(asyncio.CancelledError):
        await coro


async def test_17_cancel_before_commit_frees_the_key():
    ing, m = IngestService(pool=None, bridge=None), {"packet_id": 7, "node_id": "!aa"}

    async def inner(c, msg):
        ing.mesh_duplicate("local", m)
        raise asyncio.CancelledError()
    ing._handle_inner = inner
    await _cancelled(ing._handle(None, None))
    assert ing.mesh_duplicate("local", m) is False


async def test_30_automation_keeps_journal_and_state():
    from app.automation.engine import RuleState
    from app.automation.service import AutomationService
    a = AutomationService(pool=_Cancel())
    row = ("r", "k", None, "ok", None, False, "{}")
    a._journal = [row]
    await _cancelled(a._flush())
    assert a._journal == [row]
    a._journal, st = [], RuleState()
    a.states["r"] = st
    st.dirty.add("n1")
    await _cancelled(a._flush())
    assert "n1" in st.dirty


async def test_cancel_keeps_counters():
    from app.policy.runtime import PolicyRuntime
    z = ZoneRuntime(_Cancel())
    z._pending = {("m", "a", "b", "allow"): 3}
    await _cancelled(z.flush())
    assert z._pending == {("m", "a", "b", "allow"): 3}
    p = PolicyRuntime(_Cancel())
    p._pending, p._hits = {("r", "m", "deny"): 2}, {"r": [2, 1.0]}
    await _cancelled(p.flush())
    assert p._pending == {("r", "m", "deny"): 2} and p._hits == {"r": [2, 1.0]}


async def test_policy_rowwise_does_not_count_twice():
    """Връзката пада след първия записан ред: връща се само вторият."""
    from app.policy.runtime import PolicyRuntime

    class P(_Cancel):
        n = 0
        async def execute(self, *a):
            self.n += 1
            if self.n > 1:
                raise ConnectionError("падна")
    p = PolicyRuntime(P())
    p._pending = {("r1", "m", "deny"): 2, ("r2", "m", "deny"): 5}
    await p._flush_rowwise()
    assert p._pending == {("r2", "m", "deny"): 5}


@pytest.mark.parametrize("exc", [RuntimeError("x"), asyncio.CancelledError()])
async def test_b22_unsent_returns_to_queue(monkeypatch, exc):
    e, _ = _bridge()

    class C:
        def __init__(self, **k): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def publish(self, *a, **k): raise exc

    async def nop(*a, **k): pass
    monkeypatch.setattr(E.aiomqtt, "Client", C)
    e._state_event = e._set_health_db = nop
    e._queues["b"].put_nowait(("t", b"p", 0, False))
    t = asyncio.create_task(e._bridge_loop("b"))
    await asyncio.sleep(0.05)
    t.cancel()
    await asyncio.gather(t, return_exceptions=True)
    assert e._queues["b"].qsize() == 1


# ---------------------------------------------------------------- №21: повторният есенен час (25.10.2026, 04:00 → 03:00)
def _fires(expr, start, minutes):
    from app.automation.cron import due
    last, n = None, 0
    for i in range(minutes):
        for _ in range(2):                                   # проверява се по няколко пъти в минута
            ok, key = due(expr, start + dt.timedelta(minutes=i), last)
            if ok:
                n, last = n + 1, key
    return n


@pytest.mark.parametrize("expr,want", [
    ("*/5 * * * *", 24), ("30 * * * *", 2), ("30 3 * * *", 1), ("0,30 3 * * *", 2)])
def test_21_repeated_hour(expr, want):
    assert _fires(expr, dt.datetime(2026, 10, 25, 0, 0, tzinfo=dt.timezone.utc), 120) == want


# ---------------------------------------------------------------- по-рано поправени, без тест досега
def test_18_nodeinfo_is_decoded_not_partial():
    from app.ingest.mesh_decode import decode_envelope_protobuf
    from tests.unit.test_bugs1_review import _f32, _ld, _vi
    u = _ld(1, b"!00000005") + _ld(2, b"Long") + _ld(3, b"SH")
    o = decode_envelope_protobuf(_ld(1, _vi(1, 5) + _ld(4, _vi(1, 4) + _ld(2, u)) + _f32(6, 7))
                                 + _ld(2, b"c") + _ld(3, b"!aabbccdd"))
    assert o["decode_status"] == "decoded"


def test_28_signed_from():
    from app.ingest.mesh_decode import envelope_info
    o = envelope_info(json.dumps({"from": -1412567279, "id": 9, "type": "text", "payload": {"text": "x"}}))
    assert o["node_id"] == f"!{-1412567279 & 0xFFFFFFFF:08x}"


async def test_27_inbound_waits_for_release():
    e, _ = _bridge()
    started = []

    async def loop(b):
        started.append(b)
        await asyncio.sleep(9)
    e._inbound_loop, e.hold_inbound = loop, True
    await e._sync_tasks("b")
    await asyncio.sleep(0)
    assert started == []
    await e.release_inbound()
    await asyncio.sleep(0)
    assert started == ["b"]
    for t in e._tasks["b"].values():
        t.cancel()


async def test_12_rule_does_not_trigger_itself(monkeypatch):
    from app.automation import service as S
    from app.automation.bus import AutoEvent
    a, hit = S.AutomationService(pool=None), []
    a.rules = types.SimpleNamespace(for_kind=lambda k: [
        types.SimpleNamespace(id=i, name=n, origin="user", kind="mqtt.topic") for i, n in (("1", "Аз"), ("2", "Друг"))])
    a._out_wants = lambda k: False

    async def enrich(ev): return {}
    a.enrich = enrich

    def ev(rule, *x, **k):
        hit.append(rule.id)
        return types.SimpleNamespace(status="nomatch")
    monkeypatch.setattr(S, "evaluate", ev)
    await a.process(AutoEvent("mqtt.topic", time.time(), None, {}, "alerts/x", "automation:Аз", {}))
    assert hit == ["2"]


@pytest.mark.parametrize("exc", [RuntimeError("разкачи се"), asyncio.CancelledError()])
async def test_23_gone_client_leaves_the_hub(monkeypatch, exc):
    from app.routes import ext

    class Hub:
        def __init__(self): self.clients, self.counters = set(), {"auth_failed": 0}
        def add(self, c): self.clients.add(c)
        def remove(self, c): self.clients.discard(c)
        def can_subscribe(self, *a): return True
    hub = Hub()

    class WS:
        app = types.SimpleNamespace(state=types.SimpleNamespace(ext_hub=hub, pool=None))
        headers, query_params = {"authorization": "Bearer t"}, {}
        client = types.SimpleNamespace(host="1.1.1.1")
        async def accept(self, *a, **k): pass
        async def receive(self): return {"type": "websocket.receive", "text": '{"auth": "t"}'}
        async def send_json(self, d): raise exc
        async def close(self, *a, **k): pass

    async def auth(*a):
        return types.SimpleNamespace(can=lambda s: True, name="t", scopes=[])
    monkeypatch.setattr(ext, "authenticate", auth)
    monkeypatch.setattr(ext, "client_ip", lambda ws: "1.1.1.1")
    monkeypatch.setattr(ext, "ExtClient", lambda p: object())
    try:
        await _ws_endpoint(ext)(WS())
    except asyncio.CancelledError:
        pass
    assert hub.clients == set()


def _ws_endpoint(ext):
    return next(r.endpoint for r in ext.router.routes if type(r).__name__ == "APIWebSocketRoute")


async def test_32_reload_keeps_limiter_and_dedupe():
    e, _ = _bridge()

    class P:
        async def fetch(self, q, *a):
            if "FROM bridge_configs WHERE enabled" in q:
                return [dict(id="b", name="b", remote_host="h", remote_port=1, direction="outbound", remote_username=None,
                             remote_password=None, topic_map="[]", rate_limit_per_min=2, role=None, region_filter=None)]
            if "SELECT id FROM bridge_configs" in q:
                return [{"id": "b"}]
            if "bridge_rules" in q:
                return [dict(kind="allow", topic_pattern="#", payload_type=None, priority=1, reason="")]
            return []
        async def fetchval(self, *a): return "false"
        async def executemany(self, *a): pass
    e.pool = P()
    e.bridges.clear()
    await e.load()
    p = e.bridges["b"].policy
    assert [p.decide(f"a/{i}", bytes([i]), "t", "local").action for i in (1, 2, 3)] == ["forward", "forward", "rate_limited"]
    await e.load()
    assert e.bridges["b"].policy.decide("a/4", b"4", "t", "local").action == "rate_limited"


async def test_33_failed_local_publish_is_counted(monkeypatch):
    async def boom(*a): raise RuntimeError("локалният брокер падна")
    seen = {}
    real = E.BridgeEngine._inbound_loop

    async def loop(self, bid):
        self._publish_local = boom
        seen["e"] = self
        await real(self, bid)
    monkeypatch.setattr(E.BridgeEngine, "_inbound_loop", loop)
    _, st = await _through_bridge(monkeypatch, [("msh/EU_868/2/json/LongFast/!aabbccdd", json.dumps(
        {"from": 5, "id": 9, "sender": "!aabbccdd", "type": "text", "payload": {"text": "x"}}).encode())])
    assert st.counters["publish_error"] == 1 and seen["e"].stats["b"].since_start["publish_error"] == 1


# ---------------------------------------------------------------- подетап 1.2: MQTT потребител от екрана
@pytest.mark.parametrize("name,topics,bad", [
    ("gw-sofia", ["msh/#"], None), ("a.b@c", ["msh/+/2/e/+/!a1b2c3d4", "x"], None),
    (SVC, ["#"], "username"), (SVC.upper(), ["#"], "username"), ("nm-meshcontrol-1", ["#"], "username"), ("tst-gw", ["#"], "username"),
    ("гейт", ["#"], "username"), ("a", ["#"], "username"), ("a/b", ["#"], "username"),
    ("ok1", [], "topics"), ("ok1", ["a/#/b"], "topics"), ("ok1", ["a+/b"], "topics"), ("ok1", ["$SYS/#"], "topics")])
def test_12b_credential_input(name, topics, bad):
    from app.routes.broker import credential_error
    err = credential_error(name, topics, SVC)
    assert (err is None) if bad is None else err.startswith(bad)


def test_probe_reason():
    from app.bridge.probe import reason_of
    from app.mqtt_sub import SubscribeRefused
    rc = lambda v: type("E", (Exception,), {"rc": v})("x")
    assert [reason_of(e) for e in (rc(134), rc(5), SubscribeRefused("x"), OSError("[Errno 111] Connection refused"),
                                   asyncio.TimeoutError(), OSError("no route"))] == \
        ["auth", "auth", "subscribe_refused", "refused", "timeout", "unreachable"]
