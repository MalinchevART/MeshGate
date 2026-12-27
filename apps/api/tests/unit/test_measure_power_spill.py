"""Идеи 10 и 8: спрян ток по общ рестарт; изливане от интернет в ефира."""
import random

from app.measure import power as P
from app.measure import spill as S

G1, G2 = "!00000001", "!00000002"


def tele(node, boots, gws=(G1,), step=1800, end=86400, phase=0):
    """boots: моментите на включване; между тях телеметрия на всеки step секунди."""
    out = []
    for b, nxt in zip(boots, [*boots[1:], end]):
        t = b + 60 + phase
        while t < nxt:
            out.append({"node": node, "ts": float(t), "uptime": float(t - b), "gws": list(gws)})
            t += step
    return out


def test_common_restart_is_an_outage_and_battery_nodes_mark_the_edge():
    rows = sum((tele(f"!a{i}", [-90000, 40000 + i * 10], phase=i * 60) for i in range(5)), [])
    rows += tele("!b1", [-90000]) + tele("!b2", [-80000, 20000]) + tele("!c1", [-90000], gws=(G2,))
    out, meta = P.outages(rows)
    assert len(out) == 1 and (out[0]["gateways"], out[0]["nodes"], out[0]["kept"], out[0]["level"]) == ([G1], 5, 2, "likely")
    assert meta["restarts"] == 6
    f = P.finish(out[0], {})
    assert 0 < f["max_min"] <= 31 and "hit" not in f and "!a" not in str(f)          # кой възел е бил — не се пази


def test_unrelated_restarts_and_late_packets_are_not_an_outage():
    rows = sum((tele(f"!a{i}", [-90000, 20000 + i * 3000]) for i in range(5)), [])
    assert P.outages(rows)[0] == []
    # закъснял пакет: същият възел, дошъл 1 ч по-късно — включването изглежда по-скорошно, но не е рестарт
    late = sum(([{"node": f"!a{i}", "ts": 1000.0, "uptime": 90000.0, "gws": [G1]},
                 {"node": f"!a{i}", "ts": 6400.0, "uptime": 91800.0, "gws": [G1]}] for i in range(5)), [])
    assert P.outages(late)[0] == [] and P.outages(late)[1]["restarts"] == 0


def test_restarts_heard_by_different_gateways_are_not_one_area():
    rows = sum((tele(f"!a{i}", [-90000, 40000], gws=(f"!0000000{i}",)) for i in range(1, 6)), [])
    assert P.outages(rows)[0] == []


def test_background_restarts_and_unstable_nodes_are_not_outages():
    rnd, week = random.Random(3), 7 * 86400
    loop = sum((tele(f"!a{i}", [k * 1800 + rnd.uniform(0, 900) for k in range(336)], step=600, end=week) for i in range(5)), [])
    assert P.outages(loop)[0] == []                                                  # рестартират се сами на половин час
    bg = sum((tele(f"!b{i}", [-9000, *sorted(rnd.uniform(0, week) for _ in range(2))], end=week, phase=rnd.uniform(0, 900)) for i in range(250)), [])
    assert P.outages(bg)[0] == []                                                    # по един независим рестарт на 3 дни
    assert len(P.outages(bg + sum((tele(f"!c{i}", [-9000, 300_000 + i], end=week) for i in range(12)), []))[0]) == 1


def test_gateway_that_lost_power_itself_is_not_named():
    rows = sum((tele(f"!a{i}", [-90000, 40000 + i]) for i in range(4)), []) + tele(G1, [-90000, 40002], gws=(G2,))
    out, _ = P.outages(rows)
    assert len(out) == 1 and out[0]["gateways"] == [] and G1 not in str(P.finish(out[0], {}))


def test_repeated_outages_all_stay_and_two_areas_at_once_have_own_keys():
    cuts = [-90000, *range(50_000, 550_000, 100_000)]
    assert len(P.outages(sum((tele(f"!a{i}", [c + i for c in cuts], end=604_800) for i in range(5)), []))[0]) == 5
    rows = []
    for g in (G1, G2):                                       # два района, и двата гейта също са спирали
        rows += sum((tele(f"!{g[-1]}{i}", [-90000, 40000 + i], gws=(g,)) for i in range(4)), []) + tele(g, [-90000, 40000], gws=())
    keys = [P.finish(o, {}, n)["subject"] for n, o in enumerate(P.outages(rows)[0])]
    assert len(keys) == 2 and len(set(keys)) == 2


X, Y = 0xA0000058, 0xA0000064


def ear(pid, relay, hops, gw=G1, src=7):
    return {"mesh_from": src, "packet_id": pid, "gateway_id": gw, "relay_node": relay, "channel": "LongFast", "size": 40, "hops": hops, "ts": pid * 60.0}


def test_injector_is_blamed_not_the_relay_after_it():
    ears = [ear(i, 0x58, 1) for i in range(40)] + [ear(i, 0x64, 2, G2) for i in range(40)]
    out = S.judge(ears, [(G1, X), (G2, Y)], {X, Y}, {}, {G1: 100_000.0, G2: 1000.0})
    assert [i["subject"] for i in out] == ["!a0000058"]
    assert (out[0]["verdict"], out[0]["packets"], out[0]["sources"], out[0]["gateways"]) == ("spills", 40, 1, [G1, G2])
    assert 0 < out[0]["share"] <= 1


def test_few_and_unknown_relay():
    out = S.judge([ear(i, None, 1) for i in range(5)], [], set(), {}, {})
    assert (out[0]["subject"], out[0]["verdict"], out[0]["share"]) == ("unknown", "few", None)


def test_relay_far_from_the_injector_is_not_blamed():
    out = S.judge([ear(i, 0x64, 3) for i in range(40)], [(G1, Y)], {Y}, {Y: 2}, {})
    assert [(i["subject"], i["packets"]) for i in out] == [("unknown", 40)]
