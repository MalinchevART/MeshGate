"""№16: нови WS канали (critical, gateway.state, filter.changed, outbound.result), одит-слушател, договор."""
import asyncio
from types import SimpleNamespace

from app import security
from app.ext import events as E
from app.ext.hub import CHANNELS, SCHEMAS, ExtClient, ExtHub
from app.ext.scopes import has_scope


def hub_with(*channels, scopes=("read:*",)):
    h = ExtHub()
    c = ExtClient(principal=SimpleNamespace(scopes=list(scopes)))
    c.subs = set(channels)
    h.add(c)
    return h, c


def test_channels_have_schema_and_scope():
    for ch in ("critical", "gateway.state", "filter.changed"):
        assert ch in CHANNELS and ch in SCHEMAS
    h, c = hub_with()
    assert h.can_subscribe(c, "critical") and h.can_subscribe(c, "gateway.state")
    assert has_scope(["read:critical"], CHANNELS["critical"])


def test_critical_emits_open_and_resolved():
    h, c = hub_with("critical")
    E.critical(h, [{"key": "k1", "kind": "disk", "severity": "critical", "payload": {"x": 1}}], [{"key": "k2", "kind": "db", "severity": "critical", "payload": {}}])
    msgs = c.drain()
    assert [m["data"]["state"] for m in msgs] == ["open", "resolved"]
    assert msgs[0]["schema"] == "mg.critical.v1" and msgs[0]["data"]["key"] == "k1"


def test_critical_no_subscriber_no_work():
    h = ExtHub()
    E.critical(h, [{"key": "k"}], [])
    assert h.counters["emitted"] == 0


def test_filter_changed_from_audit():
    h, c = hub_with("filter.changed")
    E.on_audit(h, None, "filter.activate", "filter_rule", "r1", {"name": "Спри дубли"}, "ivan")
    E.on_audit(h, None, "bridge.edit", "bridge", "b", {}, "ivan")      # не е филтър
    m = c.drain()
    assert len(m) == 1 and m[0]["data"] == {"change": "activate", "rule_id": "r1", "name": "Спри дубли", "by": "ivan"}


async def test_gateway_state_from_audit_with_name():
    h, c = hub_with("gateway.state")

    class Names:
        async def info(self, gid):
            return {"title": "Покрив"}
    E.on_audit(h, Names(), "gateway.quarantine.enter", "gateway", "!aabbccdd", {"reason": "new", "obj": {"a": 1}}, None)
    await asyncio.sleep(0.01)
    m = c.drain()
    assert len(m) == 1 and m[0]["data"]["name"] == "Покрив" and m[0]["data"]["change"] == "quarantine.enter"
    assert m[0]["data"]["details"] == {"reason": "new"}


async def test_audit_listener_called():
    got = []
    security.AUDIT_LISTENERS.append(lambda *a: got.append(a))

    class Conn:
        async def execute(self, *a): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): pass
    pool = SimpleNamespace(acquire=lambda: Conn())
    try:
        await security.audit(pool, None, "filter.edit", "filter_rule", "r", {"name": "n"})
    finally:
        security.AUDIT_LISTENERS.pop()
    assert got and got[0][0] == "filter.edit" and got[0][3] == {"name": "n"}


def test_new_rest_points_in_contract():
    from app.ext.openapi import ext_openapi
    from app.main import app
    paths = ext_openapi(app)["paths"]
    for path, m, scope in (("/v1/ext/critical", "get", "read:critical"), ("/v1/ext/timeline", "get", "read:analytics"),
                           ("/v1/ext/nodes/{node_id}/profile", "get", "read:nodes"),
                           ("/v1/ext/bridges/{bridge_id}/counters", "get", "read:bridges"),
                           ("/v1/ext/anomalies/{anomaly_id}/ack", "post", "write:anomalies")):
        assert paths[path][m]["x-required-scope"] == scope
