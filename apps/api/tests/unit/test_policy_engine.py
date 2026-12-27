"""Ф4: чист policy engine — match, ред, действия, dry_run, expires, rate, egress."""

import pytest

from app.policy.downlink import downlink_channel
from app.policy.engine import (
    DENY, PASS, WOULD_DENY, PolicyEngine, Rule, egress_allows, validate_rule,
)
from app.policy.match import PolicyCtx, hops_of, parse_match


def rule(id, action="deny", stage="edge", match=None, **kw):
    return Rule(id=id, name=id, stage=stage, action=action,
                match=parse_match(match or {}), **kw)


def ctx(**kw):
    base = dict(bridge_id="b1", gateway_id="!aaaa0001", channel="LongFast", portnum=1,
                from_node=0x11, to=0xFFFFFFFF, hops=1, size=40, source_kind="bridge", now=1000.0)
    base.update(kw)
    return PolicyCtx(**base)


MATCH_CASES = [
    ({"channels": ["LongFast"]}, {}, True),
    ({"channels": ["Other"]}, {}, False),
    ({"channels": ["LongFast"]}, {"channel": None}, False),
    ({"gateway_ids": ["!AAAA0001"]}, {}, True),           # без значение на регистъра
    ({"gateway_ids": ["!bbbb"]}, {}, False),
    ({"bridge_ids": ["b1"]}, {}, True),
    ({"bridge_ids": ["b2"]}, {}, False),
    ({"bridge_ids": ["direct"]}, {"bridge_id": None}, True),
    ({"bridge_ids": ["direct"]}, {}, False),
    ({"portnums": [1, 3]}, {}, True),
    ({"portnums": ["TEXT_MESSAGE_APP"]}, {}, True),
    ({"portnums": ["POSITION"]}, {}, False),
    ({"from_nodes": ["!00000011"]}, {}, True),
    ({"from_nodes": [0x12]}, {}, False),
    ({"to": "broadcast"}, {}, True),
    ({"to": "!00000005"}, {}, False),
    ({"min_hops": 2}, {}, False),
    ({"min_hops": 1, "max_hops": 1}, {}, True),
    ({"max_hops": 0}, {}, False),
    ({"max_hops": 3}, {"hops": None}, False),             # неизвестни хопове не пасват
    ({"size_gt": 40}, {}, False),
    ({"size_gt": 39}, {}, True),
    ({"source_kind": "bridge"}, {}, True),
    ({"source_kind": "direct"}, {}, False),
    ({"topics": ["msh/+/2/e/#"]}, {"topic": "msh/EU/2/e/LongFast/!a"}, True),
    ({"topics": ["msh/+/2/e/#"]}, {"topic": "mg/x"}, False),
    ({"channels": ["LongFast"], "portnums": [3]}, {}, False),  # AND
]


@pytest.mark.parametrize("m,over,expect", MATCH_CASES)
def test_match_table(m, over, expect):
    assert parse_match(m).matches(ctx(**over)) is expect


@pytest.mark.parametrize("bad", [
    {"source_kind": "x"}, {"portnums": ["NOPE"]}, {"from_nodes": ["zz"]},
    {"min_hops": 5, "max_hops": 2}, {"min_hops": -1}, {"gateway_ids": [""]},
])
def test_match_validation_errors(bad):
    with pytest.raises(ValueError):
        parse_match(bad)


def test_hops_of():
    assert hops_of(3, 1) == 2
    assert hops_of(0, 0) is None      # 0 = неизвестно
    assert hops_of(None, 2) is None
    assert hops_of(2, 3) is None


def test_no_match_allows():
    e = PolicyEngine([rule("r1", match={"channels": ["X"]})])
    d = e.evaluate(ctx(), "edge")
    assert not d.blocked and d.verdict == PASS and d.rule is None


def test_deny_enforce_and_stage_separation():
    e = PolicyEngine([rule("r1", match={"channels": ["LongFast"]})])
    d = e.evaluate(ctx(), "edge")
    assert d.blocked and d.verdict == DENY and d.rule.id == "r1"
    assert not e.evaluate(ctx(), "core").blocked     # правилото е на edge


def test_priority_then_first_match():
    deny = rule("deny", match={"channels": ["LongFast"]}, priority=50, seq=2)
    allow = rule("allow", "allow", match={"gateway_ids": ["!aaaa0001"]}, priority=10, seq=1)
    d = PolicyEngine([deny, allow]).evaluate(ctx(), "edge")
    assert not d.blocked and d.rule.id == "allow"
    # равен приоритет → по ред на създаване
    a = rule("a", match={"channels": ["LongFast"]}, priority=5, seq=1)
    b = rule("b", "allow", match={"channels": ["LongFast"]}, priority=5, seq=2)
    assert PolicyEngine([b, a]).evaluate(ctx(), "edge").rule.id == "a"


def test_dry_run_counts_would_deny_and_passes():
    e = PolicyEngine([rule("r", mode="dry_run", match={"channels": ["LongFast"]})])
    d = e.evaluate(ctx(), "edge")
    assert not d.blocked and d.verdict == WOULD_DENY and d.rule.id == "r"


def test_expiry_and_disabled():
    r = rule("r", match={"channels": ["LongFast"]}, expires_at=1500.0)
    e = PolicyEngine([r])
    assert e.evaluate(ctx(now=1499.0), "edge").blocked
    assert not e.evaluate(ctx(now=1500.0), "edge").blocked
    r2 = rule("r2", match={"channels": ["LongFast"]}, enabled=False)
    assert not PolicyEngine([r2]).evaluate(ctx(), "edge").blocked


def test_tag_is_non_terminal():
    t = rule("t", "tag", match={"channels": ["LongFast"]}, params={"label": "lf"}, priority=1)
    d = rule("d", match={"portnums": [1]}, priority=2)
    dec = PolicyEngine([t, d]).evaluate(ctx(), "edge")
    assert dec.blocked and dec.tags == ["lf"] and dec.rule.id == "d"
    assert [h.rule.id for h in dec.hits] == ["t", "d"]


def test_rate_limit_per_minute():
    r = rule("rt", "rate", match={"channels": ["LongFast"]}, params={"per_min": 3})
    e = PolicyEngine([r])
    res = [e.evaluate(ctx(now=1000.0 + i), "edge").blocked for i in range(5)]
    assert res == [False, False, False, True, True]
    assert not e.evaluate(ctx(now=1062.0), "edge").blocked   # прозорецът се изтърква
    # dry_run rate: никога не блокира, но брои would_deny
    r2 = rule("rt2", "rate", mode="dry_run", match={"channels": ["LongFast"]}, params={"per_min": 1})
    e2 = PolicyEngine([r2])
    e2.evaluate(ctx(), "edge")
    d = e2.evaluate(ctx(), "edge")
    assert not d.blocked and d.verdict == WOULD_DENY


def test_update_keeps_rate_state():
    r = rule("rt", "rate", match={"channels": ["LongFast"]}, params={"per_min": 1})
    e = PolicyEngine([r])
    e.evaluate(ctx(), "edge")
    e.update([r])
    assert e.evaluate(ctx(), "edge").blocked


@pytest.mark.parametrize("stage,action,params,match,ok", [
    ("edge", "deny", {}, {"channels": ["x"]}, True),
    ("edge", "deny", {}, {}, False),
    ("edge", "allow", {}, {}, False),
    ("edge", "rate", {}, {"channels": ["x"]}, False),
    ("edge", "rate", {"per_min": 5}, {"channels": ["x"]}, True),
    ("edge", "tag", {}, {"channels": ["x"]}, False),
    ("edge", "tag", {"label": "a"}, {"channels": ["x"]}, True),
    ("egress", "rate", {"per_min": 1}, {"topics": ["msh/#"]}, False),
    ("egress", "allow", {}, {"portnums": [1]}, False),
    ("egress", "allow", {}, {"topics": ["msh/EU/2/e/X/+"]}, True),
    ("nope", "deny", {}, {"channels": ["x"]}, False),
])
def test_validate_rule(stage, action, params, match, ok):
    if ok:
        validate_rule(stage, action, "enforce", params, match)
    else:
        with pytest.raises(ValueError):
            validate_rule(stage, action, "enforce", params, match)


def test_egress_allows():
    allow = rule("a", "allow", stage="egress", match={"topics": ["msh/EU_868/2/e/Bot/+"]})
    assert egress_allows([allow], "msh/EU_868/2/e/Bot/!gw", now=1.0)
    assert not egress_allows([allow], "msh/EU_868/2/e/Other/!gw", now=1.0)
    assert not egress_allows([allow], "msh/#", now=1.0)
    dry = rule("d", "allow", stage="egress", mode="dry_run", match={"topics": ["msh/#"]})
    assert not egress_allows([dry], "msh/EU_868/2/e/Bot/!gw", now=1.0)
    ch = rule("c", "allow", stage="egress", match={"channels": ["Bot"]})
    assert egress_allows([ch], "msh/EU_868/2/e/Bot/!gw", "Bot", now=1.0)
    assert not egress_allows([ch], "msh/EU_868/2/e/Bot/!gw", None, now=1.0)
    deny = rule("x", "deny", stage="egress", match={"topics": ["msh/#"]}, priority=1)
    assert not egress_allows([deny, allow], "msh/EU_868/2/e/Bot/!gw", now=1.0)
    exp = rule("e", "allow", stage="egress", match={"channels": ["Bot"]}, expires_at=5.0)
    assert not egress_allows([exp], "msh/EU_868/2/e/Bot/!g", "Bot", now=6.0)


@pytest.mark.parametrize("topic,expect", [
    ("msh/EU_868/2/e/LongFast/!abc", True), ("msh/EU_868/2/json/mqtt/!x", True),
    ("msh/#", True), ("msh/EU_868/2/stat/!x", False), ("mg/feed/A/LongFast", False),
    ("msh/EU_868/2/e/{channel}/{gw}", True), ("homeassistant/#", False),
    ("meshgate/!a/battery", False),
])
def test_downlink_detect(topic, expect):
    assert downlink_channel(topic)[0] is expect


def test_time_window_rule_applies_only_in_window():
    """№19: cron прозорец (Europe/Sofia). 2026-01-15 22:30 Sofia = 20:30 UTC (зима, UTC+2)."""
    import datetime as dt
    night = dt.datetime(2026, 1, 15, 20, 30, tzinfo=dt.timezone.utc).timestamp()   # 22:30 София
    day = dt.datetime(2026, 1, 15, 10, 30, tzinfo=dt.timezone.utc).timestamp()     # 12:30 София
    r = rule("r", match={"channels": ["LongFast"]}, window="* 22-23,0-5 * * *")
    e = PolicyEngine([r])
    assert e.evaluate(ctx(now=night), "edge").blocked
    assert not e.evaluate(ctx(now=day), "edge").blocked
    # лято: 22:30 София = 19:30 UTC (UTC+3)
    summer = dt.datetime(2026, 7, 15, 19, 30, tzinfo=dt.timezone.utc).timestamp()
    assert e.evaluate(ctx(now=summer), "edge").blocked
    # без прозорец — винаги; повреден израз не спира правилото
    assert PolicyEngine([rule("a", match={"channels": ["LongFast"]})]).evaluate(ctx(now=day), "edge").blocked
    assert PolicyEngine([rule("b", match={"channels": ["LongFast"]}, window="bad")]).evaluate(ctx(now=day), "edge").blocked


def test_zone_cell_window_goes_to_rules():
    from app.zones.matrix import build_rules
    rules = build_rules([{"src_zone": "external", "dst_zone": "own", "action": "deny", "params": {}, "active": "* 0-5 * * *"},
                         {"src_zone": "own", "dst_zone": "air", "action": "allow", "params": {}}])
    assert all(r.window == "* 0-5 * * *" for r in rules if r.id.startswith("zone:external>own"))
    assert all(r.window is None for r in rules if r.id.startswith("zone:own>air"))
