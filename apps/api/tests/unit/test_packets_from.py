"""Т.1 Е1 (04.12.2026): „Пакетите му“ от профила на възел.
Опашката на темата е ГЕЙТЪТ, качил пакета (?node=); подателят е from_node (?from=).
Преди имаше само ?node= и профилът на обикновен възел показваше 0 пакета (проверено на живо: 5 от 5 възела)."""
import asyncio
import datetime as dt
from types import SimpleNamespace

from app.routes.packets import list_packets


class Pool:
    def __init__(self, rows):
        self.rows, self.sql, self.args = rows, None, None

    async def fetch(self, sql, *args):
        self.sql, self.args = sql, args
        return self.rows


def _row(**kw):
    base = {"id": "00000000-0000-0000-0000-000000000001", "ts": dt.datetime(2026, 12, 4, tzinfo=dt.timezone.utc),
            "topic": "msh/EU_868/2/e/LongFast/!gw000001", "packet_type": "meshtastic-text", "decode_status": "decoded",
            "payload_size": 10, "origin": "mqtt", "pki": False, "from_node": "!abc12345"}
    base.update(kw)
    return base


def _call(pool, **kw):
    req = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(pool=pool)))
    params = dict(topic=None, packet_type=None, decode_status=None, origin=None, channel=None, node=None,
                  sender=None, pki=None, before=None, dedupe=False, limit=50, user=None)
    params.update(kw)
    return asyncio.run(list_packets(req, **params))


def test_from_filters_by_sender_lowercase():
    p = Pool([_row()])
    out = _call(p, sender="!ABC12345")
    assert "from_node = $1" in p.sql and p.args[0] == "!abc12345"
    assert "topic LIKE" not in p.sql          # подателят не е гейтът
    assert out["data"][0]["from"] == "!abc12345"
    assert out["data"][0]["node"] == "!gw000001"


def test_node_is_still_gateway_and_row_carries_sender():
    p = Pool([_row()])
    out = _call(p, node="!gw000001")
    assert "topic LIKE $1" in p.sql and p.args[0] == "%/!gw000001"
    assert "from_node" in p.sql.split("FROM")[0]   # колоната се чете, за да я покаже списъкът
    assert out["data"][0]["from"] == "!abc12345"


def test_live_stream_carries_sender():
    """Живите редове (WebSocket) носят подателя — иначе колоната „От“ е празна, а ?from= изхвърля всеки жив пакет."""
    import pathlib
    src = pathlib.Path(__file__).resolve().parents[2].joinpath("app/ingest/service.py").read_text(encoding="utf-8")
    block = src[src.index('"type": "packet"'):][:1200]
    assert '"from": sender if device_proto == "meshtastic" else None' in block
