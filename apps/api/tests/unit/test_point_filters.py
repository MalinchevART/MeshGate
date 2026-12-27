"""Етап 2: филтър в точка и посока — превод към двигателя и отделният вход „навън към мост“."""
import pytest

from app.endpoints.filters import ViaAccount, NotYet, auto_name, is_point_out, supported, translate
from app.policy.engine import PolicyEngine, Rule, egress_allows
from app.policy.match import PolicyCtx, parse_match


def test_translate_supported():
    assert translate("gateway", "!A1B2C3D4", "in", {"channels": ["Sofia"]}, "deny") == \
        ("core", {"gateway_ids": ["!a1b2c3d4"], "channels": ["Sofia"]})
    assert translate("remote_bridge", "b1", "in", {}, "deny") == ("edge", {"bridge_ids": ["b1"]})
    assert translate("remote_bridge", "b1", "out", {"channels": ["Sofia"]}, "allow") == \
        ("egress", {"dst_zones": ["bridge:b1"], "channels": ["Sofia"]})


def test_translate_not_yet_and_errors():
    # етап 6: гейт навън = към ефира през гейта (проверява се в OutboundGateway)
    assert translate("gateway", "!A1B2C3D4", "out", {"channels": ["x"]}, "deny") == (
        "egress", {"dst_zones": ["air:!a1b2c3d4"], "channels": ["x"]})
    with pytest.raises(NotYet):
        translate("iot", "x", "in", {}, "deny")
    # етап 4: локален мост навътре → core по MQTT потребителя; навън → правата на акаунта
    assert translate("local_bridge", "nm-meshcontrol-a", "in", {"channels": ["Sofia"]}, "deny") == (
        "core", {"usernames": ["nm-meshcontrol-a"], "channels": ["Sofia"]})
    with pytest.raises(ViaAccount):
        translate("local_bridge", "nm-meshcontrol-a", "out", {"channels": ["x"]}, "deny")
    with pytest.raises(ValueError):
        translate("remote_bridge", "b1", "out", {}, "deny")                       # навън без канал
    with pytest.raises(ValueError):
        translate("remote_bridge", "b1", "out", {"channels": ["x"]}, "rate")      # rate навън
    with pytest.raises(ValueError):
        translate("remote_bridge", "b1", "out", {"channels": ["x"], "portnums": [1]}, "deny")
    with pytest.raises(ValueError):
        translate("gateway", "!a", "sideways", {}, "deny")


def test_supported_matrix():
    assert supported("gateway", "in")[0] and supported("remote_bridge", "out")[0]
    assert supported("gateway", "out")[0]           # етап 6
    assert supported("local_bridge", "in")[0]
    ok, st, why = supported("local_bridge", "out")
    assert not ok and st is None and "Акаунт" in why


def test_is_point_out():
    assert is_point_out("egress", ["bridge:b1"])
    assert not is_point_out("egress", ["bridge:*"])
    assert not is_point_out("egress", [])
    assert not is_point_out("core", ["bridge:b1"])


def _rule(rid, stage, action, match, mode="enforce"):
    return Rule(id=rid, name=rid, stage=stage, action=action, match=parse_match(match), mode=mode)


def test_point_out_rule_does_not_open_downlink():
    """Правило „пусни канал X към моста“ не бива да отваря изхода към ефира."""
    out_allow = _rule("o", "egress", "allow", {"dst_zones": ["bridge:b1"], "channels": ["Sofia"]})
    rules = [out_allow]
    downlink = [r for r in rules if not is_point_out(r.stage, r.match.dst_zones)]
    assert egress_allows(downlink, "msh/EU_868/2/e/Sofia/!a", "Sofia") is None


def test_point_out_rule_blocks_only_its_bridge():
    deny = _rule("d", "egress", "deny", {"dst_zones": ["bridge:b1"], "channels": ["Sofia"]})
    eng = PolicyEngine([deny])
    hit = eng.evaluate(PolicyCtx(bridge_id="b1", channel="Sofia", dst_zone="bridge:b1"), "egress", 1.0)
    assert hit.blocked
    assert not eng.evaluate(PolicyCtx(bridge_id="b2", channel="Sofia", dst_zone="bridge:b2"), "egress", 1.0).blocked
    assert not eng.evaluate(PolicyCtx(bridge_id="b1", channel="LongFast", dst_zone="bridge:b1"), "egress", 1.0).blocked


def test_auto_name():
    assert auto_name("in", "deny", "Турну GW", {"channels": ["Sofia"]}) == "Спри канал Sofia ↓ от Турну GW"
    assert auto_name("out", "allow", "Пловдив", {"channels": ["Bulgaria"]}) == "Пусни канал Bulgaria ↑ към Пловдив"
    assert auto_name("in", "deny", "X", {}) == "Спри целия трафик ↓ от X"
