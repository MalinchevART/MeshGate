"""22.12.2026: след рестарт на Docker EMQX отказа абонамента „#“ (SUBACK 128/135), aiomqtt не хвърли и приемникът
стоя „свързан“ без нито един пакет. Подменен е само брокерът (aiomqtt.Client); run() е истинският."""
import asyncio

import pytest

from app import mqtt_sub
from app.ingest import service as S


class Msg:
    def __init__(self, topic, payload=b"x"):
        self.topic, self.payload, self.properties, self.retain = topic, payload, None, False


class FakeBroker:
    """answers: SUBACK код за всяко поредно свързване; deaf: приема абонамента, но не доставя нищо."""
    def __init__(self, answers, deaf=()):
        self.answers, self.deaf, self.conns = list(answers), set(deaf), 0

    def client(self, **kw):
        b = self

        class C:
            async def __aenter__(self):
                self.n = b.conns; b.conns += 1
                self.q = asyncio.Queue()
                return self

            async def __aexit__(self, *a):
                return False

            async def subscribe(self, topic, qos=0):
                return [b.answers[min(self.n, len(b.answers) - 1)]]

            async def publish(self, topic, payload, qos=0, **k):
                if self.n not in b.deaf:
                    self.q.put_nowait(Msg(topic))

            @property
            def messages(self):
                async def g():
                    while True:
                        yield await self.q.get()
                return g()
        return C()


@pytest.fixture
def ingest(monkeypatch):
    monkeypatch.setattr(S, "RECONNECT_MIN", 0.01)
    i = S.IngestService.__new__(S.IngestService)
    i._stop, i.subscribed = asyncio.Event(), asyncio.Event()
    i.healthy, i._client, i.last_message_at, i.last_rx_at, i.connected_mono = False, None, None, None, None
    i._watch_session = lambda cl: None
    return i


async def _run(ing, seconds):
    t = asyncio.create_task(ing.run())
    await asyncio.sleep(seconds)
    t.cancel()
    await asyncio.gather(t, return_exceptions=True)


@pytest.mark.parametrize("code", [128, 135])
def test_refused_subscription_reconnects(monkeypatch, ingest, code):
    b = FakeBroker([code, code, 1])
    monkeypatch.setattr(S.aiomqtt, "Client", b.client)
    asyncio.run(_run(ingest, 0.3))
    assert b.conns == 3 and ingest.subscribed.is_set()


def test_not_healthy_while_refused(monkeypatch, ingest):
    monkeypatch.setattr(S.aiomqtt, "Client", FakeBroker([128]).client)
    asyncio.run(_run(ingest, 0.15))
    assert not ingest.healthy and not ingest.subscribed.is_set()


def test_deaf_subscription_is_detected_by_own_pulse(monkeypatch, ingest):
    monkeypatch.setattr(S, "PING_EVERY_S", 0.03, raising=False)
    monkeypatch.setattr(S, "PING_WAIT_S", 0.03, raising=False)
    b = FakeBroker([1], deaf={0})
    monkeypatch.setattr(S.aiomqtt, "Client", b.client)
    asyncio.run(_run(ingest, 0.5))
    assert b.conns == 2                       # глухата връзка е сменена, здравата остава
    assert ingest.last_message_at is None     # пулсът не се брои за трафик


def test_refused_codes():
    class RC:
        value = 0x87
    assert mqtt_sub.refused([0, 1, RC(), 128]) == [0x87, 128]
