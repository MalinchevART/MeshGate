"""Етап 4: локален суб-мост — личен акаунт, права (ACL), филтри и фабрични правила по акаунт."""
import datetime as dt

import pytest

from app.analytics.point_advice import build_lb_advice
from app.endpoints import local_bridge as lb
from app.endpoints.factory import desired_rules
from app.policy.engine import PolicyEngine, Rule
from app.policy.match import MeshMatch, PolicyCtx, parse_match


def test_validation():
    assert lb.clean_product("MeshControl") == "meshcontrol"
    with pytest.raises(ValueError):
        lb.clean_product("meshgate")
    assert lb.clean_instance(" Shkaf-1 ") == "shkaf-1"
    for bad in ("", "-x", "a b", "x" * 25, "шкаф"):
        with pytest.raises(ValueError):
            lb.clean_instance(bad)
    assert lb.clean_channels(["Sofia", "Sofia", "LongFast"], 12, "w") == ["Sofia", "LongFast"]
    for bad in (["a/b"], ["#"], ["a+b"], ["a b"], [""], [5]):
        with pytest.raises(ValueError):
            lb.clean_channels(bad, 12, "w")
    with pytest.raises(ValueError):
        lb.clean_channels([f"c{i}" for i in range(13)], 12, "w")
    assert lb.username_for("meshcontrol", "shkaf") == "nm-meshcontrol-shkaf"


def test_acl_write_only_approved_read_all_by_default():
    rules = lb.acl_rules("meshcontrol", "shkaf", ["Sofia"], None)
    pub = [r["topic"] for r in rules if r["action"] == "publish" and r["permission"] == "allow"]
    sub = [r["topic"] for r in rules if r["action"] == "subscribe"]
    assert "nm/meshcontrol/shkaf/#" in pub
    assert "msh/+/2/e/Sofia/+" in pub and "msh/+/+/2/json/Sofia/+" in pub
    assert not any("LongFast" in t for t in pub)
    assert "msh/+/2/e/+/#" in sub and "nm/#" in sub
    assert rules[-1] == {"permission": "deny", "action": "all", "topic": "#"}   # последното: забрани всичко


def test_acl_read_list_and_budget():
    rules = lb.acl_rules("vigito", "a", [], ["Sofia", "Bulgaria"])
    sub = [r["topic"] for r in rules if r["action"] == "subscribe"]
    assert "msh/+/2/e/Sofia/#" in sub and "msh/+/2/e/+/#" not in sub
    assert not [r for r in rules if r["action"] == "publish" and r["topic"].startswith("msh/")]   # само чете
    full = lb.acl_rules("meshcontrol", "a", [f"w{i}" for i in range(lb.MAX_WRITE)],
                        [f"r{i}" for i in range(lb.MAX_READ)])
    assert len(full) < 100            # таванът на EMQX за правила на потребител


def test_change_preview():
    pv = lb.change_preview(["Sofia"], ["Sofia", "Bulgaria"], None, ["Sofia"])
    assert pv["write_open"] == ["Bulgaria"] and pv["write_close"] == [] and pv["read"] == "all→list"
    pv = lb.change_preview(["Sofia"], [], None, None)
    assert "no_write" in pv["warnings"] and "write_closed" in pv["warnings"]


def test_match_by_username_and_engine():
    m = parse_match({"usernames": ["nm-meshcontrol-a"], "channels": ["Sofia"]})
    assert not m.is_empty()
    assert m.matches(PolicyCtx(username="nm-meshcontrol-a", channel="Sofia"))
    assert not m.matches(PolicyCtx(username="nm-meshcontrol-b", channel="Sofia"))
    assert not m.matches(PolicyCtx(username=None, channel="Sofia"))       # без идентичност не пасва
    eng = PolicyEngine([Rule(id="r1", name="x", stage="core", action="deny", match=m)])
    assert eng.evaluate(PolicyCtx(username="nm-meshcontrol-a", channel="Sofia"), "core").blocked
    assert not eng.evaluate(PolicyCtx(username="nm-meshcontrol-a", channel="LongFast"), "core").blocked


def test_factory_rules_cover_local_bridges():
    want = desired_rules(4, [], [], ["Sofia"], "dry_run", True, ["nm-meshcontrol-a"])
    keys = {w["factory_key"] for w in want}
    assert keys == {"L4:admin:lb", "L4:unknown_ch:lb", "L4:rate:lb"}
    for w in want:
        assert w["stage"] == "core" and w["match"]["usernames"] == ["nm-meshcontrol-a"]
    assert desired_rules(4, [], [], ["Sofia"], "dry_run", True, []) == []      # празно → няма правило
    assert desired_rules(2, ["!a"], [], [], "dry_run", True, ["u"]) == []      # ниво 2 — без фабрични
    assert MeshMatch(**want[0]["match"]).matches(PolicyCtx(username="nm-meshcontrol-a", portnum=6))


def test_lb_advice():
    now = dt.datetime(2026, 11, 20, 12, tzinfo=dt.timezone.utc)
    old = now - dt.timedelta(hours=30)
    rows = [
        {"eid": "e1", "label": "meshcontrol · a", "write": ["Sofia"], "acl_error": "set acl -> 500", "created_at": old, "connected": True},
        {"eid": "e2", "label": "meshcontrol · b", "write": [], "acl_error": None, "created_at": old, "connected": True},
        {"eid": "e3", "label": "vigito · c", "write": [], "acl_error": None, "created_at": now, "connected": True},
        {"eid": "e4", "label": "vigito · d", "write": [], "acl_error": None, "created_at": old, "connected": False},
    ]
    kinds = {(a["kind"], a["key"].split("|")[1]) for a in build_lb_advice(rows, now)}
    assert kinds == {("pt_lb_acl", "e1"), ("pt_lb_no_write", "e2")}
    for a in build_lb_advice(rows, now):
        assert a["why"]["bg"] and a["action"]["type"] == "navigate"
