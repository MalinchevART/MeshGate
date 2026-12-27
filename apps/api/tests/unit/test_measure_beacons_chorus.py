"""Идеи 3 и 9: маяци (кога е трябвало да дойде пакет) и възли в хор."""
import random

from app.measure import beacons as B
from app.measure import chorus as H

DAY = 86400.0
G1, G2, G3 = "!00000001", "!00000002", "!00000003"


def beacon(node, p=1800.0, days=3, gws=(G1, G2), phase=0.0, size=40, until=3 * DAY, drop=lambda k, t: False, ears=None, seed=1):
    rnd, out, k, t = random.Random(seed * 1000 + node), [], 0, phase
    while t < until:
        if not drop(k, t):
            g = ears(k, t) if ears else gws
            if g:
                out.append({"mesh_from": node, "packet_id": k + node * 100000, "ts": t, "port": None, "size": size, "gws": list(g)})
        k += 1
        t += p + rnd.uniform(-4, 4)
    return out


def run(rows, until=3 * DAY):
    items, meta, ss = B.judge(rows, until)
    return {i["subject"]: i for i in items}, meta, ss


LIVE = beacon(99, p=300.0, gws=(G3,), size=77)          # друг възел през цялото време: приемът на MeshGate работи


def test_period_is_found_with_holes_and_random_traffic_is_not_a_beacon():
    by, _, _ = run(beacon(1, drop=lambda k, t: k % 3 == 2))
    assert abs(by["!00000001"]["period_min"] - 30) < 0.5
    rnd, t, rows = random.Random(5), 0.0, []
    for i in range(300):
        t += rnd.expovariate(1 / 900)
        rows.append({"mesh_from": 9, "packet_id": i, "ts": t, "port": None, "size": 40, "gws": [G1]})
    assert run(rows, t)[0] == {}


def test_lost_beats_and_silent_node():
    by, _, _ = run(beacon(1, drop=lambda k, t: k % 3 == 2) + beacon(2) + beacon(3, drop=lambda k, t: t > 3 * DAY - 4 * 3600) + LIVE)
    assert by["!00000001"]["verdict"] == "loses" and 0.62 < by["!00000001"]["share"] < 0.7
    assert by["!00000002"]["verdict"] == "steady" and by["!00000002"]["share"] == 1.0
    s = by["!00000003"]
    assert s["verdict"] == "silent" and s["share"] == 1.0 and s["missed_now"] >= 7      # мълчанието не е „губи се“


def test_long_stop_is_not_counted_as_loss():
    by, _, _ = run(beacon(1, drop=lambda k, t: DAY < t < 1.5 * DAY) + LIVE)
    assert by["!00000001"]["share"] == 1.0


def test_deaf_gateway_not_the_nodes():
    late = 3 * DAY - B.RECENT_S
    rows = sum((beacon(n, phase=n * 100, ears=lambda k, t: (G2,) if t > late else (G1, G2)) for n in range(11, 15)), [])
    rows += beacon(20, gws=(G1,), size=9)[-3:]                                          # G1 още праща по нещо
    by, _, _ = run(rows)
    assert by[f"gw:{G1}"]["verdict"] == "deaf" and by[f"gw:{G1}"]["beacons"] == 4 and f"gw:{G2}" not in by
    assert all(by[f"!{n:08x}"]["verdict"] == "steady" for n in range(11, 15))
    # същите възли млъкват за двата гейта → виновни са те, не гейтовете
    by, _, _ = run(sum((beacon(n, phase=n * 100, drop=lambda k, t: t > late) for n in range(11, 15)), []) + LIVE)
    assert not [k for k in by if k.startswith("gw:")] and by["!0000000b"]["verdict"] == "silent"


def test_stopped_gateway_does_not_make_its_nodes_silent():
    late = 3 * DAY - 5 * 3600
    by, _, _ = run(sum((beacon(n, phase=n * 100, gws=(G1,), drop=lambda k, t: t > late) for n in range(11, 15)), []) + LIVE)
    assert by[f"gw:{G1}"]["verdict"] == "off" and by["!0000000b"]["verdict"] == "steady"


def test_weak_hours():
    u = 6 * DAY
    by, _, _ = run(beacon(1, until=u, drop=lambda k, t: 10 <= t / 3600 % 24 < 14 and k % 4 != 0) + beacon(99, p=300.0, until=u, size=77), u)
    w = by["!00000001"]["weak"]
    assert by["!00000001"]["share"] > B.LOSES and by["!00000001"]["verdict"] == "loses"      # общо добре, но не и по обяд
    assert w["from"] in (9, 10, 11) and w["share"] < 0.45 and w["rest"] > 0.9
    assert run(beacon(1, until=u, drop=lambda k, t: k % 4 == 0), u)[0]["!00000001"]["weak"] is None


def test_changing_size_or_port_is_not_a_loss():
    """Телеметрията сменя размера си с байт, а типът ту се вижда, ту не: всички пакети са дошли."""
    half, alt, port = beacon(1), beacon(2, seed=2), beacon(3, seed=3)
    for i, r in enumerate(half): r["size"] = 40 + (i > len(half) / 2)
    for i, r in enumerate(alt): r["size"] = 40 + i % 2
    for i, r in enumerate(port): r["port"] = 67 if i % 2 else None
    by, _, _ = run(half + alt + port + LIVE)
    for n in (1, 2, 3):
        assert (by[f"!0000000{n}"]["verdict"], by[f"!0000000{n}"]["share"]) == ("steady", 1.0)


def test_when_meshgate_itself_was_deaf_nobody_is_blamed():
    late = 3 * DAY - 3.2 * 3600
    by, _, _ = run(sum((beacon(n, phase=n * 100, drop=lambda k, t: t > late or DAY < t < 1.3 * DAY) for n in range(1, 21)), []))
    assert {i["verdict"] for i in by.values()} == {"steady"} and by["!00000001"]["share"] == 1.0


def test_small_network_with_a_burst_still_sees_losses():
    burst = [{"mesh_from": 50, "packet_id": i, "ts": 3 * DAY - 500 + i, "port": 1, "size": 9, "gws": [G1]} for i in range(400)]
    by, _, _ = run(beacon(1, drop=lambda k, t: k % 3 == 2) + burst)
    assert by["!00000001"]["verdict"] == "loses"


def test_three_dead_nodes_do_not_make_the_gateway_deaf():
    late = 3 * DAY - 5.9 * 3600
    rows = sum((beacon(n, phase=n * 100, gws=(G1,), drop=lambda k, t: n < 14 and t > late) for n in range(11, 16)), [])
    by, _, _ = run(rows + LIVE)
    assert not [k for k in by if k.startswith("gw:")] and [by[f"!{n:08x}"]["verdict"] for n in (11, 12, 13, 14)] == ["silent"] * 3 + ["steady"]


def test_deaf_gateway_that_still_uploads_its_own_packets_is_not_off():
    late, u = 3 * DAY - 5 * 3600, 3 * DAY
    rows = sum((beacon(n, phase=n * 100, gws=(G1,), drop=lambda k, t: t > late) for n in range(11, 15)), []) + LIVE
    assert {i["subject"]: i for i in B.judge(rows, u, [(G1, u - 60)])[0]}[f"gw:{G1}"]["verdict"] == "deaf"


def test_single_gateway_install_deaf_gateway_is_seen():
    late, u = 3 * DAY - 5 * 3600, 3 * DAY
    rows = sum((beacon(n, phase=n * 100, gws=(G1,), drop=lambda k, t: t > late) for n in range(11, 17)), [])
    by = {i["subject"]: i for i in B.judge(rows, u, [(G1, t * 900.0) for t in range(1, int(u / 900))])[0]}
    assert by[f"gw:{G1}"]["verdict"] == "deaf"


def test_a_few_close_pairs_are_not_a_beacon():
    ts, t = [], 0.0
    for i in range(22):
        t += 300 if i in (5, 12) else 4 * 3600 + i * 1200
        ts.append(t)
    assert B.period(ts) is None


def test_lossy_beacon_is_not_silent_after_three_misses():
    rnd = random.Random(4)
    gone = {k for k in range(144) if rnd.random() < 0.5} | {141, 142, 143}
    by, _, _ = run(beacon(1, drop=lambda k, t: k in gone and k > 0) + LIVE)
    assert by["!00000001"]["verdict"] == "loses"


def chorus(rows, until=3 * DAY):
    return H.judge(B.series(rows), until)[0]


def test_choir_is_found_and_the_same_period_out_of_phase_is_not():
    # таймерите са в една фаза, както след общ рестарт
    base = beacon(1, phase=500)
    together = [{**r, "mesh_from": n, "packet_id": r["packet_id"] + n, "ts": r["ts"] + n} for n in range(1, 5) for r in base]
    alone = [{**r, "mesh_from": 9, "packet_id": 7_000_000 + i, "ts": r["ts"] + 700} for i, r in enumerate(base)]
    g = chorus(together + alone)
    assert len(g) == 1 and g[0]["size"] == 4 and [p["node"] for p in g[0]["plan"]] == [f"!{n:08x}" for n in range(1, 5)]
    assert g[0]["spread_s"] == 3.0 and [p["at_min"] for p in g[0]["plan"]] == [0.0, 7.5, 15.0, 22.5]


def test_no_choir_without_a_common_gateway():
    base = beacon(1, phase=500)
    rows = [{**r, "mesh_from": n, "packet_id": r["packet_id"] + n, "ts": r["ts"] + n, "gws": [f"!0000000{n}"]} for n in range(1, 5) for r in base]
    assert chorus(rows) == []


def test_independent_nodes_with_one_period_are_not_a_choir():
    """200 възела на 30 мин, всеки със своя случайна фаза, всички пред един гейт: групите от по 3 са случайност."""
    rnd = random.Random(8)
    ss = []
    for n in range(200):
        ph = rnd.uniform(0, 1800)
        ss.append({"node": n + 1, "period": 1800.0, "beats": [(ph + k * 1800.0, frozenset({G1})) for k in range(72)]})
    assert H.judge(ss, 72 * 1800.0)[0] == []
    # десет, тръгнали заедно, се виждат и сред тях
    ss += [{"node": 1000 + n, "period": 1800.0, "beats": [(900 + n * 0.3 + k * 1800.0, frozenset({G1})) for k in range(72)]} for n in range(10)]
    g = H.judge(ss, 72 * 1800.0)[0]
    assert len(g) == 1 and 10 <= g[0]["size"] <= 14


def test_chain_of_neighbours_is_not_a_group():
    def s(n, at, *gws):
        return {"node": n, "period": 1800.0, "beats": [(at + k * 1800.0, frozenset(gws)) for k in range(72)]}
    assert H.judge([s(1, 0, G1), s(2, 9, G1, G2), s(3, 18, G2)], 72 * 1800.0)[0] == []
