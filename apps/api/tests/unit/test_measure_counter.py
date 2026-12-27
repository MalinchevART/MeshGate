"""Идея 1: скрит брояч — сметките са проверими на ръка."""
from app.measure import counter as C


def test_gaps_wrap_modulo_1024():
    assert C.gaps_of([1022, 1023, 0, 3]) == [1, 1, 3]
    assert C.gaps_of([5]) == []


def test_hand_example_delivery():
    # брояч 10,11,12,15,16 → разлики 1,1,3,1 → чути 4, нечути (3-1)=2 → 4/6
    s = C.summarize(C.gaps_of([10, 11, 12, 15, 16]), pkts=60)
    assert (s["pairs"], s["holes"], s["breaks"]) == (4, 2, 0)
    assert s["delivery"] == round(4 / 6, 4)
    assert s["share_counter"] == 1.0 and s["has_counter"]


def test_zero_gap_is_duplicate_and_ignored():
    s = C.summarize([1, 0, 1, 2], pkts=60)
    assert (s["pairs"], s["holes"]) == (3, 1)


def test_gap_over_64_is_break_not_loss():
    s = C.summarize([1, 1, 100, 2], pkts=60)
    assert (s["pairs"], s["holes"], s["breaks"]) == (3, 1, 1)


def test_perfect_delivery_is_one():
    s = C.summarize(C.gaps_of(list(range(100, 160))), pkts=60)
    assert s["delivery"] == 1.0 and s["holes"] == 0


def test_random_ids_have_no_counter_and_no_delivery():
    import random
    rnd = random.Random(7)
    ids = [rnd.randrange(1 << 32) & 1023 for _ in range(400)]
    s = C.summarize(C.gaps_of(ids), pkts=400)
    assert s["share_counter"] < 0.1 and not s["has_counter"] and s["delivery"] is None


def test_needs_at_least_50_packets():
    s = C.summarize(C.gaps_of(list(range(0, 49))), pkts=49)
    assert not s["has_counter"] and s["delivery"] is None
    assert C.summarize(C.gaps_of(list(range(0, 50))), pkts=50)["has_counter"]


def test_sql_row_matches_pure_function():
    gaps = C.gaps_of([10, 11, 12, 15, 16, 16, 90])
    nz = [g for g in gaps if g]
    row = {"pkts": 60, "normal": sum(1 for g in nz if g <= 8),
           "pairs": sum(1 for g in nz if g <= 64), "holes": sum(g - 1 for g in nz if g <= 64),
           "breaks": sum(1 for g in nz if g > 64), "nonzero": len(nz)}
    assert C.row_to_stats(row) == C.summarize(gaps, pkts=60)
