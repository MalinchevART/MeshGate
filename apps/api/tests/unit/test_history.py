"""№17: кофи и запълване на серии (без база)."""
import datetime as dt

from app import history as H

NOW = dt.datetime(2026, 11, 15, 13, 40, tzinfo=dt.timezone.utc)


def test_periods_and_buckets():
    assert H.parse_period("30d") == "30d" and H.parse_period("zzz") == "24h" and H.parse_period(None) == "24h"
    k, b = H.buckets("24h", NOW)
    assert k == "hour" and len(b) == 24 and b[-1] == dt.datetime(2026, 11, 15, 13, tzinfo=dt.timezone.utc)
    k, b = H.buckets("365d", NOW)
    assert k == "day" and len(b) == 365 and b[-1].date() == NOW.date() and (b[-1] - b[0]).days == 364


def test_fill_zero_and_match_by_key():
    k, b = H.buckets("30d", NOW)
    got = {b[-1].date().isoformat(): {"packets": 5, "ears": 7}}
    pts = H.fill(k, b, got, ("packets", "ears", "copies"))
    assert pts[-1]["packets"] == 5 and pts[-1]["copies"] == 0 and pts[0]["packets"] == 0 and len(pts) == 30


def test_node_num():
    assert H.node_num("!7E5B0001") == 0x7E5B0001 and H.node_num("x") is None


def test_down_seconds_counts_real_outages_only():
    """Прекъсването се разделя по дни; мигване под 10 минути на ден не е прекъсване; отвореното трае досега."""
    import datetime as dt
    from app.history import down_seconds
    u = dt.timezone.utc
    d = [dt.datetime(2026, 12, x, tzinfo=u) for x in (24, 25, 26)]
    now = dt.datetime(2026, 12, 26, 1, tzinfo=u)
    downs = [("BG", dt.datetime(2026, 12, 24, 23, 30, tzinfo=u), dt.datetime(2026, 12, 25, 0, 5, tzinfo=u)), ("X", dt.datetime(2026, 12, 26, 0, 30, tzinfo=u), None)]
    assert down_seconds(downs, "day", d, now) == [{"seconds": 1800, "bridges": ["BG"]}, None, {"seconds": 1800, "bridges": ["X"]}]
