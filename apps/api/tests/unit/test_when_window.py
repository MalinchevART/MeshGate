"""№19: нощ само в избрани дни — „пт 22–06“ важи петък вечер и събота сутрин, не петък сутрин."""
import datetime as dt

import pytest

from app.automation.cron import CronError, parse_window
from app.policy.engine import Rule


def at(day, hour):
    return dt.datetime(2026, 12, day, hour, 30)       # 25.12.2026 е петък


def test_friday_night_runs_into_saturday():
    w = parse_window("* 22-23 * * 5; * 0-5 * * 6")
    assert [w.matches(at(d, h)) for d, h in ((25, 23), (26, 3), (25, 3), (26, 23), (25, 12))] == [True, True, False, False, False]
    assert parse_window(w.expr).expr == w.expr and parse_window("* 8-17 * * 1-5").expr == "* 8-17 * * 1-5"
    with pytest.raises(CronError):
        parse_window("* 22-23 * * 5; x")


def test_rule_uses_both_parts():
    from app.policy.match import MeshMatch
    r = Rule(id="1", name="n", stage="core", action="deny", match=MeshMatch(), window="* 22-23 * * 5; * 0-5 * * 6")
    ts = lambda d, h: dt.datetime(2026, 12, d, h - 2, 30, tzinfo=dt.timezone.utc).timestamp()   # noqa: E731  София = UTC+2
    assert r.active(ts(26, 3)) and not r.active(ts(25, 3))
