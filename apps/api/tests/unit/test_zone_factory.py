"""Етап 3: фабрични филтри по ниво (зона) — шаблоните, „непознат канал“ и лимит на гейт."""
from app.endpoints.factory import ADMIN_PORTS, applies_to, desired_rules
from app.policy.engine import DENY, PASS, WOULD_DENY, PolicyEngine, Rule, validate_rule
from app.policy.match import PolicyCtx, parse_match


def _rules(ds):
    out = []
    for i, d in enumerate(ds):
        m, p = validate_rule(d["stage"], d["action"], d["mode"], d["params"], d["match"])
        out.append(Rule(id=d["factory_key"], name=d["name"], stage=d["stage"], action=d["action"], match=m,
                        mode=d["mode"], enabled=d["enabled"], priority=d["priority"], params=p, seq=i))
    return out


def test_inside_levels_have_no_rules_and_7_denies_all():
    assert desired_rules(1, ["!a"], ["b"], ["Sofia"], "dry_run", True) == []
    assert desired_rules(2, ["!a"], [], ["Sofia"], "dry_run", True) == []
    r7 = desired_rules(7, ["!A"], ["b"], [], "dry_run", True)
    assert {d["factory_key"] for d in r7} == {"L7:all:gw", "L7:all:br"}
    assert r7[0]["match"] == {"gateway_ids": ["!a"]}


def test_empty_level_has_no_rule():
    # празно gateway_ids би хванало ВСИЧКО — правило без членове не съществува
    assert desired_rules(4, [], [], ["Sofia"], "dry_run", True) == []
    assert [d["factory_key"] for d in desired_rules(4, ["!a"], [], ["Sofia"], "dry_run", True)] == \
        ["L4:admin:gw", "L4:unknown_ch:gw", "L4:rate:gw"]


def test_unknown_channel_rule_needs_known_list():
    keys = [d["tpl"] for d in desired_rules(4, ["!a"], [], [], "dry_run", True)]
    assert "unknown_ch" not in keys and "admin" in keys
    assert applies_to(4, "gateway", known=False) == ["admin", "rate"]
    assert applies_to(4, "local_bridge") == ["admin", "unknown_ch", "rate"]   # етап 4
    assert applies_to(4, "iot") == []


def test_dmz_watch_then_enforce():
    ds = desired_rules(4, ["!aa"], [], ["Sofia", "Bulgaria"], "dry_run", True)
    eng = PolicyEngine(_rules(ds))
    # непознат канал от гейт на ниво 4 → в наблюдение само се брои
    d = eng.evaluate(PolicyCtx(gateway_id="!aa", channel="Tutrakan", portnum=1, now=1000.0), "core")
    assert d.verdict == WOULD_DENY and not d.blocked
    # познат канал минава (лимитът го пуска)
    assert eng.evaluate(PolicyCtx(gateway_id="!aa", channel="Sofia", portnum=1, now=1000.0), "core").verdict == PASS
    # друг гейт (не е на нивото) — правилата не го засягат
    assert eng.evaluate(PolicyCtx(gateway_id="!bb", channel="Tutrakan", now=1000.0), "core").hits == []
    # админ пакет
    d = eng.evaluate(PolicyCtx(gateway_id="!aa", channel="Sofia", portnum=ADMIN_PORTS[0], now=1000.0), "core")
    assert d.verdict == WOULD_DENY
    eng2 = PolicyEngine(_rules(desired_rules(4, ["!aa"], [], ["Sofia"], "enforce", True)))
    d = eng2.evaluate(PolicyCtx(gateway_id="!aa", channel="Tutrakan", now=1000.0), "core")
    assert d.verdict == DENY and d.blocked


def test_rate_is_per_gateway():
    ds = [d for d in desired_rules(6, ["!a", "!b"], [], ["S"], "enforce", True) if d["tpl"] == "rate"]
    eng = PolicyEngine(_rules(ds))
    lim = ds[0]["params"]["per_min"]
    for i in range(lim):
        assert eng.evaluate(PolicyCtx(gateway_id="!a", channel="S", now=100.0, packet_id=i, from_node=1), "core").verdict == PASS
    assert eng.evaluate(PolicyCtx(gateway_id="!a", channel="S", now=100.0, packet_id=9999, from_node=1), "core").blocked
    # другият гейт има свой лимит — не е наказан заради първия
    assert eng.evaluate(PolicyCtx(gateway_id="!b", channel="S", now=100.0, packet_id=1, from_node=2), "core").verdict == PASS


def test_bridge_variant_is_edge():
    ds = desired_rules(6, [], ["br1"], ["S"], "dry_run", True)
    assert {d["stage"] for d in ds} == {"edge"} and ds[0]["match"]["bridge_ids"] == ["br1"]


def test_channels_not_match():
    m = parse_match({"channels_not": ["Sofia"]})
    assert m.matches(PolicyCtx(channel="Tutrakan"))
    assert not m.matches(PolicyCtx(channel="Sofia"))
    assert not m.matches(PolicyCtx(channel=None))      # пакет без канал не е „непознат канал“
    assert not m.is_empty()


def test_zone_advice():
    import datetime as dt
    from app.analytics.point_advice import build_zone_advice
    now = dt.datetime(2026, 11, 20, tzinfo=dt.timezone.utc)
    lv = [{"level": 4, "mode": "dry_run", "enabled": True, "rules": ["r"], "watch_since": now - dt.timedelta(hours=25),
           "would_deny": 37, "pass": 900},
          {"level": 6, "mode": "dry_run", "enabled": True, "rules": ["r"], "watch_since": now - dt.timedelta(hours=2),
           "would_deny": 5, "pass": 1},
          {"level": 5, "mode": "enforce", "enabled": True, "rules": ["r"], "watch_since": now - dt.timedelta(days=9),
           "would_deny": 0, "pass": 0}]
    a = build_zone_advice(lv, [{"channel": "Tutrakan", "packets": 90}], now)
    assert [x["key"] for x in a] == ["pt_level_ready|4", "pt_unknown_channels|*"]
    assert a[0]["evidence"]["numbers"]["would_stop"] == 37 and a[0]["action"]["type"] == "navigate"
    assert build_zone_advice([], [], now) == []
