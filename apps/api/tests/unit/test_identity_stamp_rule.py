"""ФZ на EMQX 5.8.8: mg_user чрез вградено правило с препращане (mg/stamped/<тема>)."""
import json

import httpx
import pytest

from app.broker.adapter import EmqxAdapter
from app.ingest import service as ingest_mod
from app.ingest.service import IngestService


class _Z:
    def __init__(self, mode):
        self.stamp_mode = mode
        self.stamp_active = mode is not None
        self.counted = []

    def count(self, *a):
        self.counted.append(a)


def _svc(mode):
    s = IngestService.__new__(IngestService)
    s.zones = _Z(mode)
    return s


def test_rule_mode_uses_copy_and_skips_original():
    s = _svc("rule")
    assert s._stamp_gate("mg/stamped/msh/EU_868/2/e/LongFast/!abcd") == "msh/EU_868/2/e/LongFast/!abcd"
    assert s._stamp_gate("msh/EU_868/2/e/LongFast/!abcd") is None
    assert s._stamp_gate("homeassistant/x") == "homeassistant/x"
    assert s._stamp_gate("meshgate/gate/x/set") == "meshgate/gate/x/set"


def test_other_modes_ignore_copies():
    for mode in ("transform", None):
        s = _svc(mode)
        assert s._stamp_gate("msh/EU_868/2/e/LongFast/!abcd") == "msh/EU_868/2/e/LongFast/!abcd"
        assert s._stamp_gate("mg/stamped/msh/EU_868/2/e/LongFast/!abcd") is None


def test_rule_mode_falls_back_when_rule_dies(monkeypatch):
    t = [1000.0]
    monkeypatch.setattr(ingest_mod.time, "monotonic", lambda: t[0])
    s = _svc("rule")
    assert s._stamp_gate("mg/stamped/msh/A/!1") == "msh/A/!1"
    for _ in range(IngestService.STAMP_FALLBACK_ORIG - 1):
        assert s._stamp_gate("msh/A/!1") is None
    t[0] += IngestService.STAMP_FALLBACK_S + 1
    assert s._stamp_gate("msh/A/!1") == "msh/A/!1"      # 200-ият оригинал, 121 s без копие
    assert s.zones.stamp_mode is None and s.zones.stamp_active is False
    assert s._stamp_gate("msh/A/!2") == "msh/A/!2"
    # правилото тръгва пак → обратно към копията (и оригиналите пак се пропускат)
    assert s._stamp_gate("mg/stamped/msh/A/!3") == "msh/A/!3"
    assert s.zones.stamp_mode == "rule" and s.zones.stamp_active is True
    assert s._stamp_gate("msh/A/!4") is None


def test_rule_mode_no_fallback_while_copies_flow(monkeypatch):
    t = [1000.0]
    monkeypatch.setattr(ingest_mod.time, "monotonic", lambda: t[0])
    s = _svc("rule")
    for i in range(1000):
        t[0] += 1
        assert s._stamp_gate("msh/A/!1") is None
        assert s._stamp_gate("mg/stamped/msh/A/!1") == "msh/A/!1"
    assert s.zones.stamp_mode == "rule"


class _Fake58:
    """Пресъздава отговорите на EMQX 5.8.8 (проверени на истински 5.8.8)."""

    def __init__(self):
        self.rules = {}
        self.all_rules = [{"permission": "allow", "action": "subscribe", "topic": "public/#"}]
        self.calls = []
        # потребител отпреди обновяването: allow „#“, без забраната (и с qos-ограничение)
        self.users = [{"username": "old-ha", "rules": [
            {"permission": "allow", "action": "all", "topic": "#", "qos": [0], "retain": "all"}]}]

    def __call__(self, req: httpx.Request) -> httpx.Response:
        p = req.url.path.removeprefix("/api/v5")
        self.calls.append((req.method, p))
        body = json.loads(req.content) if req.content else None
        if p == "/login":
            return httpx.Response(200, json={"token": "t"})
        if p.startswith("/message_transformations"):
            return httpx.Response(404, json={"code": "NOT_FOUND"})
        if p == "/rules" and req.method == "POST":
            self.rules[body["id"]] = dict(body)
            return httpx.Response(201, json=body)
        if p.startswith("/rules/"):
            rid = p.split("/")[2]
            if req.method == "PUT":
                if rid not in self.rules:
                    return httpx.Response(404, json={"code": "NOT_FOUND"})
                self.rules[rid].update(body)
                return httpx.Response(200, json=self.rules[rid])
            if req.method == "GET":
                return httpx.Response(200, json=self.rules[rid]) if rid in self.rules else httpx.Response(404)
            if req.method == "DELETE":
                self.rules.pop(rid, None)
                return httpx.Response(204)
        if p == "/authorization/sources/built_in_database/rules/all":
            if req.method == "GET":
                return httpx.Response(200, json={"rules": self.all_rules})
            self.all_rules = body["rules"]
            return httpx.Response(204)
        if p == "/authorization/sources/built_in_database/rules/users":
            if req.method == "GET":
                pg = int(req.url.params.get("page", "1"))
                return httpx.Response(200, json={"data": self.users if pg == 1 else [], "meta": {}})
            self.last_users = body
            for b in body:
                if any(u["username"] == b["username"] for u in self.users):
                    return httpx.Response(409)
                self.users.append(b)
            return httpx.Response(204)
        if p.startswith("/authorization/sources/built_in_database/rules/users/") and req.method == "PUT":
            name = p.rsplit("/", 1)[1]
            self.users = [body if u["username"] == name else u for u in self.users]
            self.last_users = [body]
            return httpx.Response(204)
        return httpx.Response(500)


@pytest.fixture
def fake58():
    f = _Fake58()
    ad = EmqxAdapter()
    ad._client = httpx.AsyncClient(transport=httpx.MockTransport(f))
    return ad, f


async def test_emqx58_installs_rule_and_deny(fake58):
    ad, f = fake58
    assert await ad.ensure_identity_stamp() == "rule"
    r = f.rules[EmqxAdapter.IDENTITY_RULE]
    assert r["sql"] == EmqxAdapter.STAMP_RULE_SQL and r["enable"] is True
    a = r["actions"][0]
    assert a["function"] == "republish" and a["args"]["topic"] == "mg/stamped/${topic}"
    assert a["args"]["payload"] == "${payload}" and a["args"]["user_properties"] == "${mg_up}"
    assert "is_null(username)" in r["sql"]          # анонимен клиент не събаря абоната
    assert f.all_rules[0] == EmqxAdapter.STAMP_DENY
    assert {"permission": "allow", "action": "subscribe", "topic": "public/#"} in f.all_rules   # чуждите остават
    # второ стартиране: обновява, не дублира забраната
    assert await ad.ensure_identity_stamp() == "rule"
    assert sum(1 for x in f.all_rules if x == EmqxAdapter.STAMP_DENY) == 1


async def test_user_acl_always_denies_stamped(fake58):
    ad, f = fake58
    await ad.set_acl_rules("someone", ["#"], action="all")
    rules = f.last_users[0]["rules"]
    assert rules[0]["permission"] == "deny" and rules[0]["topic"] == "mg/stamped/#"
    assert rules[1]["topic"] == "#"


async def test_no_rule_when_stub_says_ok_without_echo():
    # stub (облачната проба): всичко 200 с празно тяло → нищо не е потвърдено
    ad = EmqxAdapter()
    ad._client = httpx.AsyncClient(transport=httpx.MockTransport(
        lambda req: httpx.Response(200, json={"token": "t"} if req.url.path.endswith("/login") else {})))
    assert await ad.ensure_identity_stamp() is None


async def test_existing_users_get_deny_in_front(fake58):
    ad, f = fake58
    assert await ad.ensure_identity_stamp() == "rule"
    old = next(u for u in f.users if u["username"] == "old-ha")
    assert old["rules"][0]["permission"] == "deny" and old["rules"][0]["topic"] == "mg/stamped/#"
    assert old["rules"][1]["topic"] == "#" and old["rules"][1]["qos"] == [0]     # чуждото ограничение остава
    n = len(f.calls)
    assert await ad.ensure_identity_stamp() == "rule"                            # второ стартиране не пипа
    assert not any(m == "PUT" and "rules/users/old-ha" in p for m, p in f.calls[n:])


def test_retained_copy_does_not_recover_or_feed_watchdog(monkeypatch):
    t = [1000.0]
    monkeypatch.setattr(ingest_mod.time, "monotonic", lambda: t[0])
    s = _svc("rule")
    s._stamp_gate("mg/stamped/msh/A/!0")
    t[0] += 10
    for _ in range(IngestService.STAMP_FALLBACK_ORIG):
        s._stamp_gate("msh/A/!1")
        s._stamp_gate("mg/stamped/msh/A/!r", retained=True)   # пазени копия не нулират пазача
    t[0] += IngestService.STAMP_FALLBACK_S
    assert s._stamp_gate("msh/A/!1") == "msh/A/!1" and s.zones.stamp_mode is None
    assert s._stamp_gate("mg/stamped/msh/A/!r", retained=True) is None   # и не връщат режима
    assert s.zones.stamp_mode is None


async def test_identity_retry_after_emqx_comes_up(monkeypatch):
    """Рестарт на Docker: api тръгва преди EMQX — идентичността се настройва, щом брокерът отговори."""
    import asyncio as _a

    from app import main as m
    from app.endpoints import sync as ep_sync

    class R:
        def __init__(self, c):
            self.status_code = c

    class Ad:
        def __init__(self):
            self.up = 0

        async def _req(self, method, path, **k):
            self.up += 1
            if self.up < 3:
                raise OSError("connection refused")
            return R(200)

        async def ensure_identity_stamp(self):
            return "rule" if self.up >= 3 else None

    class Zn:
        stamp_mode = None
        stamp_active = False
        pool = None

    async def nosleep(*_a, **_k):
        return None

    async def nosync(_p):
        return 0

    monkeypatch.setattr(m.asyncio, "sleep", nosleep)
    monkeypatch.setattr(ep_sync, "sync_endpoints", nosync)
    z = Zn()
    await _a.wait_for(m._identity_retry(Ad(), z), 5)
    assert z.stamp_mode == "rule" and z.stamp_active is True
