"""Е1 т.7: write:names — прякор на нод от външно приложение (MeshControl)."""
from app.ext.scopes import ALL_SCOPES, SCOPE_HELP, has_scope


def test_write_names_scope_exists_and_is_not_read_wildcard():
    assert "write:names" in ALL_SCOPES and "write:names" in SCOPE_HELP
    assert not has_scope(["read:*"], "write:names")
    assert has_scope(["write:names"], "write:names")


def test_route_registered():
    from app.routes.ext import router
    assert any(getattr(r, "path", "") == "/v1/ext/names" and "PUT" in getattr(r, "methods", set()) for r in router.routes)
