"""Ф11/3,10: чистото ядро — хистерезис, cooldown, условия, лимити, геозона, паритет-гейт."""
import pytest

from app.automation.bus import AutomationBus
from app.automation.engine import CompiledRule, Decision, RuleSet, RuleState, evaluate, in_window
from app.automation.events import AutoEvent, events_from_decoded
from app.automation.model import Condition, Limits

CH = {"c1": {"id": "c1", "name": "tg", "kind": "webhook", "severity": "info", "min_interval_s": 0, "config": {}, "template": None}}


def rule(kind="mesh.telemetry", params=None, conds=(), limits=None, actions=None, **kw):
    return CompiledRule(
        id="r1", name="правило", enabled=True, origin="user", kind=kind,
        params=params or {"metric": "battery", "op": "lt", "threshold": 20, "hysteresis": 0},
        conditions=[Condition(field=f, op=o, value=v) for f, o, v in conds],
        actions=actions or [{"type": "notify", "params": {"channel_id": "c1", "template": "{name} {value}%"}}],
        limits=Limits(**(limits or {})), **kw)


def ev(kind="mesh.telemetry", node="!aa", **vars_):
    return AutoEvent(kind, 0.0, node, {"name": "Хълм", **vars_}, topic="msh/x")


def run(r, events, st=None, t0=1000.0, dt_s=10.0, **kw):
    st = st or RuleState()
    out = []
    for i, e in enumerate(events):
        out.append(evaluate(r, e, dict(e.vars), st, t0 + i * dt_s, channels=CH, gate=None, **kw))
    return out, st


def statuses(ds):
    return [d.status for d in ds]


def test_hysteresis_19_21_19_gives_one_event():
    r = rule(params={"metric": "battery", "op": "lt", "threshold": 20, "hysteresis": 3})
    ds, _ = run(r, [ev(battery=b) for b in (19, 21, 19)])
    assert statuses(ds) == ["fired", "nomatch", "nomatch"]


def test_hysteresis_rearms_beyond_band():
    r = rule(params={"metric": "battery", "op": "lt", "threshold": 20, "hysteresis": 3})
    ds, _ = run(r, [ev(battery=b) for b in (19, 21, 23, 19, 18)])
    assert statuses(ds) == ["fired", "nomatch", "nomatch", "fired", "nomatch"]


def test_edge_default_fires_once_without_hysteresis():
    r = rule()
    ds, _ = run(r, [ev(battery=b) for b in (15, 15, 14, 25, 10)])
    assert statuses(ds) == ["fired", "nomatch", "nomatch", "nomatch", "fired"]


def test_level_mode_with_cooldown_exactly_one_in_hour():
    r = rule(params={"metric": "battery", "op": "lt", "threshold": 20, "mode": "level"}, limits={"cooldown_s": 3600})
    ds, _ = run(r, [ev(battery=15) for _ in range(30)], dt_s=60)         # 30 мин
    assert statuses(ds).count("fired") == 1 and statuses(ds).count("skipped") == 29
    assert "cooldown" in ds[1].reason
    ds2, _ = run(r, [ev(battery=15) for _ in range(3)], dt_s=2000)      # >1 ч между
    assert statuses(ds2) == ["fired", "skipped", "fired"]


def test_cooldown_is_per_node():
    r = rule(params={"metric": "battery", "op": "lt", "threshold": 20, "mode": "level"}, limits={"cooldown_s": 3600})
    ds, _ = run(r, [ev(node="!a", battery=5), ev(node="!b", battery=5), ev(node="!a", battery=5)])
    assert statuses(ds) == ["fired", "fired", "skipped"]


def test_gt_direction():
    r = rule(params={"metric": "temperature", "op": "gt", "threshold": 40, "hysteresis": 5})
    ds, _ = run(r, [ev(temperature=t) for t in (41, 38, 36, 35, 41)])
    assert statuses(ds) == ["fired", "nomatch", "nomatch", "nomatch", "fired"]


def test_missing_metric_no_match():
    ds, _ = run(rule(), [ev(voltage=3.3)])
    assert statuses(ds) == ["nomatch"]


def test_conditions_and_not_consuming_edge():
    r = rule(conds=[("hops", "lte", 2)])
    ds, _ = run(r, [ev(battery=10, hops=5), ev(battery=10, hops=1)])
    assert statuses(ds) == ["nomatch", "fired"]      # условието не изразходва прага


def test_condition_ops_reuse_routing_semantics():
    r = rule(kind="mesh.text", params={}, conds=[("text", "contains", "SOS"), ("via_mqtt", "eq", False),
                                                  ("role", "in", ["ROUTER", "CLIENT"]), ("snr", "gte", -5)])
    good = ev("mesh.text", text="SOS тук", via_mqtt=False, role="router", snr=2.0)
    assert evaluate(r, good, dict(good.vars), RuleState(), 0, channels=CH, gate=None).status == "fired"
    bad = ev("mesh.text", text="SOS тук", via_mqtt=True, role="router", snr=2.0)
    assert evaluate(r, bad, dict(bad.vars), RuleState(), 0, channels=CH, gate=None).status == "nomatch"
    miss = ev("mesh.text", text="SOS", via_mqtt=False, role="router")      # липсва snr
    assert evaluate(r, miss, dict(miss.vars), RuleState(), 0, channels=CH, gate=None).status == "nomatch"


def test_in_window_wraps_midnight():
    assert in_window("23:30", "22:00-06:00") and in_window("05:59", "22:00-06:00")
    assert not in_window("12:00", "22:00-06:00") and in_window("12:00", {"start": "08:00", "end": "18:00"})
    r = rule(kind="mesh.text", params={}, conds=[("time", "in_window", "22:00-06:00")])
    e = ev("mesh.text", time="12:00", text="x")
    assert evaluate(r, e, dict(e.vars), RuleState(), 0, channels=CH, gate=None).status == "nomatch"


def test_max_fires_per_min_and_depth():
    r = rule(params={"metric": "battery", "op": "lt", "threshold": 20, "mode": "level"}, limits={"max_fires_per_min": 3})
    ds, _ = run(r, [ev(node=f"!n{i}", battery=1) for i in range(5)], dt_s=1)
    assert statuses(ds) == ["fired"] * 3 + ["skipped"] * 2
    deep = ev(battery=1); deep.depth = 3
    d = evaluate(rule(), deep, dict(deep.vars), RuleState(), 0, channels=CH, gate=None)
    assert d.status == "skipped" and "дълбочина" in d.reason
    ok = ev(battery=1); ok.depth = 2
    assert evaluate(rule(), ok, dict(ok.vars), RuleState(), 0, channels=CH, gate=None).status == "fired"


def test_dry_run_and_shadow_statuses_and_planned_text():
    r = rule(limits={"dry_run": True})
    d = evaluate(r, ev(battery=5), {"name": "Хълм", "battery": 5}, RuleState(), 0, channels=CH, gate=None)
    assert d.status == "dry_run" and d.actions[0]["text"] == "Хълм 5%" and d.actions[0]["bytes"] == len("Хълм 5%".encode())
    d = evaluate(rule(), ev(battery=5), {"name": "X", "battery": 5}, RuleState(), 0, channels=CH, gate=None, shadow=True)
    assert d.status == "shadow"


def test_geofence_leave_enter():
    z = {"lat": 42.0, "lng": 23.0, "radius_m": 1000, "name": "двор"}
    r = rule("mesh.position", {"zone": z, "mode": "leave"})
    inside, outside = (42.0, 23.0), (42.1, 23.1)
    ds, _ = run(r, [ev("mesh.position", lat=p[0], lng=p[1]) for p in (outside, inside, outside, outside, inside)])
    assert statuses(ds) == ["nomatch", "nomatch", "fired", "nomatch", "nomatch"]
    r2 = rule("mesh.position", {"zone": z, "mode": "enter"})
    ds, _ = run(r2, [ev("mesh.position", lat=p[0], lng=p[1]) for p in (inside, outside, inside)])
    assert statuses(ds) == ["nomatch", "nomatch", "fired"]


def test_trigger_kind_and_target_rule():
    r = rule("schedule", {"every_s": 60})
    e = AutoEvent("schedule", 0, None, {}, target_rule="other")
    assert evaluate(r, e, {}, RuleState(), 0, channels=CH, gate=None).status == "nomatch"
    e.target_rule = "r1"
    assert evaluate(r, e, {}, RuleState(), 0, channels=CH, gate=None).status == "fired"
    assert evaluate(r, ev("mesh.text"), {}, RuleState(), 0, channels=CH, gate=None).status == "nomatch"


def test_mqtt_topic_parity_trigger_and_legacy_render():
    r = rule("mqtt.topic", {"topic_pattern": "alerts/#"},
             actions=[{"type": "notify", "params": {"channel_id": "c1", "legacy": True, "gate": True}}])
    e = AutoEvent("mqtt.topic", 0, "!aa", {}, topic="alerts/battery/!aa", origin="local",
                  decoded={"node": "!aa", "battery": 12, "severity": "info"}, names_info={"title": "Хълм"})
    gate: dict = {}
    d = evaluate(r, e, {}, RuleState(), 0, channels=CH, gate=gate, now_mono=100.0)
    assert d.status == "fired" and "възел Хълм (!aa)" in d.actions[0]["text"]
    d2 = evaluate(r, e, {}, RuleState(), 5, channels=CH, gate=gate, now_mono=105.0)         # дубликат <60 s
    assert d2.fired and not d2.actions and "дубликат" in d2.steps[-1]["detail"]
    other = AutoEvent("mqtt.topic", 0, None, {}, topic="msh/x")
    assert evaluate(r, other, {}, RuleState(), 0, channels=CH, gate={}).status == "nomatch"


def test_gate_min_interval_and_severity_and_quiet():
    ch = {**CH["c1"], "min_interval_s": 30, "severity": "important"}
    r = rule("mqtt.topic", {"topic_pattern": "#"},
             actions=[{"type": "notify", "params": {"channel_id": "c1", "legacy": True, "gate": True}}])
    chs = {"c1": ch}
    gate: dict = {}
    e1 = AutoEvent("mqtt.topic", 0, None, {}, topic="a", decoded={"severity": "info"})
    assert not evaluate(r, e1, {}, RuleState(), 0, channels=chs, gate=gate, now_mono=1).actions       # под нивото
    e2 = AutoEvent("mqtt.topic", 0, None, {}, topic="a", decoded={"severity": "critical", "text": "1"})
    e3 = AutoEvent("mqtt.topic", 0, None, {}, topic="b", decoded={"severity": "critical", "text": "2"})
    assert evaluate(r, e2, {}, RuleState(), 0, channels=chs, gate=gate, now_mono=1010).actions
    assert not evaluate(r, e3, {}, RuleState(), 0, channels=chs, gate=gate, now_mono=20).actions     # <30 s
    assert evaluate(r, e3, {}, RuleState(), 0, channels=chs, gate=gate, now_mono=1041).actions


def test_action_planning_mqtt_and_state():
    r = rule("mesh.text", {}, actions=[
        {"type": "mqtt.publish", "params": {"topic": "mg/auto/{rule_name}", "template": "{text}"}},
        {"type": "set_state", "params": {"key": "last", "value": "{name}"}},
        {"type": "tag_node", "params": {"tag": "sos"}}, {"type": "escalate", "params": {}}])
    e = ev("mesh.text", text="Здравей")
    d = evaluate(r, e, dict(e.vars), RuleState(), 0, channels=CH, gate=None)
    kinds = [a["type"] for a in d.actions]
    assert kinds == ["mqtt.publish", "set_state", "tag_node"]
    assert d.actions[0]["topic"] == "mg/auto/правило" and d.actions[1]["value"] == "Хълм"


def test_events_from_decoded():
    d = {"node": "!aa", "text": "здр", "battery": None, "snr": 3, "hop_start": 3, "hop_limit": 1, "channel": "LongFast",
         "gateway": "!gg", "via_mqtt": False}
    kinds = [e.kind for e in events_from_decoded("msh/x", d, "local", "meshtastic-text")]
    assert kinds == ["mqtt.topic", "mesh.text"]
    ev0 = events_from_decoded("msh/x", d, "bridge:abc", "meshtastic-text")[1]
    assert ev0.vars["hops"] == 2 and ev0.vars["bridge"] == "abc" and ev0.vars["via_mqtt"] is False
    t = events_from_decoded("msh/x", {"node": "!aa", "battery": 18}, "local", "meshtastic-telemetry", wanted={"mesh.telemetry"})
    assert [e.kind for e in t] == ["mesh.telemetry"]
    p = events_from_decoded("msh/x", {"node": "!aa", "lat": 1.0, "lng": 2.0}, "local", "meshtastic-position")
    assert "mesh.position" in [e.kind for e in p]
    assert events_from_decoded("msh/x", {"lat": 1.0, "lng": 2.0}, "local", "meshtastic-position")[-1].kind == "mqtt.topic"


async def test_bus_drops_oldest_with_counter_and_never_blocks():
    bus = AutomationBus(maxsize=3)
    for i in range(10):
        bus.publish(AutoEvent("x", float(i)))
    assert len(bus) == 3 and bus.dropped == 7 and bus.stats()["published"] == 10
    assert (await bus.get()).ts == 7.0


def test_ruleset_index():
    rs = RuleSet([rule(), rule("mesh.text", {})])
    assert len(rs.for_kind("mesh.telemetry")) == 1 and rs.kinds() == {"mesh.telemetry", "mesh.text"} and not rs.for_kind("nope")
