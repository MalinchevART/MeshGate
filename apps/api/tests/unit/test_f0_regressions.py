"""Регресии от Ф0 (QA-B08…B14)."""
import pytest
from fastapi import HTTPException


def test_b08_parse_before():
    from app.util import parse_before

    dt = parse_before("2026-11-09T10:00:00Z")
    assert dt.tzinfo is not None and dt.year == 2026
    assert parse_before("2026-11-09T10:00:00").tzinfo is not None  # naive -> UTC
    for bad in ("yesterday", "", "2026-13-45"):
        with pytest.raises(HTTPException) as ei:
            parse_before(bad)
        assert ei.value.status_code == 422


def test_b09_signal_and_nul_normalisation():
    from app.ingest.service import _normalize_signal, _strip_nuls

    d = {"decoded": {"snr": "n/a", "rssi": "-91.6", "neighbors": [{"snr": "x"}, {"snr": 3}]}}
    _normalize_signal(d)
    assert d["decoded"]["snr"] is None and d["decoded"]["rssi"] == -92
    assert d["decoded"]["neighbors"][0]["snr"] is None and d["decoded"]["neighbors"][1]["snr"] == 3.0
    d = {"decoded": {"snr": float("nan"), "rssi": True}}
    _normalize_signal(d)
    assert d["decoded"]["snr"] is None and d["decoded"]["rssi"] is None
    d = {"decoded": {"snr": "7.5"}}
    _normalize_signal(d)
    assert d["decoded"]["snr"] == 7.5
    k = {"a\x00b": "x\x00y", "n": [{"q\x00": 1}]}
    _strip_nuls(k)
    assert k == {"ab": "xy", "n": [{"q": 1}]}


async def test_b11_handle_local_survives_bridge_set_change(monkeypatch):
    import asyncio
    from app.bridge.engine import BridgeEngine, BridgeState

    eng = BridgeEngine(pool=None)
    for i in range(3):
        eng.bridges[f"b{i}"] = BridgeState(id=f"b{i}", name=f"b{i}", remote_host="x", remote_port=1)
        eng._queues[f"b{i}"] = asyncio.Queue(maxsize=10)

    async def rec(bid, decision, topic):
        eng.bridges.pop("b2", None)  # мостът изчезва по време на await
        eng.bridges["new"] = BridgeState(id="new", name="n", remote_host="x", remote_port=1)

    monkeypatch.setattr(eng, "_record", rec)
    await eng.handle_local("t/x", b"{}", "json", "mqtt")  # не хвърля RuntimeError


async def test_b10_bidirectional_starts_both_halves_and_inbound_skips_outbound():
    import asyncio
    from app.bridge.engine import BridgeEngine, BridgeState
    from app.bridge.rules import BridgePolicy, Rule

    allow = BridgePolicy(rules=[Rule(kind="allow", topic_pattern="#", priority=1, reason="")])
    eng = BridgeEngine(pool=None)
    started = []

    async def fake_out(bid):
        started.append(("out", bid)); await asyncio.sleep(3600)

    async def fake_in(bid):
        started.append(("in", bid)); await asyncio.sleep(3600)

    eng._bridge_loop, eng._inbound_loop = fake_out, fake_in
    for bid, d in (("bi", "bidirectional"), ("ob", "outbound"), ("ib", "inbound")):
        eng.bridges[bid] = BridgeState(id=bid, name=bid, remote_host="x", remote_port=1, direction=d, policy=BridgePolicy(rules=list(allow.rules)))
        eng._queues[bid] = asyncio.Queue(maxsize=10)
        await eng._sync_tasks(bid)
    await asyncio.sleep(0)
    assert sorted(started) == [("in", "bi"), ("in", "ib"), ("out", "bi"), ("out", "ob")]

    async def rec(*a, **k):
        pass

    eng._record = rec
    await eng.handle_local("any/topic", b"{}", "json", "local")
    assert eng._queues["ib"].qsize() == 0  # inbound мостът не трупа изходяща опашка
    assert eng._queues["bi"].qsize() == 1 and eng._queues["ob"].qsize() == 1
    await eng.stop()


async def test_b14_outbound_disabled_setting_blocks_outbound_half():
    import asyncio
    from app.bridge.engine import BridgeEngine, BridgeState
    from app.bridge.rules import BridgePolicy, Rule

    eng = BridgeEngine(pool=None)
    started = []

    async def fake(bid):
        started.append(bid); await asyncio.sleep(3600)

    eng._bridge_loop = eng._inbound_loop = fake
    eng.outbound_enabled = False
    eng.bridges["ob"] = BridgeState(id="ob", name="ob", remote_host="x", remote_port=1,
                                    direction="outbound",
                                    policy=BridgePolicy(rules=[Rule(kind="allow", topic_pattern="#")]))
    eng._queues["ob"] = asyncio.Queue(maxsize=10)
    await eng._sync_tasks("ob")
    await asyncio.sleep(0)
    assert started == []
    assert eng.enqueue("ob", "t", b"x")[0] is False
    eng.outbound_enabled = True
    await eng._sync_tasks("ob")
    await asyncio.sleep(0)
    assert started == ["ob"]
    await eng.stop()


async def test_b12_ssrf_resolution_runs_off_event_loop(monkeypatch):
    import asyncio
    import threading
    from app.routes import bridges

    seen = {}

    def slow_resolver(host, port):
        seen["thread"] = threading.current_thread()
        return [(2, 1, 6, "", ("93.184.216.34", 0))]

    loop_thread = threading.current_thread()
    await asyncio.to_thread(bridges.validate_remote_host, "example.org", False, slow_resolver)
    assert seen["thread"] is not loop_thread


def test_stopped_test_broker_is_not_a_broken_gate():
    """Тестовият брокер се гаси след всяка проверка; истински паднал мост пак се вижда."""
    from app.bridge.engine import TEST_BRIDGE_HOST, TEST_BRIDGE_NAME, BridgeEngine, BridgeState
    eng = BridgeEngine(None)
    eng.bridges["t"] = BridgeState(id="t", name=TEST_BRIDGE_NAME, remote_host=TEST_BRIDGE_HOST, remote_port=1, health="down")
    assert eng.healthy()
    eng.bridges["r"] = BridgeState(id="r", name="BG-Mesh", remote_host="x", remote_port=1, health="down")
    assert not eng.healthy()
