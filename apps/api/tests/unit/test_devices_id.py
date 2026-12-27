"""GET /v1/devices/{id}: id, който не е UUID (напр. /devices/summary), е 422, не 500 от asyncpg."""
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.routes import devices


def test_devices_non_uuid_is_422():
    app = FastAPI()
    app.include_router(devices.router)
    for dep in (devices.require_viewer, devices.require_operator, devices.require_admin):
        app.dependency_overrides[dep] = lambda: None
    c = TestClient(app)
    assert c.get("/v1/devices/summary").status_code == 422
    assert c.get("/v1/devices/summary/events").status_code == 422
    assert c.post("/v1/devices/!abc/mute").status_code == 422


def test_invalid_uuid_db_error_is_404():
    """Остатъчният случай: маршрути с id: str, които подават лош UUID към asyncpg, дават 404, не 500."""
    import asyncpg
    from fastapi import APIRouter
    from app import main

    r = APIRouter()

    @r.get("/_t/{x}")
    async def _t(x: str):
        raise asyncpg.exceptions.DataError(f"invalid input for query argument $1: '{x}' (invalid UUID '{x}': length must be between 32..36 characters)")

    main.app.include_router(r)
    c = TestClient(main.app, raise_server_exceptions=False)
    resp = c.get("/_t/zzz")
    assert resp.status_code == 404 and resp.json()["error"]["code"] == "not_found"
