"""Идея 4: „гейт оглушал“ — медиани по двойки, отклонение спрямо нормата."""
import datetime as dt

from app.measure import photometry as P

D0 = dt.date(2026, 11, 1)


def day(i):
    return D0 + dt.timedelta(days=i)


def series(vals, n=10):
    return {day(i): (n, v) for i, v in enumerate(vals)}


REF = day(5)


def test_stable_network_has_no_deaf_gateway():
    s = {("A", "B"): series([0, .3, 0, -.3, 0, .2]), ("A", "C"): series([3, 3.2, 2.9, 3, 3.1, 3]),
         ("B", "C"): series([3, 3, 3, 3.3, 3, 2.8])}
    ev = P.evaluate(s, REF)
    assert not any(g["deaf"] for g in ev["gateways"].values())


def test_one_gateway_drops_against_two_partners():
    # A−B: 0 → −8, A−C: 3 → −5 (A отслабнал с 8 dB към двамата); B−C стабилно 3
    s = {("A", "B"): series([0, 0, 0, 0, 0, -8]), ("A", "C"): series([3, 3, 3, 3, 3, -5]),
         ("B", "C"): series([3, 3, 3, 3, 3, 3])}
    ev = P.evaluate(s, REF)["gateways"]
    assert ev["A"]["deaf"] and ev["A"]["deaf_db"] == 8.0 and ev["A"]["n_dev"] == 2
    assert not ev["B"]["deaf"] and not ev["C"]["deaf"]
    fs = P.findings_from(P.evaluate(s, REF))
    assert [f["gateway"] for f in fs] == ["A"] and fs[0]["db"] == 8.0 and fs[0]["partners"] == 2


def test_orientation_when_deaf_gateway_is_second_in_pair():
    # C оглушал: A−C расте с 3 на 11 (C по-слаб), B−C — от 3 на 10
    s = {("A", "B"): series([0] * 6), ("A", "C"): series([3, 3, 3, 3, 3, 11]), ("B", "C"): series([3, 3, 3, 3, 3, 10])}
    ev = P.evaluate(s, REF)["gateways"]
    assert ev["C"]["deaf"] and ev["C"]["deaf_db"] == 7.5      # медиана на 8 и 7
    assert not ev["A"]["deaf"] and not ev["B"]["deaf"]


def test_single_partner_is_not_enough_to_blame():
    # на живо: двойката се размества от +9,3 на −12,3 — но без трети гейт не се знае кой
    s = {("A", "B"): series([9.5, 9.3, 9.4, 9.3, 9.2, -12.3])}
    ev = P.evaluate(s, REF)
    assert not any(g["deaf"] for g in ev["gateways"].values())
    assert round(ev["pairs"][("A", "B")]["dev"], 1) == -21.6


def test_deviation_below_threshold_ignored():
    s = {("A", "B"): series([0, 0, 0, 0, 0, -4.9]), ("A", "C"): series([3, 3, 3, 3, 3, -1.9])}
    assert not P.evaluate(s, REF)["gateways"]["A"]["deaf"]


def test_needs_three_baseline_days_and_fresh_latest():
    assert P.pair_deviation(series([0, 0, -9]), day(2)) is None            # само 2 дни база
    assert P.pair_deviation(series([0, 0, 0, 0, -9]), day(7)) is None      # последният е остарял
    assert P.pair_deviation(series([0, 0, 0, 0, -9]), day(5))["dev"] == -9


def test_days_with_few_common_packets_are_ignored():
    s = {day(i): (10, 0.0) for i in range(5)}
    s[day(5)] = (3, -20.0)                                                  # n < MIN_N
    pd = P.pair_deviation(s, day(5))
    assert pd["latest_day"] == day(4) and pd["dev"] == 0.0


def test_baseline_is_median_so_one_outlier_day_does_not_move_it():
    pd = P.pair_deviation(series([0, 0, 40, 0, 0, -8]), day(5))
    assert pd["baseline"] == 0.0 and pd["dev"] == -8.0
