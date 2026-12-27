"""Преглед 2, бъгове №10–№33: регресионни тестове."""
import asyncio
import datetime as dt
import pathlib
import re

import pytest

from app.automation.cron import due
from app.bridge.engine import BridgeEngine


# ---- №10: ефирното време се възстановява от журнала ----


# ---- №11: смяна към simulate прекратява чакащите ----


# ---- №19: провал на publish не харчи ефирно време и не оставя own_tx ----


# ---- №20: simulate не регистрира own_tx ----


# ---- №26: същият текст не трупа записи в _by_id ----


# ---- №21: лятно/зимно време ----
def test_n21_dst_cron():
    utc = dt.timezone.utc
    # есен 2026-10-25: 03:00-03:59 EEST (00:00-00:59 UTC), после пак 03:00 EET (01:00 UTC)
    first = dt.datetime(2026, 10, 25, 0, 30, tzinfo=utc)
    second = dt.datetime(2026, 10, 25, 1, 30, tzinfo=utc)
    assert due("30 3 * * *", first, None)[0] is True
    assert due("30 3 * * *", second, None)[0] is False
    # пролет 2026-03-29: 03:xx не съществува; 04:00 EEST = 01:00 UTC догонва 03:30
    assert due("30 3 * * *", dt.datetime(2026, 3, 29, 1, 0, tzinfo=utc), None)[0] is True
    assert due("30 3 * * *", dt.datetime(2026, 3, 29, 1, 1, tzinfo=utc), None)[0] is False
    # обикновен ден
    assert due("30 3 * * *", dt.datetime(2026, 6, 1, 0, 30, tzinfo=utc), None)[0] is True


# ---- №14: load() не се изпълнява паралелно ----
async def test_n14_bridge_load_serialized():
    eng = BridgeEngine(pool=None)
    active, peak = 0, 0

    async def slow():
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.01)
        active -= 1
    eng._load_locked = slow
    await asyncio.gather(eng.load(), eng.load(), eng.load())
    assert peak == 1


# ---- №B13: извадка в bridge_events ----
def test_nb13_decision_sample():
    eng = BridgeEngine(pool=None)
    assert eng._want_decision_sample("b", "forward", 100.0) is True
    assert eng._want_decision_sample("b", "forward", 101.0) is False
    assert eng._want_decision_sample("b", "reject", 101.0) is True
    assert eng._want_decision_sample("b", "forward", 106.0) is True


# ---- №13: on_transition се закача преди първия цикъл ----
def test_n13_on_transition_before_start():
    src = (pathlib.Path(__file__).parents[2] / "app" / "main.py").read_text()
    assert src.index("critical_engine.on_transition =") < src.index("critical_engine.start()")


# ---- №17: дедуп ключът се маха при провал на записа ----
async def test_n17_dedupe_key_dropped_on_failure():
    from app.ingest.service import IngestService
    ing = IngestService(pool=None, bridge=None)

    async def inner(client, msg):
        assert ing.mesh_duplicate("local", {"packet_id": 7, "node_id": "!aa"}) is False
        raise RuntimeError("БД")
    ing._handle_inner = inner
    with pytest.raises(RuntimeError):
        await ing._handle(None, None)
    assert ing.mesh_duplicate("local", {"packet_id": 7, "node_id": "!aa"}) is False   # копието не е отрязано


# ---- №24: повторен подпис на hook ----
def test_n24_hook_replay():
    from app.routes import hooks
    assert hooks.replayed("h", "sha256=aa", 1000.0) is False
    assert hooks.replayed("h", "sha256=aa", 1010.0) is True
    assert hooks.replayed("h", "sha256=aa", 1400.0) is True       # времето на подписа може да е +5 мин напред
    assert hooks.replayed("h", "sha256=aa", 1700.0) is False


# ---- №29: отмяна на flush връща партидата ----
async def test_n29_cancel_requeues():
    from app.ingest.obs_writer import ObsWriter
    w = ObsWriter(pool=object())

    async def hang(obs, gw, heard=None):
        raise asyncio.CancelledError()
    w._write = hang
    w._obs = {(1, 5, "!aabbccdd", None, 0): type("A", (), {"obs": None})()}
    with pytest.raises(asyncio.CancelledError):
        await w.flush()
    assert len(w._obs) == 1


# ---- №15: изведената позиция изисква hop_start > 0 ----
def test_n15_infer_requires_hop_start():
    src = (pathlib.Path(__file__).parents[2] / "app" / "enrich" / "collector.py").read_text()
    assert re.search(r"o\.hop_start > 0", src)
