"""Идея 7: пределна полза от скок — сметките са проверими на ръка."""
from app.analytics.airtime import mesh_airtime_ms
from app.measure import hops as H


def row(pkts, maxh, size=20, channel="LongFast", **e):
    d = {"channel": channel, "size": size, "maxh": maxh, "pkts": pkts}
    d.update({f"e{i}": 0 for i in range(H.MAX_HOP + 1)})
    d.update({f"e{k[1:]}": v for k, v in e.items()})
    return d


ROWS = [row(900, 0, h0=900), row(90, 1, h0=90, h1=90), row(10, 2, h0=10, h1=0, h2=10)]


def test_tally_new_ears_and_reach():
    t = H.tally(ROWS)
    assert [x["new_ears"] for x in t] == [1000, 90, 10]
    assert [x["pkts_reaching"] for x in t] == [1000, 100, 10]


def test_airtime_is_packets_times_time_on_air():
    t = H.tally(ROWS)
    at = mesh_airtime_ms(20, "LongFast")
    assert abs(t[1]["airtime_ms"] - 100 * at) < 0.2 and abs(t[2]["airtime_ms"] - 10 * at) < 0.2


def test_recommend_threshold_and_beyond_share():
    t = H.tally(ROWS)
    r = H.recommend(t, threshold=0.99)           # ≤0: 90,9 %, ≤1: 99,09 % → hop_limit 1
    assert r["hop_limit"] == 1 and round(r["covered"], 4) == round(1090 / 1100, 4)
    assert round(r["airtime_beyond"], 4) == round(10 / 1110, 4)
    r2 = H.recommend(t)                           # 99,9 % → нужни са и трите нива
    assert r2["hop_limit"] == 2 and r2["airtime_beyond"] == 0.0


def test_hop_limit_is_at_least_one():
    r = H.recommend(H.tally([row(1000, 0, h0=1000)]))
    assert r["hop_limit"] == 1 and r["covered"] == 1.0


def test_too_little_data_gives_no_recommendation():
    assert H.recommend(H.tally([row(50, 0, h0=50)])) is None
    assert "Малко данни" in H.sentence(None)


def test_sentence_mentions_numbers_and_approximation():
    s = H.sentence(H.recommend(H.tally(ROWS), threshold=0.99))
    assert "hop_limit 1" in s and "99,1 %" in s and "Приблизително" in s


def test_live_shape_95_4_4_1_0_5():
    t = H.tally([row(1000, 0, h0=954), row(1, 1, h1=41), row(1, 2, h2=5)])
    # 954 / 41 / 5 нови уши (дял 95,4 / 4,1 / 0,5)
    assert [x["new_ears"] for x in t] == [954, 41, 5]
    assert H.recommend(t)["hop_limit"] == 2
