"""Ф11/1: модел и семантична валидация на правилата."""
import pytest
from pydantic import ValidationError

from app.automation.model import RuleDefinition, check_topic, validate_rule


def mk(trigger, actions=None, conditions=None, **kw):
    return RuleDefinition.model_validate({
        "name": "тест", "trigger": trigger,
        "actions": actions or [{"type": "notify", "params": {"channel_id": "x"}}],
        "conditions": conditions or [], **kw})


def test_valid_battery_rule():
    r = mk({"kind": "mesh.telemetry", "params": {"metric": "battery", "op": "lt", "threshold": 20, "hysteresis": 3}},
           conditions=[{"field": "hops", "op": "lte", "value": 2}, {"field": "time", "op": "in_window", "value": "22:00-06:00"}],
           limits={"cooldown_s": 3600})
    v = validate_rule(r)
    assert v["valid"], v
    assert r.limits.max_chain_depth == 2 and r.limits.max_fires_per_min == 30


@pytest.mark.parametrize("trig,frag", [
    ({"kind": "mesh.telemetry", "params": {"metric": "bogus", "threshold": 1}}, "metric"),
    ({"kind": "mesh.telemetry", "params": {"metric": "battery"}}, "threshold"),
    ({"kind": "mesh.position", "params": {"zone": {"lat": 1}}}, "zone"),
    ({"kind": "schedule", "params": {"cron": "61 * * * *"}}, "cron"),
    ({"kind": "schedule", "params": {}}, "cron"),
    ({"kind": "schedule", "params": {"every_s": 5}}, "every_s"),
    ({"kind": "schedule", "params": {"cron": "* * * * *", "every_s": 120}}, "cron"),
    ({"kind": "hook", "params": {"hook_id": "A"}}, "hook_id"),
    ({"kind": "bridge.guard", "params": {"guard": "echo"}}, "gt"),
])
def test_trigger_errors(trig, frag):
    v = validate_rule(mk(trig))
    assert not v["valid"] and any(frag in e for e in v["errors"]), v


def test_unknown_kind_and_op_are_422_shape_errors():
    with pytest.raises(ValidationError):
        mk({"kind": "nope"})
    with pytest.raises(ValidationError):
        mk({"kind": "mesh.text"}, conditions=[{"field": "snr", "op": "~", "value": 1}])
    with pytest.raises(ValidationError):
        mk({"kind": "mesh.text"}, actions=[{"type": "rm -rf"}])
    with pytest.raises(ValidationError):
        mk({"kind": "mesh.text"}, limits={"max_chain_depth": 3})


def test_mqtt_publish_never_msh():
    for t in ("msh/EU_868/2/e/LongFast/!aabbccdd", "msh/#", "$SYS/x", "mg/+/x", "msh"):
        assert check_topic(t), t
    for t in ("mg/auto/{rule_name}", "alerts/battery/{node_id}", "home/x"):
        assert check_topic(t) is None, t
    v = validate_rule(mk({"kind": "mesh.text"}, actions=[{"type": "mqtt.publish", "params": {"topic": "msh/x/2/e/c/g"}}]))
    assert not v["valid"] and "firewall" in v["errors"][0]


def test_placeholders_warn():
    # Ф7: anomaly.* вече са истински тригери; остава само escalate като placeholder
    v = validate_rule(mk({"kind": "anomaly.spike"}, actions=[{"type": "escalate", "params": {}}]))
    assert v["valid"] and len(v["warnings"]) == 1


def test_anomaly_triggers_validate():
    for k in ("anomaly.flood", "anomaly.misconfig_gw", "anomaly.spoof", "anomaly.gateway_silent",
              "anomaly.bridge_degraded", "anomaly.drop"):
        v = validate_rule(mk({"kind": k}))
        assert v["valid"] and not v["warnings"], k
    assert not validate_rule(mk({"kind": "anomaly.flood", "params": {"min_score": -1}}))["valid"]
    assert validate_rule(mk({"kind": "anomaly.resolved", "params": {"anomaly_kind": "flood"}}))["valid"]
    assert not validate_rule(mk({"kind": "anomaly.resolved", "params": {"anomaly_kind": "x"}}))["valid"]


def test_condition_checks():
    v = validate_rule(mk({"kind": "mesh.text"}, conditions=[
        {"field": "snr", "op": "gt", "value": "x"}, {"field": "time", "op": "in_window", "value": "25:00-06:00"},
        {"field": "role", "op": "in", "value": []}]))
    assert len(v["errors"]) == 3
