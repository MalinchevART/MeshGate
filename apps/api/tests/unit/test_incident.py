"""№34: режим „инцидент“ — замразяване на retention, прозорец, пакет."""
import datetime as dt

import pytest

from app import incident, main

NOW = dt.datetime(2026, 11, 10, 12, tzinfo=dt.timezone.utc)


class Pool:
    def __init__(self, frozen):
        self.frozen = frozen
        self.sql = []

    async def fetchval(self, sql, *a):
        if "FROM incidents" in sql:
            return self.frozen
        return None

    async def execute(self, sql, *a):
        self.sql.append(sql)
        return "DELETE 0"


async def test_retention_frozen_does_not_delete():
    p = Pool(True)
    out = await main.run_retention_once(p)
    assert out == {"frozen": "incident"} and not p.sql


async def test_is_frozen_fail_safe():
    class Bad:
        async def fetchval(self, *a):
            raise RuntimeError("db")
    assert await incident.is_frozen(Bad()) is True


def test_window_view_caps_hours():
    w = incident.window_view({"id": "x", "title": "T", "window_from": NOW - dt.timedelta(days=10), "ended_at": NOW})
    assert w["hours"] == 72 and w["open"] is False
    assert incident.window_view(None) is None


def test_pack_text_has_sections():
    p = {"incident": {"title": "T", "window_from": "a", "window_to": "b", "started_by": "u", "ended_at": None},
         "notes": [{"ts": "1", "author": "u", "text": "n"}], "anomalies": [{"first_ts": "1", "kind": "flood", "subject": "!aa",
         "subject_name": "!aa", "status": "open", "occurrences": 2, "explain": "x"}], "critical": [], "changes": [], "audit": [],
         "data_gaps": [], "bridge_decisions": []}
    t = incident.pack_text(p)
    assert "ИНЦИДЕНТ: T" in t and "flood" in t and "!aa" in t and "(няма)" in t


class FakePool:
    """fetch() записва кои таблици се четат — одитът не бива да се чете без право."""
    def __init__(self):
        self.tables = []

    async def fetch(self, sql, *a):
        self.tables.append(sql.split(" FROM ")[1].split()[0])
        return []


async def test_pack_hides_audit_without_admin_view():
    """QA 16.11: пакетът с доказателства даваше одита (кой какво е правил, IP) на viewer."""
    inc = {"id": "00000000-0000-0000-0000-000000000000", "title": "t", "started_at": NOW, "window_from": NOW, "ended_at": None}
    p1, p2 = FakePool(), FakePool()
    hidden = await incident.build_pack(p1, None, dict(inc), with_audit=False)
    shown = await incident.build_pack(p2, None, dict(inc), with_audit=True)
    assert "audit_log" not in p1.tables and "audit_log" in p2.tables
    assert hidden["audit_included"] is False and shown["audit_included"] is True
    assert "скрит" in incident.pack_text(hidden) and "скрит" not in incident.pack_text(shown)
