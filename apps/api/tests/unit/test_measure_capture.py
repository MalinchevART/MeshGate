"""Идея 2: улов и повторен улов — Чао (долна граница) и Chapman, проверими на ръка."""
import pytest

from app.measure import capture as C


def test_hand_example():
    e = C.estimate(30, 10, 20)
    assert e["seen"] == 60
    # Чао: 60 + 0.5·40·39 / (2·21) = 60 + 18.5714
    assert e["chao"] == pytest.approx(60 + 780 / 42)
    assert e["unseen"] == pytest.approx(780 / 42)
    # Chapman: (51·31)/21 − 1
    assert e["chapman"] == pytest.approx(1581 / 21 - 1)
    # трети гейт: p = 80/(2·N_chap); печалба = p·(N_chap − seen)/seen
    n = 1581 / 21 - 1
    assert e["third_gain"] == pytest.approx((80 / (2 * n)) * (n - 60) / 60)


def test_everything_heard_by_both_means_nothing_missing():
    e = C.estimate(0, 0, 50)
    assert e["unseen"] == 0 and e["chapman"] == pytest.approx(50) and e["third_gain"] == pytest.approx(0)


def test_no_common_packets_gives_no_estimate():
    assert C.estimate(10, 10, 0) is None
    assert C.estimate(0, 0, 0) is None


def test_chao_is_not_below_seen_and_grows_with_singletons():
    a = C.estimate(5, 5, 40)
    b = C.estimate(25, 25, 40)
    assert a["chao"] >= a["seen"] and b["unseen"] > a["unseen"]


def test_live_pair_shape_is_flagged_by_big_gap_between_estimates():
    # на живо: А чул 1459, Б — 73, общи 20 → Chapman ≈ 5 000, Чао много по-голям; показват се и двете
    e = C.estimate(1459 - 20, 73 - 20, 20)
    assert e["chapman"] == pytest.approx(1460 * 74 / 21 - 1)
    assert e["chao"] > e["chapman"] > e["seen"]


def test_minimum_common_thresholds():
    assert C.MIN_BOTH == {"packets": 20, "nodes": 10}
    assert "HAVING count(*) >= 20" in C.sql("packets")
    assert "mesh_from, packet_id" in C.sql("packets") and "packet_id" not in C.sql("nodes")
