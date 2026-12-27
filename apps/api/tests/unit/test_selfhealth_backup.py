"""№2 здраве на Гейта + №3 бекъп: чисти функции (без БД)."""
import os
import pathlib
import time

from app import backup as bk, selfhealth as sh
from app.critical import detect_system

OK_M = {"ingest_lag_s": 5, "ingest_connected": True, "dropped_total": {"automation": 0, "ext": 0, "obs": 0},
        "dropped_new": {"automation": 0, "ext": 0, "obs": 0}, "disk": {"free_pct": 50},
        "db_bytes": 1, "partitions": 8, "backup": {"enabled": True, "age_s": 3600, "last_error": None}}


def by(checks):
    return {c["check"]: c for c in checks}


def test_all_ok():
    c = sh.evaluate(OK_M)
    assert sh.overall(c) == "ok" and detect_system(c) == []


def test_each_bad_check():
    m = {**OK_M, "ingest_lag_s": 1000, "dropped_new": {"automation": 0, "ext": 3, "obs": 0},
         "disk": {"free_pct": 3}, "backup": {"enabled": True, "age_s": 40 * 3600, "last_error": None}}
    c = by(sh.evaluate(m))
    assert c["ingest_lag"]["status"] == "crit" and c["queue_ext"]["status"] == "crit"
    assert c["queue_obs"]["status"] == "ok" and c["disk"]["status"] == "crit"
    assert c["backup"]["status"] == "warn"
    ev = {d.event_key: d for d in detect_system(sh.evaluate(m))}
    assert set(ev) == {"system:ingest_lag", "system:queue_ext", "system:disk", "system:backup"}
    assert ev["system:backup"].severity == "important" and ev["system:disk"].severity == "critical"
    assert ev["system:disk"].kind == "system"


def test_disconnected_ingest_and_no_backup_are_unknown_not_events():
    m = {**OK_M, "ingest_connected": False, "ingest_lag_s": 99999,
         "backup": {"enabled": False, "age_s": None, "last_error": None}}
    c = by(sh.evaluate(m))
    assert c["ingest_lag"]["status"] == "unknown" and c["backup"]["status"] == "unknown"
    assert detect_system(sh.evaluate(m)) == []


def test_failed_backup_is_critical():
    m = {**OK_M, "backup": {"enabled": True, "age_s": 10, "last_error": "pg_dump rc=1"}}
    assert by(sh.evaluate(m))["backup"]["status"] == "crit"


def test_backup_config_validation():
    assert bk.validate_config({"cron": "0 3 * * *", "keep": 5, "enabled": False}) is None
    assert bk.validate_config({"cron": "bad cron"}) is not None
    assert bk.validate_config({"keep": 0}) is not None
    assert bk.validate_config({"enabled": "yes"}) is not None
    assert bk.validate_config({"nope": 1}) is not None


def test_toc_table_count():
    toc = (";\n; Archive created\n"
           "200; 1259 16400 TABLE public users meshgate\n"
           "201; 1259 16410 TABLE public packets meshgate\n"
           "300; 0 16400 TABLE DATA public users meshgate\n"
           "301; 1259 16411 SEQUENCE public x meshgate\n")
    assert bk.count_toc_tables(toc) == 2


def test_rotation_keeps_newest_and_sidecars(tmp_path: pathlib.Path):
    for i in range(5):
        for ext in (".dump", ".json"):
            p = tmp_path / f"meshgate-auto-20260101-00000{i}{ext}"
            p.write_text("x")
            os.utime(p, (1000 + i, 1000 + i))
    removed = bk.rotate(tmp_path, 2)
    assert len(removed) == 3
    left = sorted(p.name for p in tmp_path.iterdir())
    assert left == ["meshgate-auto-20260101-000003.dump", "meshgate-auto-20260101-000003.json",
                    "meshgate-auto-20260101-000004.dump", "meshgate-auto-20260101-000004.json"]


def test_newest_age(tmp_path: pathlib.Path):
    assert bk.newest_backup_age_s(tmp_path) is None
    (tmp_path / "meshgate-x.dump").write_text("x")
    assert bk.newest_backup_age_s(tmp_path) < 5
