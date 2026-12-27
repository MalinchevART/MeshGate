"""Свързване с N&M Control: разчитане на адреса, разпознаване на сървъра и точната причина, когато го няма.
Сървърите са истински (локални), мрежата не се подменя."""

import asyncio
import socket

import pytest

from app.center import control as NC


@pytest.mark.parametrize("text,port,tls,want", [
    ("10.0.0.5", None, False, ("10.0.0.5", 80, False)),
    (" Control.Local ", 8080, False, ("control.local", 8080, False)),
    ("10.0.0.5:9000", None, False, ("10.0.0.5", 9000, False)),
    ("10.0.0.5:9000", 9100, False, ("10.0.0.5", 9100, False)),
    ("nm.example.org", None, True, ("nm.example.org", 443, True)),
    ("https://nm.example.org:8443/center/?a=1", None, False, ("nm.example.org", 8443, True)),
    ("http://nm.example.org", None, True, ("nm.example.org", 80, False)),
    ("fd00::5", 81, False, ("fd00::5", 81, False)),
    ("[fd00::5]:8080", None, False, ("fd00::5", 8080, False)),
    ("контрол.бг", None, False, ("xn--e1afmkfd4b.xn--90ae", 80, False)),
])
def test_parse(text, port, tls, want):
    if "контрол" in text:
        want = ("контрол.бг".encode("idna").decode(), 80, False)
    a = NC.parse_address(text, port, tls)
    assert (a.host, a.port, a.tls) == want


@pytest.mark.parametrize("text,code", [
    ("", "bad_host"), ("   ", "bad_host"), ("10.0.0.300", "bad_host"), ("10.0.0", "bad_host"), ("a b", "bad_host"),
    ("ftp://x", "bad_host"), ("user:pw@host", "bad_host"), ("host/..\\x y", "bad_host"), ("-x", "bad_host"),
    ("host:99999", "bad_port"), ("host:abc", "bad_port"), ("host:0", "bad_port")])
def test_parse_bad(text, code):
    with pytest.raises(NC.AddressError) as e:
        NC.parse_address(text)
    assert str(e.value) == code


def test_url():
    assert NC.Address("fd00::5", 8080, False).url() == "http://[fd00::5]:8080"
    assert NC.Address("a", 443, True).url() == "https://a" and NC.Address("a", 443, False).url() == "http://a:443"


def test_identify():
    assert NC.identify("<title>N&amp;M Control Center</title>") == (True, "N&M Control Center")
    assert NC.identify("<title>\n N&M Control </title>")[0]
    assert NC.identify("<title>MeshGate</title>") == (False, "MeshGate")
    assert NC.identify("{}") == (False, None)


async def _serve(pages, delay=0.0):
    async def h(r, w):
        try:
            path = (await r.readline()).split()[1].decode()
            while (await r.readline()).strip():
                pass
            await asyncio.sleep(delay)
            st, body = pages.get(path, (404, "<title>няма</title>"))
            b = body.encode()
            w.write(f"HTTP/1.1 {st} X\r\nContent-Type: text/html\r\nContent-Length: {len(b)}\r\nConnection: close\r\n\r\n".encode() + b)
            await w.drain()
        except (IndexError, ConnectionError, asyncio.CancelledError):
            pass
        finally:
            w.close()
    s = await asyncio.start_server(h, "127.0.0.1", 0)
    return s, s.sockets[0].getsockname()[1]


def _find(pages, delay=0.0, tls=False):
    async def go():
        s, p = await _serve(pages, delay)
        try:
            return p, await NC.find(NC.Address("127.0.0.1", p, tls))
        finally:
            s.close()
    return asyncio.run(go())


OK = (200, "<title>N&amp;M Control Center</title>")


def test_find_in_stack_and_standalone():
    p, f = _find({"/center/": OK})
    assert f["ok"] and f["code"] == "ok" and f["ui_url"] == f"http://127.0.0.1:{p}/center/"
    p, f = _find({"/": OK})
    assert f["ok"] and f["ui_url"] == f"http://127.0.0.1:{p}/"


def test_find_other_server_is_not_control():
    # MeshGate отговаря с 200 и своята страница на всеки адрес
    mg = (200, "<title>MeshGate</title>")
    _, f = _find({"/center/": mg, "/": mg})
    assert not f["ok"] and f["code"] == "not_control" and f["title"] == "MeshGate"
    _, f = _find({"/": (500, OK[1])})
    assert not f["ok"] and f["code"] == "not_control" and f["title"] is None


def test_find_refused_dns_tls_timeout(monkeypatch):
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    free = s.getsockname()[1]
    s.close()
    assert asyncio.run(NC.find(NC.Address("127.0.0.1", free, False)))["code"] == "refused"
    assert asyncio.run(NC.find(NC.Address("nqma-takav.invalid", 80, False)))["code"] == "dns"
    assert _find({"/center/": OK}, tls=True)[1]["code"] == "tls"
    monkeypatch.setattr(NC, "TIMEOUT_S", 0.3)
    assert _find({"/center/": OK}, delay=2)[1]["code"] == "timeout"
