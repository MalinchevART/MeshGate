"""Журнал на настройката: направеното се записва веднъж, върналото се — пак напомня, отложеното не."""
import asyncio
import json
from types import SimpleNamespace

from app.routes import setup


class Pool:
    def __init__(self):
        self.v = {}

    async def execute(self, _q, _k, v):
        self.v = json.loads(v)


def run(monkeypatch, pool, done):
    async def f(_r):
        return {k: k in done for k in setup.ORDER}

    async def g(_p, _k, _d):
        return pool.v
    monkeypatch.setattr(setup, "facts", f)
    monkeypatch.setattr(setup, "get_setting", g)
    req = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(pool=pool)))
    return asyncio.run(setup.journal(req, SimpleNamespace(username="admin")))


def test_done_once_and_back(monkeypatch):
    p = Pool()
    a = run(monkeypatch, p, {"password"})
    assert "password" not in a["left"] and len(a["left"]) == 6 and [x["what"] for x in a["log"]] == ["done"]
    assert len(run(monkeypatch, p, {"password"})["log"]) == 1
    b = run(monkeypatch, p, set())
    assert "password" in b["left"] and b["log"][0]["what"] == "undone"


def test_skipped_does_not_remind(monkeypatch):
    p = Pool()
    p.v = {"skip": {"notify": {"at": "x", "by": "a"}}}
    r = run(monkeypatch, p, set())
    assert "notify" not in r["left"]
    r = run(monkeypatch, p, {"notify"})
    assert next(s for s in r["steps"] if s["id"] == "notify")["skipped"] is None
