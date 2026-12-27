"""„Докато те нямаше“: периодът и прекъсванията."""
import datetime as dt

from app.digest import bridge_downs, window

U = dt.timezone.utc
NOW = dt.datetime(2026, 12, 26, 12, tzinfo=U)


def test_window_is_since_last_visit_but_at_most_a_week():
    assert window(None, NOW) == (NOW - dt.timedelta(hours=24), False)
    assert window(NOW - dt.timedelta(hours=40), NOW) == (NOW - dt.timedelta(hours=40), False)
    assert window(NOW - dt.timedelta(days=30), NOW) == (NOW - dt.timedelta(days=7), True)


def test_only_outages_after_the_last_visit_count():
    h = lambda x: NOW - dt.timedelta(hours=x)  # noqa: E731
    ev = {"a": [(h(60), "up -> down: x"), (h(47), "down -> up"), (h(5), "up -> down"), (h(4.95), "down -> up")],   # само часът след 48 ч; мигването не е новина
          "b": [(h(2), "up -> down: изключен")], "c": [(h(70), "up -> down"), (h(60), "down -> up")]}
    r = bridge_downs(ev, h(48), NOW)
    assert [(x["id"], x["seconds"], x["times"], x["down"]) for x in r] == [("b", 7200, 1, True), ("a", 3600, 1, False)]
