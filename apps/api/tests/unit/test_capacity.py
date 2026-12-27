"""№30: „Запас“ и профил Raspberry Pi 5."""
from app import capacity
from app.config import HOST_PROFILES

GB = 1024 ** 3


def test_estimate_ok_and_bad():
    ok = capacity.estimate(100 * GB, 80 * GB, 2 * GB, 10, 30, 8 * GB, 4 * GB)
    assert ok["state"] == "ok" and ok["days_fit"] > 30 and ok["growth_per_day"] == int(2 * GB / 10)
    bad = capacity.estimate(100 * GB, 20 * GB, 20 * GB, 10, 90, 8 * GB, 4 * GB)
    assert bad["state"] == "bad" and bad["days_fit"] < 90 * 0.6


def test_estimate_unknown_without_db_and_ram_state():
    r = capacity.estimate(100 * GB, 50 * GB, 0, 0, 30, 4 * GB, 100 * 1024 ** 2)
    assert r["state"] == "unknown" and r["days_fit"] is None and r["ram"]["state"] == "bad"


def test_rpi5_profile_keys_are_valid_retention_keys():
    from app.routes.admin import RETENTION_KEYS
    assert set(HOST_PROFILES["rpi5"]["retention"]) <= set(RETENTION_KEYS)
    assert HOST_PROFILES["rpi5"]["retention"]["packets_days"] < 90
