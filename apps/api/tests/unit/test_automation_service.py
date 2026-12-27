"""Ф11/3: AutomationService без БД — планировчик, шина→двигател, паритет-сянка, events_out, hook лимит."""
import datetime as dt
import json
import uuid

from app.automation.engine import CompiledRule
from app.automation.events import AutoEvent
from app.automation.model import Condition, Limits
from app.automation.service import AutomationService
from app.automation.engine import RuleSet
from app.routes.hooks import RATE_PER_MIN, rate_limited


class FakePool:
    async def fetchval(self, *a, **k): return 5
    async def fetch(self, *a, **k): return []
    async def fetchrow(self, *a, **k): return None
    async def execute(self, *a, **k): return "OK"
    async def executemany(self, *a, **k): return None


class FakeNotify:
    def __init__(self): self.channels = {"c1": {"id": "c1", "name": "tg", "kind": "webhook", "severity": "info",
                                                "min_interval_s": 0, "config": {}, "template": None}}
    legacy_enabled = True
    async def _log(self, *a, **k): pass


class FakeIngest:
    def __init__(self): self.pub = []
    async def publish_local(self, topic, payload, origin, qos=0, retain=False): self.pub.append((topic, json.loads(payload), origin))


def rid(x):
    return str(uuid.uuid5(uuid.NAMESPACE_DNS, x))


def rule(r_, kind, params, actions=None, origin="user", **lim):
    return CompiledRule(rid(r_), f"r-{r_}", True, origin, kind, params, [], actions or [{"type": "set_state", "params": {"key": "k", "value": "{name}"}}], Limits(**lim))


def svc(*rules):
    s = AutomationService(FakePool(), None, FakeNotify())
    s.rules = RuleSet(list(rules))
    s._recompute_interest()
    return s


def drain(s):
    out = []
    while (e := s.bus.get_nowait()) is not None:
        out.append(e)
    return out


def test_schedule_tick_once_per_minute_and_interval():
    s = svc(rule("a", "schedule", {"cron": "0 6 * * *"}), rule("b", "schedule", {"every_s": 120}))
    t = dt.datetime(2026, 11, 11, 4, 0, 0, tzinfo=dt.timezone.utc)     # 06:00 Europe/Sofia
    n = [s.schedule_tick(t + dt.timedelta(seconds=i * 5)) for i in range(30)]   # 2.5 минути на 5 s
    evs = drain(s)
    assert sum(1 for e in evs if e.target_rule == rid("a")) == 1
    assert sum(1 for e in evs if e.target_rule == rid("b")) == 2       # t=0 и t=120 s
    assert sum(n) == len(evs)


def test_on_ingest_filters_by_interest_and_topic_pattern():
    s = svc(rule("p", "mqtt.topic", {"topic_pattern": "alerts/#"}), rule("t", "mesh.telemetry", {"metric": "battery", "threshold": 1}))
    s.events_out = {"enabled": False, "kinds": []}
    s._recompute_interest()
    s.on_ingest("other/x", {"node": "!aa", "battery": 5}, "local", "meshtastic-telemetry")
    kinds = [e.kind for e in drain(s)]
    assert kinds == ["mesh.telemetry"]            # mqtt.topic не пасва на other/x
    s.on_ingest("alerts/x", {"text": "a"}, "local", "json")
    assert [e.kind for e in drain(s)] == ["mqtt.topic"]
    empty = svc()
    empty.events_out = {"enabled": False, "kinds": []}
    empty._recompute_interest()
    empty.on_ingest("a", {"node": "!aa"}, "local", "x")
    assert len(empty.bus) == 0 and not empty.has_work


def test_node_new_only_once_for_unknown():
    s = svc(rule("n", "node.new", {}))
    s.known_nodes.add("!known")
    s.on_ingest("msh/x", {"node": "!known"}, "local", "meshtastic-text")
    s.on_ingest("msh/x", {"node": "!NEW1"}, "local", "meshtastic-text")
    s.on_ingest("msh/x", {"node": "!new1"}, "local", "meshtastic-text")
    assert [e.kind for e in drain(s)] == ["node.new"]


def test_node_new_over_cap_is_silent_not_a_flood(monkeypatch):
    """QA 16.11: над тавана KNOWN_NODES_MAX възелът не се помни → всеки пакет от него излъчваше node.new."""
    from app.automation import service as S
    monkeypatch.setattr(S, "KNOWN_NODES_MAX", 2)
    s = svc(rule("n", "node.new", {}))
    s.known_nodes.update({"!a1", "!a2"})
    for _ in range(5):
        s.on_ingest("msh/x", {"node": "!f00d0001"}, "local", "meshtastic-text")
    assert [e.kind for e in drain(s)] == [] and s.cap_dropped == 5


async def test_process_fires_and_records_shadow_for_parity():
    live = rule("l", "mesh.text", {}, [{"type": "notify", "params": {"channel_id": "c1", "template": "{text}"}}])
    par = rule("p", "mqtt.topic", {"topic_pattern": "#"}, [{"type": "notify", "params": {"channel_id": "c1", "legacy": True, "gate": True}}], origin="parity")
    s = svc(live, par)
    s.mode = "legacy"
    ev1 = AutoEvent("mesh.text", 0, "!aa", {"text": "здр"}, "t", "local", {"text": "здр"})
    ev2 = AutoEvent("mqtt.topic", 0, None, {}, "t", "local", {"text": "здр", "severity": "info"})
    d1 = await s.process(ev1)
    d2 = await s.process(ev2)
    assert d1[0].status == "fired" and d2[0].status == "shadow"
    shadow_rows = [j for j in s._journal if j[3] == "shadow"]
    assert shadow_rows and json.loads(shadow_rows[0][6])["sends"][0]["would"] is True
    s.mode = "new"
    d3 = await s.process(AutoEvent("mqtt.topic", 0, None, {}, "t2", "local", {"text": "друго", "severity": "info"}))
    assert d3[0].status == "fired"
    await s.stop()


async def test_events_out_publishes_json_v1_and_respects_kinds():
    s = svc()
    s.ingest = FakeIngest()
    s.events_out = {"enabled": True, "kinds": ["node.*", "critical.*"]}
    await s.process(AutoEvent("node.renamed", 1.5, "!aa", {"old_name": "A", "name": "B"}, source="registry"))
    await s.process(AutoEvent("mesh.text", 1.5, "!aa", {"text": "x"}))       # не е в списъка
    assert len(s.ingest.pub) == 1
    topic, doc, origin = s.ingest.pub[0]
    assert topic == "mg/events/node.renamed" and origin == "automation:events"
    assert doc["v"] == 1 and doc["kind"] == "node.renamed" and doc["node"]["id"] == "!aa" and doc["data"]["old_name"] == "A"
    s.events_out["enabled"] = False
    await s.process(AutoEvent("node.renamed", 1.5, "!aa", {}))
    assert len(s.ingest.pub) == 1
    await s.stop()


def test_on_critical_and_name_change_events():
    s = svc(rule("c", "critical.opened", {}), rule("r", "node.renamed", {}), rule("i", "node.identity_changed", {}))
    s.on_critical([{"key": "battery:!aa", "kind": "battery", "severity": "critical", "payload": {"node": "!aa", "battery": 9}}],
                  [{"key": "silence:!bb", "kind": "silence", "severity": "important", "payload": {}}])
    evs = drain(s)
    assert [e.kind for e in evs] == ["critical.opened", "critical.resolved"]
    assert evs[0].node_id == "!aa" and evs[0].vars["value"] == 9 and evs[0].vars["critical_kind"] == "battery"
    s.on_name_change("!aa", {"renamed": True, "identity_changed": True, "old": ("Стар", "С"), "new": ("Нов", "Н")})
    k = [e.kind for e in drain(s)]
    assert k == ["node.renamed", "node.identity_changed"]
    s.on_name_change("!aa", {"renamed": False, "identity_changed": False})
    assert not drain(s)


def test_hook_event_params_flatten():
    s = svc()
    s.fire_hook("h-1", {"text": "т", "params": {"cmd": "go", "n": 3, "nested": {"x": 1}}, "node": "!aa"})
    e = drain(s)[0]
    assert e.kind == "hook" and e.vars["param.cmd"] == "go" and e.vars["param.n"] == 3 and "param.nested" not in e.vars and e.node_id == "!aa"


def test_hook_rate_limiter_10_per_minute():
    hits = [rate_limited("hk", now=100.0 + i) for i in range(12)]
    assert hits == [False] * RATE_PER_MIN + [True, True]
    assert rate_limited("hk", now=100.0 + 61) is False
