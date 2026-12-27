"""Ф16a: статус на n8n и ACL шаблон (без БД, без брокер)."""
import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace

from app.bridge.rules import mqtt_match
from app.config import settings
from app.routes import n8n


class _Pool:
    def __init__(self, rows=None, broken=False):
        self.rows, self.broken = rows or {}, broken

    async def fetchval(self, q, key):
        if self.broken:
            raise RuntimeError("db down")
        return self.rows.get(key)


def _req(pool):
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(pool=pool)))


def _status(monkeypatch, url, pool):
    monkeypatch.setenv("N8N_INTERNAL_URL", url)
    settings.cache_clear()
    try:
        return asyncio.run(n8n.n8n_status(_req(pool), user=None))["data"]
    finally:
        settings.cache_clear()


def test_unreachable_is_disabled_not_500(monkeypatch):
    d = _status(monkeypatch, "http://127.0.0.1:1", _Pool())
    assert d["enabled"] is False and d["reachable"] is False
    assert d["state"] == "disabled" and d["version"] is None
    assert d["url"] == "/n8n/"


def test_enabled_but_down_and_broken_db(monkeypatch):
    d = _status(monkeypatch, "http://127.0.0.1:1", _Pool({"n8n_enabled": "true"}))
    assert (d["enabled"], d["reachable"], d["state"]) == (True, False, "unreachable")
    d = _status(monkeypatch, "http://127.0.0.1:1", _Pool(broken=True))
    assert d["state"] == "disabled"


def test_reachable_reports_version(monkeypatch):
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/healthz":
                body = b'{"status":"ok"}'
            elif self.path == "/rest/settings":
                body = json.dumps({"data": {"versionCli": "1.123.60"}}).encode()
            else:
                self.send_response(404); self.end_headers(); return
            self.send_response(200); self.end_headers(); self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        d = _status(monkeypatch, f"http://127.0.0.1:{srv.server_port}",
                    _Pool({"n8n_url": json.dumps("http://localhost:8080/n8n/")}))
    finally:
        srv.shutdown()
    assert d["enabled"] and d["reachable"] and d["state"] == "ok"
    assert d["version"] == "1.123.60" and d["url"] == "http://localhost:8080/n8n/"


def test_acl_never_allows_publish_to_msh():
    rules = n8n.n8n_acl_rules()
    assert rules[0] == {"permission": "deny", "action": "publish", "topic": "msh/#"}
    for r in rules:
        if r["permission"] == "allow" and r["action"] in ("publish", "all"):
            assert r["topic"] == "mg/n8n/#"
            assert not mqtt_match("msh/#", r["topic"].replace("#", "x"))
    subs = {r["topic"] for r in rules if r["action"] == "subscribe"}
    assert subs == {"mg/events/#", "msh/#"}
