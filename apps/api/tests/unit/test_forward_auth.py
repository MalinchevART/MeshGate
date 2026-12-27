"""Общ вход (ADR-013): /v1/auth/forward за Traefik forwardAuth (без БД)."""
import asyncio
from types import SimpleNamespace

from app import security
from app.routes import auth


def _call(monkeypatch, user, **kw):
    async def fake(_req):
        return user
    monkeypatch.setattr(security, "current_user", fake)
    return asyncio.run(auth.forward_auth(SimpleNamespace(), **kw))


def test_role_mapping():
    assert auth.forward_headers("a", "admin")["X-Webauth-Role"] == "Admin"
    assert auth.forward_headers("a", "operator")["X-Webauth-Role"] == "Editor"
    assert auth.forward_headers("a", "viewer")["X-Webauth-Role"] == "Viewer"
    assert auth.forward_headers("a", "нещо")["X-Webauth-Role"] == "Viewer"


def test_valid_session_headers(monkeypatch):
    r = _call(monkeypatch, SimpleNamespace(username="ivan", role="operator"))
    assert r.status_code == 204
    assert r.headers["x-webauth-user"] == "ivan"
    assert r.headers["x-webauth-name"] == "ivan"
    assert r.headers["x-webauth-role"] == "Editor"


def test_no_session_401(monkeypatch):
    assert _call(monkeypatch, None).status_code == 401


def test_optional_no_session_204_without_headers(monkeypatch):
    r = _call(monkeypatch, None, optional=1)
    assert r.status_code == 204 and "x-webauth-user" not in r.headers
