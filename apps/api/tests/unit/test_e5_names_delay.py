"""22.12.2026 (тестовата мрежа, точка 10): известията чакаха 15–33 s справката за имената.
Имената идват от базата, но бавната база не бива да държи опашката на известията и автоматизацията."""
import asyncio
import time

import pytest

from app import names as names_mod
from app.names import NameResolver
from app.notify.engine import NotificationEngine

ROW = {"node_id": "!7e570011", "long_name": "Старо", "short_name": "С", "alias": None, "name_quality": "ok",
       "hw_model": None, "role": None, "mapreport_name": None, "old_name": None, "old_at": None}


class SlowPool:
    def __init__(self):
        self.delay, self.calls, self.name, self.fail = 0.0, 0, "Старо", False

    async def fetch(self, *_a):
        self.calls += 1
        name = self.name                     # каквото е било записано в началото на заявката
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.fail:
            raise RuntimeError("базата я няма")
        return [{**ROW, "long_name": name}]


@pytest.mark.asyncio
async def test_slow_reload_does_not_hold_the_caller():
    p = SlowPool()
    r = NameResolver(p)
    assert (await r.info("!7e570011"))["title"] == "Старо"
    p.delay, p.name = 1.6, "Ново"
    r.invalidate()
    t = time.monotonic()
    got = await r.info("!7e570011")
    assert time.monotonic() - t < 1.4 and got["title"] == "Старо"      # последното известно име
    await asyncio.sleep(0.9)
    assert (await r.info("!7e570011"))["title"] == "Ново"               # презареждането е свършило отзад
    assert p.calls == 2


@pytest.mark.asyncio
async def test_many_callers_share_one_reload():
    p = SlowPool()
    p.delay = 0.05
    r = NameResolver(p)
    got = await asyncio.gather(*(r.info("!7e570011") for _ in range(20)))
    assert {g["title"] for g in got} == {"Старо"} and p.calls == 1


@pytest.mark.asyncio
async def test_write_during_reload_is_not_lost():
    p = SlowPool()
    r = NameResolver(p)
    await r.info("!7e570011")
    p.delay = 0.2
    r.invalidate()
    first = asyncio.create_task(r.info("!7e570011"))
    await asyncio.sleep(0.05)
    p.name = "Ново"                          # записано, докато презареждането вече чете
    r.invalidate()
    assert (await r.info("!7e570011"))["title"] == "Ново"
    await first


@pytest.mark.asyncio
async def test_caller_during_reload_gets_the_new_name():
    """Втори викащ, докато презареждането тече (без ново invalidate), не минава със старото име."""
    p = SlowPool()
    r = NameResolver(p)
    await r.info("!7e570011")
    p.delay, p.name = 0.1, "Ново"
    r.invalidate()
    first = asyncio.create_task(r.info("!7e570011"))
    await asyncio.sleep(0.02)
    assert (await r.info("!7e570011"))["title"] == "Ново" and (await first)["title"] == "Ново"
    assert p.calls == 2


@pytest.mark.asyncio
async def test_slow_base_and_constant_writes_cost_one_wait_not_one_per_message():
    p = SlowPool()
    r = NameResolver(p)
    await r.info("!7e570011")
    p.delay = 1.3
    t = time.monotonic()
    for _ in range(8):                      # всяко известие заварва ново име в мрежата
        r.invalidate()
        await r.info("!7e570011")
        await asyncio.sleep(0.2)
    assert time.monotonic() - t < 8 * 0.2 + 2.0
    await r.stop()


@pytest.mark.asyncio
async def test_failing_base_is_not_hammered():
    p = SlowPool()
    r = NameResolver(p)
    await r.info("!7e570011")
    p.fail = True
    for _ in range(10):
        r.invalidate()
        await r.info("!7e570011")
    assert p.calls == 2


@pytest.mark.asyncio
async def test_failed_reload_keeps_last_names_but_first_load_raises():
    p = SlowPool()
    p.fail = True
    r = NameResolver(p)
    with pytest.raises(RuntimeError):
        await r.info("!7e570011")
    p.fail = False
    assert (await r.info("!7e570011"))["title"] == "Старо"
    p.fail = True
    r.invalidate()
    assert (await r.info("!7e570011"))["title"] == "Старо"


def test_history_is_read_once_not_per_node():
    assert names_mod.NAMES_SQL.count("DISTINCT ON") == 2 and "LIMIT 1" not in names_mod.NAMES_SQL


def _ch(cid):
    return {"id": cid, "name": cid, "kind": "webhook", "topic_pattern": "alerts/#", "config": {},
            "min_interval_s": 0, "enabled": True}


@pytest.mark.asyncio
async def test_channel_deleted_while_waiting_gets_nothing():
    e = NotificationEngine(pool=None)
    sent, logged = [], []

    async def send(ch, topic, message):
        sent.append(ch["id"])
        e.channels = {"a": e.channels["a"]}          # докато „a“ се праща, „b“ е изтрит

    async def log_(ch, *a, **k):
        logged.append(ch["id"])

    e._send, e._log = send, log_
    e.channels = {"a": _ch("a"), "b": _ch("b")}
    await e._dispatch("alerts/x", None, "local")
    assert sent == ["a"] and logged == ["a"]


@pytest.mark.asyncio
async def test_idle_is_false_while_sending():
    e = NotificationEngine(pool=None)
    gate, seen = asyncio.Event(), []

    async def send(ch, topic, message):
        seen.append(e.idle())
        await gate.wait()

    async def log_(*a, **k):
        pass

    e._send, e._log = send, log_
    e.channels = {"a": _ch("a")}
    w = asyncio.create_task(e._run())
    try:
        e.handle_local("alerts/x", None, "local")
        await asyncio.sleep(0.05)
        assert seen == [False] and not e.idle()
        gate.set()
        await asyncio.sleep(0.05)
        assert e.idle()
    finally:
        w.cancel()


