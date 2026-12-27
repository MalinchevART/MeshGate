"""Ф11/4: собствен cron парсер, TZ Europe/Sofia, „веднъж“ при чести tick-ове."""
import datetime as dt

import pytest

from app.automation.cron import CronError, due, minute_key, parse_cron, sofia_offset_fallback, to_local

U = dt.timezone.utc


def test_parse_forms():
    c = parse_cron("*/15 8-10 1,15 jan-mar mon-fri")
    assert c.minutes == frozenset({0, 15, 30, 45}) and c.hours == frozenset({8, 9, 10})
    assert c.months == frozenset({1, 2, 3}) and c.dows == frozenset({1, 2, 3, 4, 5})
    assert parse_cron("0 0 * * 7").dows == frozenset({0})
    assert parse_cron("5/20 * * * *").minutes == frozenset({5, 25, 45})


@pytest.mark.parametrize("bad", ["", "* * * *", "60 * * * *", "* 24 * * *", "* * 0 * *",
                                 "* * * 13 *", "a * * * *", "*/0 * * * *", "5-1 * * * *", "* * * * 8", "1,,2 * * * *"])
def test_parse_errors(bad):
    with pytest.raises(CronError):
        parse_cron(bad)


def test_dom_dow_or_semantics():
    c = parse_cron("0 0 13 * fri")           # 13-о ИЛИ петък
    assert c.matches(dt.datetime(2026, 11, 13, 0, 0))   # петък 13
    assert c.matches(dt.datetime(2026, 11, 20, 0, 0))   # петък
    assert c.matches(dt.datetime(2026, 12, 13, 0, 0))   # 13-о, неделя
    assert not c.matches(dt.datetime(2026, 11, 14, 0, 0))


def test_next_after():
    assert parse_cron("0 6 * * *").next_after(dt.datetime(2026, 11, 11, 6, 0)) == dt.datetime(2026, 11, 12, 6, 0)
    assert parse_cron("30 6 * * *").next_after(dt.datetime(2026, 11, 11, 6, 0)) == dt.datetime(2026, 11, 11, 6, 30)
    assert parse_cron("0 0 1 1 *").next_after(dt.datetime(2026, 11, 11)) == dt.datetime(2027, 1, 1)
    assert parse_cron("0 12 * * mon").next_after(dt.datetime(2026, 11, 11)) == dt.datetime(2026, 11, 16, 12, 0)


def test_sofia_tz_winter_summer_and_fallback():
    w = dt.datetime(2026, 11, 11, 4, 0, tzinfo=U)
    s = dt.datetime(2026, 7, 1, 3, 0, tzinfo=U)
    assert to_local(w).hour == 6 and to_local(s).hour == 6
    for t in (w, s, dt.datetime(2026, 3, 29, 0, 59, tzinfo=U), dt.datetime(2026, 3, 29, 1, 0, tzinfo=U),
              dt.datetime(2026, 10, 25, 0, 59, tzinfo=U), dt.datetime(2026, 10, 25, 1, 0, tzinfo=U)):
        assert (t + sofia_offset_fallback(t)).replace(tzinfo=None) == to_local(t)


def test_06_00_fires_exactly_once_per_day_with_frequent_ticks():
    """`0 6 * * *`: тик на всеки 10 s за цяло денонощие (Sofia) → точно 1 изпълнение."""
    start = dt.datetime(2026, 11, 10, 22, 0, tzinfo=U)   # = 00:00 Sofia на 11.11
    last, fires = None, []
    t = start
    while t < start + dt.timedelta(hours=24):
        ok, key = due("0 6 * * *", t, last)
        if ok:
            fires.append(to_local(t))
            last = key
        t += dt.timedelta(seconds=10)
    assert len(fires) == 1 and fires[0].hour == 6 and fires[0].minute == 0


def test_dst_day_still_once():
    start = dt.datetime(2026, 3, 28, 22, 0, tzinfo=U)    # 29.03 е смяната на часа
    last, n = None, 0
    t = start
    while t < start + dt.timedelta(hours=26):
        ok, key = due("30 3 * * *", t, last)   # 03:30 локално не съществува в EEST (03:00→04:00)
        if ok:
            n += 1
            last = key
        t += dt.timedelta(seconds=30)
    assert n <= 1
    assert minute_key(dt.datetime(2026, 11, 11, 4, 0, tzinfo=U)) == "2026-11-11T06:00"
