"""Ф4: routing Conditions.mesh — рутиране по mesh атрибуция + downlink валидация."""

import pytest
from pydantic import ValidationError

from app.policy.downlink import egress_violation
from app.policy.engine import Rule
from app.policy.match import PolicyCtx, parse_match
from app.routing.engine import evaluate
from app.routing.model import RuleDefinition

A = "11111111-1111-1111-1111-111111111111"


def rdef(mesh=None, dest="mg/feed/A/LongFast", **kw):
    return RuleDefinition(**{
        "name": "feed-A", "enabled": True,
        "source": {"topic_filter": "msh/#"},
        "conditions": {"mesh": mesh or {}},
        "destinations": [{"type": "mqtt", "target": "local", "topic_template": dest}], **kw})


def attrib(**kw):
    base = dict(bridge_id=A, gateway_id="!aaaa0001", channel="LongFast", portnum=1,
                from_node=5, hops=1, size=30, source_kind="bridge")
    base.update(kw)
    return PolicyCtx(**base)


TOPIC = "msh/EU_868/2/json/LongFast/!aaaa0001"


def test_longfast_from_gateways_via_bridge_a_feeds_mg():
    d = rdef({"channels": ["LongFast"], "bridge_ids": [A], "gateway_ids": ["!aaaa0001"]})
    t = evaluate([d], TOPIC, b"{}", {}, f"bridge:{A}", None, attrib())[0]
    assert t.decision == "match_forward" and t.outputs[0].topic == "mg/feed/A/LongFast"
    # друг мост / друг канал / директен → не пасва
    for over in ({"bridge_id": "22222222-2222-2222-2222-222222222222"}, {"channel": "Short"},
                 {"bridge_id": None}):
        t = evaluate([d], TOPIC, b"{}", {}, "local", None, attrib(**over))[0]
        assert t.decision == "no_match", over


def test_mesh_condition_without_attribution_never_matches():
    d = rdef({"channels": ["LongFast"]})
    assert evaluate([d], TOPIC, b"{}", {}, "local", None, None)[0].decision == "no_match"


def test_empty_mesh_condition_is_neutral():
    assert evaluate([rdef()], TOPIC, b"{}", {}, "local", None, None)[0].decision == "match_forward"


def test_hops_and_portnum_and_from():
    d = rdef({"portnums": ["TEXT_MESSAGE_APP"], "max_hops": 1, "from_nodes": ["!00000005"]})
    assert evaluate([d], TOPIC, b"{}", {}, "local", None, attrib())[0].decision == "match_forward"
    assert evaluate([d], TOPIC, b"{}", {}, "local", None, attrib(hops=3))[0].decision == "no_match"


@pytest.mark.parametrize("bad", [{"source_kind": "x"}, {"portnums": ["NOPE"]},
                                 {"min_hops": 4, "max_hops": 1}, {"from_nodes": ["zz"]}])
def test_validation_errors_are_clear(bad):
    with pytest.raises(ValidationError) as e:
        rdef(bad)
    assert "mesh" in str(e.value)


def test_old_definitions_without_mesh_load():
    d = RuleDefinition(**{"name": "old", "destinations": [
        {"type": "mqtt", "target": "local", "topic_template": "x/{topic}"}]})
    assert d.conditions.mesh.is_empty()


def test_downlink_violation_and_egress_allow():
    assert egress_violation([], "msh/#")
    assert egress_violation([], "msh/EU_868/2/e/LongFast/!a")
    assert egress_violation([], "mg/feed/A/LongFast") is None
    assert egress_violation([], "msh/EU_868/2/stat/!a") is None
    allow = Rule(id="e", name="e", stage="egress", action="allow",
                 match=parse_match({"topics": ["msh/EU_868/2/e/Bot/+"]}))
    assert egress_violation([allow], "msh/EU_868/2/e/Bot/!a") is None
    assert egress_violation([allow], "msh/EU_868/2/e/Bot/{gw}") is None   # {gw} → +
    assert egress_violation([allow], "msh/EU_868/2/e/Other/!a")
