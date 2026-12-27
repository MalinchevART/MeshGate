"""№14: срок, лимит заявки/мин, разрешени IP, цели на write:outbound, нови обхвати."""
from datetime import datetime, timedelta, timezone

import pytest

from app.ext import limits as L
from app.ext.scopes import ALL_SCOPES, has_scope, normalize_scopes


def test_expiry():
    now = datetime(2026, 11, 15, tzinfo=timezone.utc)
    assert not L.is_expired(None, now)
    assert L.is_expired(now - timedelta(seconds=1), now)
    assert not L.is_expired(now + timedelta(days=1), now)


def test_ips():
    assert L.normalize_ips(["10.0.0.1", "192.168.1.0/24"]) == ["10.0.0.1/32", "192.168.1.0/24"]
    with pytest.raises(ValueError):
        L.normalize_ips(["не-ip"])
    a = L.normalize_ips(["10.0.0.0/8", "::1"])
    assert L.ip_allowed(a, "10.3.4.5") and L.ip_allowed(a, "::1")
    assert not L.ip_allowed(a, "11.0.0.1") and not L.ip_allowed(a, None) and not L.ip_allowed(a, "x")
    assert L.ip_allowed([], None)        # празен списък = без ограничение


def test_rate_window():
    t = [0.0]
    r = L.RateLimiter(lambda: t[0])
    assert all(r.check("a", 3)[0] for _ in range(3))
    ok, retry = r.check("a", 3)
    assert not ok and 1 <= retry <= 61 and r.rejected == 1
    assert r.check("b", 3)[0]               # друг токен — отделен брояч
    t[0] = 61.0
    assert r.check("a", 3)[0]               # прозорецът е изтекъл
    assert r.check("a", None) == (True, 0)  # без лимит


def test_rate_validation():
    assert L.normalize_rate(None) is None and L.normalize_rate(60) == 60
    for bad in (-1, 7000, "5", True):
        with pytest.raises(ValueError):
            L.normalize_rate(bad)


def test_outbound_targets():
    assert L.normalize_targets(["b", "a", "a"], ["write:outbound"]) == ["a", "b"]
    with pytest.raises(ValueError):
        L.normalize_targets(["a"], ["read:*"])
    assert L.target_allowed([], None) and L.target_allowed(["a"], "a")
    assert not L.target_allowed(["a"], "b") and not L.target_allowed(["a"], None)


def test_new_scopes_not_from_wildcard_write():
    assert {"read:critical", "read:names", "write:anomalies"} <= set(ALL_SCOPES)
    assert has_scope(["read:*"], "read:critical")
    assert not has_scope(["read:*"], "write:anomalies")
    assert normalize_scopes(["write:anomalies", "read:critical"]) == ["write:anomalies", "read:critical"]
