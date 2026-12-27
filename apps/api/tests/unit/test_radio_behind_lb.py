"""Е1: радиото зад собствения MeshControl — акаунтът на качващия се помни в ObsWriter."""
from app.endpoints import sync as ep_sync
from app.endpoints.sync import BEHIND_LB_SQL
from app.ingest.obs_writer import GW_OTHER_SQL, GW_SUITE_SQL, ObsWriter


def test_gateway_user_keeps_latest_and_ignores_empty():
    w = ObsWriter(None)
    w.gateway_user("!7e570021", "nm-meshcontrol-test", ts=10.0)
    w.gateway_user("!7e570021", "nm-meshcontrol-test", ts=5.0)
    w.gateway_user("!7e570021", None, ts=20.0)
    w.gateway_user(None, "x", ts=20.0)
    w.gateway_user("", "x", ts=20.0)
    assert w._gwu == {("!7e570021", "nm-meshcontrol-test"): 10.0}


def test_gateway_user_bounded():
    w = ObsWriter(None, max_keys=3)
    for i in range(10):
        w.gateway_user(f"!{i:08x}", "u")
    assert len(w._gwu) == 3 and w.counters["dropped_overflow"] == 7


def test_sql_shapes():
    # мостът се познава само по личен акаунт (kind = 'suite'); всеки друг акаунт е „друго качване“
    assert "c.kind = 'suite'" in GW_SUITE_SQL and "NOT EXISTS" in GW_OTHER_SQL
    # друго качване в последните 7 дни → пак отделна точка
    assert "via_suite IS NOT NULL" in BEHIND_LB_SQL and "7 days" in BEHIND_LB_SQL

    assert "via_suite_at > coalesce(g.other_user_at" in BEHIND_LB_SQL   # последното качване е през моста


def test_behind_only_with_identity(monkeypatch):
    monkeypatch.setattr(ep_sync, "identity_active", None)
    assert ep_sync.behind_sql() == "(false)"
    monkeypatch.setattr(ep_sync, "identity_active", lambda: False)
    assert ep_sync.behind_sql() == "(false)"
    monkeypatch.setattr(ep_sync, "identity_active", lambda: True)
    assert ep_sync.behind_sql() == BEHIND_LB_SQL
