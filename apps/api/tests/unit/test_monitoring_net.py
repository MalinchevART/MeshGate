"""„Наблюдение“: едно правило за състоянието, пътят през гейта, най-доброто време по местния час, плочките на картата."""
import datetime as dt

import pytest

from app import servicelog
from app.maptiles import Tiles, kind, valid
from app.monitoring import best_hours, gateway_health, live_state, why_unnamed

NOW = dt.datetime(2026, 12, 26, 12, 0, tzinfo=dt.timezone.utc)


def ago(**k):
    return NOW - dt.timedelta(**k)


def test_state_is_the_same_rule_as_points():
    from app.endpoints.model import state_of
    for d, want, pt in ((dict(minutes=29), "online", "live"), (dict(minutes=31), "idle", "idle"),
                        (dict(hours=23), "idle", "idle"), (dict(hours=25), "offline", "silent")):
        assert live_state(ago(**d), NOW) == want and state_of(ago(**d), NOW) == pt
    assert live_state(None, NOW) == "offline"


def test_gateway_down_is_quick_only_for_watched():
    assert gateway_health(ago(minutes=45), True, now=NOW) == "down"
    assert gateway_health(ago(minutes=45), False, now=NOW) == "quiet"
    assert gateway_health(ago(hours=30), False, now=NOW) == "down"
    assert gateway_health(ago(days=8), True, now=NOW) == "gone"
    assert gateway_health(ago(minutes=5), False, 5, 100, NOW) == "deaf"
    assert gateway_health(ago(minutes=5), False, 1, 10, NOW) == "up"        # малко трафик не е оглушаване


def test_why_unnamed():
    assert why_unnamed(5, 9, True) is None
    assert why_unnamed(5, 9, False) == "waiting"
    assert why_unnamed(0, 9, False) == "own_key"
    assert why_unnamed(0, 0, False, True) == "relay_only"
    assert why_unnamed(0, 0, False) == "silent"


def test_best_hour_in_local_time():
    cells = [{"dow": d, "h": h, "snr": 10.0 if h == 20 else 2.0} for d in range(1, 8) for h in range(24)]
    v = best_hours(cells, 6, 20, 7)
    assert v["action"] == "now"
    cells = [{"dow": d, "h": h, "snr": 10.0 if h in (3, 20) else 2.0 + (h % 5)} for d in range(1, 8) for h in range(24)]
    v = best_hours(cells, 7, 21, 3)
    assert v["action"] == "later" and v["short_history"]
    assert best_hours([], 1, 1, 0) == {"action": "no_data"}


def test_service_log_goes_to_its_service():
    import logging
    r = servicelog.Ring(10)
    for n in ("meshgate.bridge", "meshgate.ingest", "x"):
        r.emit(logging.LogRecord(n, logging.INFO, "", 0, "ред " + n, (), None))
    assert len(r.lines("bridges")) == 1 and "meshgate.bridge" in r.lines("bridges")[0]
    assert len(r.lines()) == 3


PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 20


async def test_tiles_cache_and_offline(tmp_path):
    calls = []

    async def ok(url):
        calls.append(url)
        return PNG
    t = Tiles(str(tmp_path), ok)
    assert (await t.get("street", 7, 71, 47))[1] == "image/png"
    assert (await t.get("street", 7, 71, 47))[0] == PNG and len(calls) == 1      # второто е от кеша

    async def html(url):
        calls.append(url)
        return b"<html>error</html>"
    t.fetch = html
    assert await t.get("topo", 7, 71, 47) is None and not list(tmp_path.glob("topo/**/47"))

    async def down(url):
        calls.append(url)
        raise OSError("няма интернет")
    t.fetch = down
    n = len(calls)
    assert await t.get("street", 7, 1, 1) is None and await t.get("street", 7, 1, 2) is None
    assert len(calls) == n + 1                                                   # не чака на всяка плочка


@pytest.mark.parametrize("a", [("street", 3, 8, 0), ("street", -1, 0, 0), ("../etc", 1, 0, 0), ("street", 19, 0, 0)])
def test_bad_tiles_are_refused(a):
    assert not valid(*a)


def test_kind_only_pictures():
    assert kind(b"\xff\xd8\xff\xe0") == "image/jpeg" and kind(b"GIF89a") is None


async def test_battery_event_without_node_does_not_stop_the_alarms():
    """{"battery": 5} от друга програма няма възел: преди (сверката с наблюдаваните) това събаряше целия цикъл на алармите."""
    from app.critical import CriticalEngine

    class Pool:
        async def fetch(self, q, *a):
            if "favorites" in q:
                return [("!a1b2c3d4",)]
            if "gateways" in q:
                return []
            return [{"node": None, "bat": 5}, {"node": "!A1B2C3D4", "bat": 5}, {"node": "!99999999", "bat": 5}]

    e = CriticalEngine.__new__(CriticalEngine)
    e.pool = Pool()
    assert [r["node"] for r in await e._battery_rows()] == ["!A1B2C3D4"]
