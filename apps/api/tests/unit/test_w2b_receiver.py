"""№18: постоянната сесия на приемника и правилото за „дупка“ (без база/брокер)."""
import datetime as dt

from app.ingest import gaps
from app.ingest import service as svc

T = dt.datetime(2026, 11, 15, 12, 0, tzinfo=dt.timezone.utc)


def test_receiver_session_is_persistent_qos1():
    kw = svc.client_kwargs("emqx", "u", "p")
    assert kw["clean_start"] is False                      # не започва с чиста сесия при всяко свързване
    assert kw["identifier"] == "meshgate-ingest"           # същото id → брокерът връща същата сесия
    assert kw["properties"].SessionExpiryInterval >= 3600  # сесията надживява рестарт/обновяване
    assert svc.SUB_QOS == 1


def test_gap_rule():
    assert gaps.is_gap(T - dt.timedelta(minutes=10), T)
    assert not gaps.is_gap(T - dt.timedelta(seconds=30), T)   # кратък рестарт: QoS 1 опашката го покрива
    assert not gaps.is_gap(None, T)                           # първо пускане — няма предишен пулс
