"""№12: чиста математика на сравнението преди/след (без база)."""
import datetime as dt

from app import changes as C

T = dt.datetime(2026, 11, 15, 12, 0, tzinfo=dt.timezone.utc)


def test_pct_change_per_minute_rate():
    assert C.pct_change(100, 66, 60, 60) == -34.0
    assert C.pct_change(0, 5, 60, 60) is None                 # преди няма данни
    assert C.pct_change(60, 15, 60, 15) == 0.0                # непълен „след“: скорост/мин. сравнена, не бройка
    assert C.pct_change(60, 30, 60, 0) is None


def test_windows_partial_after():
    b, a, bm, am = C.windows(T, T + dt.timedelta(minutes=20))
    assert b == (T - C.HOUR, T) and a == (T, T + dt.timedelta(minutes=20)) and (bm, am) == (60.0, 20.0)
    _, a2, _, am2 = C.windows(T, T + dt.timedelta(hours=5))
    assert a2 == (T, T + C.HOUR) and am2 == 60.0
