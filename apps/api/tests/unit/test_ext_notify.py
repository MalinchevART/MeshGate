"""POST /v1/ext/notify: без обхват → 403, с обхват → доставя през правилния канал и записва в журнала,
над лимита → 429, лош вход → 422, неуспех → 502 с причина. Подменени: БД (pool), токен, HTTP клиент."""
import json
import uuid
from contextlib import asynccontextmanager

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.ext import auth as ext_auth
from app.ext import limits
from app.ext.auth import ExtPrincipal
from app.notify.engine import NotificationEngine
from app.routes import ext as ext_routes

CID = str(uuid.uuid4())


class FakePool:
    def __init__(self, channels):
        self.channels, self.executed = channels, []

    async def fetch(self, sql, *a):
        if "lower(name)" in sql:
            return [c for c in self.channels if c["name"].lower() == a[0].lower()]
        if "WHERE id" in sql:
            return [c for c in self.channels if str(c["id"]) == a[0]]
        return [c for c in self.channels if c["kind"] == a[0] and c["enabled"]]

    async def execute(self, sql, *a):
        self.executed.append((sql, a))

    @asynccontextmanager
    async def acquire(self):
        yield self


def chan(name, kind, config, enabled=True, cid=None):
    return {"id": cid or str(uuid.uuid4()), "name": name, "kind": kind, "config": config, "secret_enc": None,
            "enabled": enabled, "severity": "info"}


def make(channels, scopes=("write:notify",), rate=None, reply=None):
    seen = []

    def h(req: httpx.Request):
        seen.append(req)
        return reply(req) if reply else httpx.Response(200, json={"ok": True})

    pool = FakePool(channels)
    notify = NotificationEngine(pool)
    notify._client = httpx.AsyncClient(transport=httpx.MockTransport(h))
    app = FastAPI()
    app.include_router(ext_routes.router)
    app.state.pool, app.state.notify = pool, notify
    principal = ExtPrincipal("tok-" + uuid.uuid4().hex, "oko", list(scopes), rate_limit_per_min=rate)

    async def fake_auth(pool_, token, ip=None):
        return principal if token == "mg_ok" else None

    return TestClient(app), pool, seen, fake_auth


@pytest.fixture
def patch_auth(monkeypatch):
    def apply(fake):
        monkeypatch.setattr(ext_auth, "authenticate", fake)
    return apply


H = {"Authorization": "Bearer mg_ok"}
HOOK = "https://hooks.slack.com/services/T0/B0/XXXXXXXX"


def log_inserts(pool):
    return [a for sql, a in pool.executed if "INSERT INTO notification_log" in sql]


def test_without_scope_is_403(patch_auth):
    cli, pool, seen, fa = make([chan("s", "slack", {"webhook_url": HOOK})], scopes=("read:*",))
    patch_auth(fa)
    r = cli.post("/v1/ext/notify", json={"channel": "s", "text": "x"}, headers=H)
    assert r.status_code == 403 and "write:notify" in r.text
    assert not seen and not log_inserts(pool)
    assert cli.post("/v1/ext/notify", json={"channel": "s", "text": "x"}).status_code == 401


def test_delivers_and_writes_journal(patch_auth):
    cli, pool, seen, fa = make([chan("alarm-slack", "slack", {"webhook_url": HOOK})])
    patch_auth(fa)
    r = cli.post("/v1/ext/notify", headers=H, json={
        "channel": "ALARM-slack", "title": "Окото", "text": "Няма сигнал", "severity": "critical",
        "link": "https://oko.example/c/3"})
    assert r.status_code == 200, r.text
    d = r.json()["data"]
    assert d["ok"] and d["delivered"] == 1 and d["failed"] == 0
    assert d["results"][0]["channel"] == "alarm-slack" and d["results"][0]["ok"] and isinstance(d["results"][0]["ms"], int)
    assert len(seen) == 1 and str(seen[0].url) == HOOK
    sent = json.loads(seen[0].content)
    assert "Няма сигнал" in json.dumps(sent, ensure_ascii=False) and "https://oko.example/c/3" in json.dumps(sent)
    rows = log_inserts(pool)                     # журналът: същата таблица като „Проба“
    assert len(rows) == 1
    ch_id, topic, message, status, error, source = rows[0][:6]
    assert (topic, status, error, source) == ("ext/oko", "sent", None, "ext")
    assert message.startswith("Окото\n")
    assert any("UPDATE notification_channels SET last_ok_at" in s for s, _ in pool.executed)


def test_by_kind_only_enabled_and_by_id(patch_auth):
    a, b = chan("a", "slack", {"webhook_url": HOOK}), chan("b", "slack", {"webhook_url": HOOK + "2"}, enabled=False)
    cli, pool, seen, fa = make([a, b])
    patch_auth(fa)
    r = cli.post("/v1/ext/notify", json={"kind": "slack", "text": "x"}, headers=H)
    assert r.status_code == 200 and [x["channel"] for x in r.json()["data"]["results"]] == ["a"]
    r = cli.post("/v1/ext/notify", json={"channel": b["id"], "text": "x"}, headers=H)     # изрично изключен → пропуснат, не се праща
    assert r.status_code == 502 and r.json()["data"]["results"][0]["skipped"] is True
    assert len(seen) == 1


def test_failure_is_502_with_readable_reason(patch_auth):
    cli, pool, seen, fa = make([chan("s", "slack", {"webhook_url": HOOK})],
                               reply=lambda req: httpx.Response(404, text="channel_not_found"))
    patch_auth(fa)
    r = cli.post("/v1/ext/notify", json={"channel": "s", "text": "x"}, headers=H)
    assert r.status_code == 502
    j = r.json()
    assert j["error"]["code"] == "delivery_failed" and "channel_not_found" in j["error"]["message"]
    assert "XXXXXXXX" not in r.text                                   # адресът с тайната не изтича
    assert j["data"]["results"][0]["ok"] is False and j["data"]["failed"] == 1
    assert log_inserts(pool)[0][3] == "failed"


def test_bad_input_and_unknown_channel(patch_auth):
    cli, pool, seen, fa = make([chan("s", "slack", {"webhook_url": HOOK})])
    patch_auth(fa)
    assert cli.post("/v1/ext/notify", json={"text": "x"}, headers=H).status_code == 422                       # нито channel, нито kind
    assert cli.post("/v1/ext/notify", json={"channel": "s", "text": ""}, headers=H).status_code == 422
    assert cli.post("/v1/ext/notify", json={"channel": "s", "text": "x", "severity": "meh"}, headers=H).status_code == 422
    assert cli.post("/v1/ext/notify", json={"channel": "s", "text": "x", "link": "javascript:alert(1)"}, headers=H).status_code == 422
    assert cli.post("/v1/ext/notify", json={"kind": "nope", "text": "x"}, headers=H).status_code == 422
    assert cli.post("/v1/ext/notify", json={"channel": "няма", "text": "x"}, headers=H).status_code == 404
    assert not seen


def test_rate_limit_429(patch_auth):
    cli, pool, seen, fa = make([chan("s", "slack", {"webhook_url": HOOK})], rate=2)
    patch_auth(fa)
    body = {"channel": "s", "text": "x"}
    assert cli.post("/v1/ext/notify", json=body, headers=H).status_code == 200
    assert cli.post("/v1/ext/notify", json=body, headers=H).status_code == 200
    r = cli.post("/v1/ext/notify", json=body, headers=H)
    assert r.status_code == 429 and int(r.headers["Retry-After"]) >= 1
    assert len(seen) == 2


def test_scope_and_capabilities():
    from app.ext import capabilities as caps
    from app.ext.scopes import ALL_SCOPES, has_scope
    assert "write:notify" in ALL_SCOPES and not has_scope(["read:*"], "write:notify")
    class S:                      # state без notify → модулът е изключен, без грешка
        pass
    assert caps.modules(S())["notify"] is False
    s = S(); s.notify = object()
    assert caps.modules(s)["notify"] is True
    b = caps.build(s, "inst", "1")
    assert b["notify"]["path"] == "/v1/ext/notify" and "viber" in b["notify"]["kinds"] and "write:notify" in b["scopes"]
