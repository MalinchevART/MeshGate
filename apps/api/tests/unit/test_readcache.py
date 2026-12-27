import asyncio

import pytest
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.testclient import TestClient

from app.readcache import ReadCache, cached_read


def run(c):
    return asyncio.run(c)


def test_single_flight_ttl_and_stale():
    now = [0.0]; n = [0]

    async def make():
        n[0] += 1
        await asyncio.sleep(0.01)
        return n[0]

    async def go():
        c = ReadCache(clock=lambda: now[0])
        assert await asyncio.gather(*[c.get("k", 5, make, 10) for _ in range(8)]) == [1] * 8
        now[0] = 4; assert await c.get("k", 5, make, 10) == 1
        now[0] = 7; assert await c.get("k", 5, make, 10) == 1      # старият веднага …
        await asyncio.sleep(0.05)
        assert await c.get("k", 5, make, 10) == 2                  # … новият е сметнат отзад
        now[0] = 99; assert await c.get("k", 5, make, 10) == 3     # прекалено стар → чака
    run(go())


def test_error_not_cached_and_cancel_does_not_kill_others():
    async def go():
        c = ReadCache(); calls = [0]

        async def bad():
            calls[0] += 1
            raise RuntimeError("x")
        for _ in range(2):
            with pytest.raises(RuntimeError):
                await c.get("e", 5, bad)
        assert calls[0] == 2

        async def slow():
            await asyncio.sleep(0.05)
            return "ok"
        a, b = asyncio.create_task(c.get("s", 5, slow)), asyncio.create_task(c.get("s", 5, slow))
        await asyncio.sleep(0.01); a.cancel()
        assert await b == "ok"
    run(go())


def test_drop_during_compute_is_not_stored():
    async def go():
        c = ReadCache(); v = ["old"]

        async def make():
            x = v[0]
            await asyncio.sleep(0.03)
            return x
        t = asyncio.create_task(c.get("devices:1", 50, make))
        await asyncio.sleep(0.01); v[0] = "new"; c.drop("devices:")
        await t
        assert await c.get("devices:1", 50, make) == "new"
    run(go())


def test_rights_are_checked_before_cache_and_params_split_the_key():
    app = FastAPI(); app.state.readcache = ReadCache(); calls = []

    async def user(request: Request):
        if request.headers.get("x") != "1":
            raise HTTPException(401)
        return "u"

    @app.get("/r")
    @cached_read("r", ttl=60)
    async def r(request: Request, hours: int = 24, user=Depends(user)):
        calls.append(hours)
        return {"h": hours}
    c = TestClient(app); h = {"x": "1"}
    assert c.get("/r", headers=h).json() == c.get("/r", headers=h).json() == {"h": 24}
    assert c.get("/r?hours=3", headers=h).json() == {"h": 3} and calls == [24, 3]
    assert c.get("/r").status_code == 401      # пълен кеш не отваря вратата
