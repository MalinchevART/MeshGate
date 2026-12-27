"""Ф1: ObsWriter (натрупване, изпразване, граници), помощници за дялове,
obs_from_mesh / decode_obs."""
import asyncio
import datetime as dt
import json

import pytest

from app.ingest.obs_writer import (
    Obs, ObsWriter, decode_obs, obs_from_mesh, partition_day, partition_name,
    partitions_to_drop, utc_day,
)

BID = "11111111-2222-3333-4444-555555555555"


def mk(ts=1_800_000_000.0, **kw):
    base = dict(mesh_from=0x2C1A5B3C, packet_id=77, gateway_id="!aabbccdd",
                bridge_id=None, ts=ts, channel="LongFast", portnum=1,
                hop_start=3, hop_limit=2, via_mqtt=False, snr=None, rssi=None, size=5)
    base.update(kw)
    return Obs(**base)


class FakeConn:
    def __init__(self, log, fail=0):
        self.log, self.fail = log, fail

    async def executemany(self, sql, rows):
        if self.fail:
            self.fail -= 1
            raise RuntimeError("db down")
        self.log.append((sql.split()[2], [tuple(r) for r in rows]))

    def transaction(self):
        class T:
            async def __aenter__(s): return s
            async def __aexit__(s, *a): return False
        return T()


class FakePool:
    def __init__(self, fail=0):
        self.log, self.conn = [], None
        self.conn = FakeConn(self.log, fail)

    def acquire(self):
        conn = self.conn

        class A:
            async def __aenter__(s): return conn
            async def __aexit__(s, *a): return False
        return A()


def test_aggregation_copies_and_best_snr():
    w = ObsWriter(None)
    assert w.record(mk(ts=100.0, snr=-5.0, rssi=-100))
    w.record(mk(ts=101.0, snr=4.5, rssi=-80))
    w.record(mk(ts=102.0, snr=-1.0, rssi=-90))
    assert len(w._obs) == 1
    a = next(iter(w._obs.values()))
    assert (a.copies, a.first_ts, a.last_ts, a.snr, a.rssi) == (3, 100.0, 102.0, 4.5, -80)
    assert w.counters["recorded"] == 3


def test_distinct_keys_gateway_bridge_from_day():
    w = ObsWriter(None)
    w.record(mk())
    w.record(mk(gateway_id="!11111111"))        # друг гейт
    w.record(mk(bridge_id=BID))                 # друг мост (същият гейт)
    w.record(mk(mesh_from=5))                   # друг подател, същото packet_id
    w.record(mk(ts=1_800_000_000.0 + 86400))    # друг ден
    assert len(w._obs) == 5
    assert w.record(None) is False


def test_bounded_memory_drops_above_hard_cap():
    w = ObsWriter(None, max_keys=3)
    for i in range(10):
        w.record(mk(packet_id=i + 1))
    assert len(w._obs) == 6                      # 2 × max_keys
    assert w.counters["dropped_overflow"] == 4
    assert w._wake.is_set()                      # поискано е ранно изпразване


@pytest.mark.asyncio
async def test_flush_writes_rows_and_gateway_counters():
    pool = FakePool()
    w = ObsWriter(pool)
    w.record(mk(ts=100.0, snr=2.0, rssi=-70))
    w.record(mk(ts=105.0, snr=1.0, rssi=-75))
    w.record(mk(packet_id=78, bridge_id=BID))
    w.count_gateway("!aabbccdd", "LongFast", 100.0)
    w.count_gateway("!aabbccdd", "LongFast", 110.0)
    w.count_gateway("bridge:x", None, 90.0)
    n = await w.flush()
    assert n == 2
    kinds = [k for k, _ in pool.log]
    assert kinds == ["packet_obs", "gateway_channels", "gateways"]
    obs_rows = dict(pool.log)["packet_obs"]
    r = next(x for x in obs_rows if x[1] == 77)
    assert r[7] == 2 and r[13] == 2.0 and r[14] == -70           # copies, snr, rssi
    assert r[3] is None and next(x for x in obs_rows if x[1] == 78)[3] == BID
    gwc = dict(pool.log)["gateway_channels"]
    assert (("!aabbccdd", "LongFast", 2) == gwc[0][:3]) and gwc[1][:3] == ("bridge:x", "_other", 1)
    assert w.pending == 0 and w.counters["flushes"] == 1 and w.counters["flushed_rows"] == 2
    assert await w.flush() == 0                                  # празно → нищо


@pytest.mark.asyncio
async def test_failed_flush_requeues_without_losing_counts():
    pool = FakePool(fail=1)
    w = ObsWriter(pool)
    w.record(mk())
    w.record(mk())
    w.count_gateway("!aa", "x")
    assert await w.flush() == 0
    assert w.counters["errors"] == 1 and w.pending == 2
    w.record(mk())                                  # ново копие след провала
    assert await w.flush() == 1
    rows = dict(pool.log)["packet_obs"]
    assert rows[0][7] == 3                          # 2 върнати + 1 ново


@pytest.mark.asyncio
async def test_loop_flushes_periodically_and_on_stop():
    pool = FakePool()
    w = ObsWriter(pool, flush_interval=0.05)
    w.start()
    w.record(mk())
    await asyncio.sleep(0.2)
    assert w.counters["flushes"] >= 1 and w.pending == 0
    w.record(mk(packet_id=99))
    await w.stop()                                  # последно изпразване
    assert w.pending == 0
    assert any(r[1] == 99 for k, rows in pool.log if k == "packet_obs" for r in rows)


def test_partition_naming_and_drop_selection():
    d = dt.date(2026, 11, 10)
    assert partition_name(d) == "packet_obs_20261110"
    assert partition_day("packet_obs_20261110") == d
    assert partition_day("packet_obs_20261310") is None
    assert partition_day("packet_obs_x") is None
    names = ["packet_obs_20261101", "packet_obs_20261103", "packet_obs_20261104",
             "packet_obs_20261110", "packet_obs_20261117", "other_table", "packet_obs_default"]
    # keep 7 дни: cutoff = 10.11 - 7 = 03.11 → стриктно по-стари от 03.11
    assert partitions_to_drop(names, d, 7) == ["packet_obs_20261101"]
    assert partitions_to_drop(names, d, 1) == [
        "packet_obs_20261101", "packet_obs_20261103", "packet_obs_20261104"]
    assert utc_day(0) == dt.date(1970, 1, 1)


def test_obs_from_mesh_and_origin_mapping():
    mesh = {"packet_id": 9, "node_id": "!0000002a", "gateway_id": "!AABB0011",
            "snr": 3.0, "rssi": -90, "portnum_num": 3, "hop_start": 4, "hop_limit": 1,
            "via_mqtt": True, "size": 12, "channel_id": "X"}
    o = obs_from_mesh(mesh, "msh/EU_868/2/e/LongFast/!ffff0000", f"bridge:{BID}", ts=5.0)
    assert (o.mesh_from, o.packet_id, o.gateway_id, o.bridge_id) == (42, 9, "!aabb0011", BID)
    assert o.channel == "LongFast" and o.portnum == 3 and o.via_mqtt is True
    local = obs_from_mesh(mesh, "msh/EU_868/2/e/LongFast/!ffff0000", "local")
    assert local.bridge_id is None
    # гейтът по подразбиране = !xxxx от темата
    del mesh["gateway_id"]
    assert obs_from_mesh(mesh, "msh/EU/2/e/L/!ffff0000", "local").gateway_id == "!ffff0000"
    # без подател/id → няма ухо
    assert obs_from_mesh({**mesh, "node_id": None}, "msh/EU/2/e/L/!1", "local") is None
    assert obs_from_mesh({**mesh, "packet_id": None}, "msh/EU/2/e/L/!1", "local") is None
    assert obs_from_mesh(None, "msh/x", "local") is None
    # чужд origin (routing:…) не е мост
    assert obs_from_mesh(mesh, "msh/EU/2/e/L/!1", "routing:abc").bridge_id is None


def test_decode_obs_from_raw_json_envelope():
    doc = {"id": 321, "from": 100, "to": -1, "sender": "!deadbeef", "hop_start": 3,
           "hop_limit": 3, "decoded": {"portnum": "TEXT_MESSAGE_APP", "text": "hi"}}
    o = decode_obs("msh/EU_868/2/json/LongFast/!deadbeef", json.dumps(doc).encode(),
                   f"bridge:{BID}", ts=7.0)
    assert o.mesh_from == 100 and o.packet_id == 321 and o.gateway_id == "!deadbeef"
    assert o.bridge_id == BID and o.hop_start == 3 and o.channel == "LongFast"
    assert decode_obs("mesh/emul/x", b"{}", "local") is None
    assert decode_obs("msh/EU/2/e/L/!1", b"\xff\x00garbage", "local") is None


def test_e01_new_columns_sanitized():
    import time as _t
    now = int(_t.time())
    base = {"packet_id": 5, "node_id": "!2c1a5b3c", "gateway_id": "!aabbccdd"}
    t = "msh/EU_868/2/e/LongFast/!aabbccdd"
    o = obs_from_mesh({**base, "relay_node": 171, "next_hop": 0, "rx_time": now,
                       "to": 0xFFFFFFFF}, t, "local")
    assert (o.relay_node, o.next_hop, o.rx_time, o.to_node) == (171, 0, now, 0xFFFFFFFF)
    o = obs_from_mesh(base, t, "local")
    assert (o.relay_node, o.next_hop, o.rx_time, o.to_node) == (None,) * 4
    o = obs_from_mesh({**base, "relay_node": 300, "next_hop": -1, "rx_time": 0,
                       "to": 2 ** 40}, t, "local")
    assert (o.relay_node, o.next_hop, o.rx_time, o.to_node) == (None,) * 4
    assert obs_from_mesh({**base, "rx_time": now - 40 * 86400}, t, "local").rx_time is None


async def test_e01_flush_row_carries_new_values():
    import time as _t
    now = int(_t.time())
    pool = FakePool()
    w = ObsWriter(pool)
    w.record(mk(ts=float(now), relay_node=7, next_hop=9, rx_time=now, to_node=42))
    w.record(mk(ts=float(now), packet_id=78))
    await w.flush()
    rows = pool.log[0][1]
    r77, r78 = sorted(rows, key=lambda r: r[1])
    assert r77[17:] == (7, 9, dt.datetime.fromtimestamp(now, dt.timezone.utc), 42)
    assert r78[17:] == (None, None, None, None)
