"""Регресии от QA рунд 1 (вътрешен преглед)."""
from app.ingest.service import decode_generic


def test_b01_json_array_payload_is_wrapped_in_dict():
    """QA-B01: [1,2,3] връщаше decoded=list -> AttributeError в _handle."""
    for raw in (b"[1,2,3]", b'[{"t":1}]'):
        d = decode_generic(raw)
        assert d["decode_status"] == "decoded"
        assert isinstance(d["decoded"], dict)
    assert decode_generic(b'{"t": 1}')["decoded"] == {"t": 1}


def test_b04_http_error_does_not_leak_url_secrets():
    """QA-B04: httpx raise_for_status() слага целия URL (с bot токена) в текста."""
    import httpx
    import pytest
    from app.security import raise_for_status_safe

    req = httpx.Request("POST", "https://api.telegram.org/bot123:SECRET/sendMessage")
    bad = httpx.Response(401, request=req)
    with pytest.raises(RuntimeError) as ei:
        raise_for_status_safe(bad)
    assert "SECRET" not in str(ei.value) and "401" in str(ei.value)
    raise_for_status_safe(httpx.Response(200, request=req))  # успехът не хвърля


async def test_b05_routing_does_not_block_ingest():
    """QA-B05: _run_routing връща веднага, докато доставката още тече."""
    import asyncio
    import types
    from app.ingest.service import IngestService

    gate = asyncio.Event()
    done = []

    class R:
        async def handle_local(self, *a):
            await gate.wait()
            done.append(1)

    ing = IngestService(pool=None, bridge=None)
    ing.routing = R()
    await asyncio.wait_for(ing._run_routing("a/b", b"{}", {}, "local"), timeout=0.5)
    assert not done and len(ing._bg) == 1
    gate.set()
    await asyncio.sleep(0.05)
    assert done == [1] and not ing._bg


async def test_b06_no_match_is_not_journaled():
    """QA-B06: no_match не пише ред в routing_executions (нито ползва пула)."""
    from app.routing.engine import Trace
    from app.routing.service import RoutingEngine

    class Pool:
        def acquire(self):
            raise AssertionError("не бива да се пише за no_match")

    eng = RoutingEngine(Pool(), None)
    await eng._record(Trace(rule_id="r1", rule_name="x", decision="no_match"), 1, 0, 0)
    await eng._record(Trace(rule_id="r1", rule_name="x", decision="skipped_disabled"), 1, 0, 0)


def test_b07_login_rate_limit_key_uses_rightmost_xff():
    """QA-B07: различни клиенти зад един прокси не делят лимит; подправеният
    ляв XFF не помага за заобикаляне."""
    import types
    from app.security import client_ip

    def req(xff, host="10.0.0.2"):
        return types.SimpleNamespace(
            headers={"x-forwarded-for": xff} if xff else {},
            client=types.SimpleNamespace(host=host))

    assert client_ip(req("203.0.113.9")) == "203.0.113.9"
    assert client_ip(req("1.2.3.4, 203.0.113.9")) == "203.0.113.9"
    assert client_ip(req("")) == "10.0.0.2"
