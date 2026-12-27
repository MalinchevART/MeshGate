"""Ф7b: чисти части на engine-а, Prometheus рендерът, достъпът до /metrics, wiring към автоматизацията."""
import asyncio

import pytest
from starlette.requests import Request

from app.analytics import detectors as D
from app.analytics.engine import bridge_rows_from_minutes, rhythm_from_minutes
from app.analytics.prom import esc, render

NOW = 1_800_000_000.0
M = int(NOW // 60)
TH = D.thresholds(None)


def test_bridge_rows_baseline_and_current():
    # 24 ч база: 40 съобщ./мин-кош от 10 мин => 4/мин; последните 10 мин: 1/мин
    mins = {m: 4 for m in range(M - 11 - 1440, M - 11)}
    mins.update({m: 1 for m in range(M - 11, M - 1)})
    mins[M - 1] = 0            # още неизтрита минута — не се брои
    rows = bridge_rows_from_minutes({"b1": mins}, {"b1": "Мост"}, NOW)
    assert rows[0]["current"] == 10 and rows[0]["baseline"] == 40 and rows[0]["name"] == "Мост"
    assert D.detect_bridge_degraded(rows, TH) == []          # 10/40 = 25% — не е СТРОГО под прага 0.25


def test_bridge_rows_drop_detected():
    mins = {m: 4 for m in range(M - 11 - 600, M - 11)}
    rows = bridge_rows_from_minutes({"b1": mins}, {}, NOW)          # в последните 10 мин — нищо
    assert rows[0]["current"] == 0 and rows[0]["baseline"] == 40
    assert [x.subject for x in D.detect_bridge_degraded(rows, TH)] == ["b1"]


def test_bridge_rows_young_bridge_has_no_history():
    rows = bridge_rows_from_minutes({"b1": {M - 5: 100}}, {}, NOW)
    assert rows == []                                              # няма минало → не се оценява
    rows = bridge_rows_from_minutes({"b1": {M - 30: 500, M - 5: 0}}, {}, NOW)
    assert D.detect_bridge_degraded(rows, TH) == []                 # 1 кош с трафик < 6


def test_rhythm_from_minutes():
    assert rhythm_from_minutes(list(range(100, 160))) == 60.0
    assert rhythm_from_minutes([1, 2]) is None
    assert rhythm_from_minutes([0, 5, 10, 15, 200]) == 300.0


def test_prom_render_and_escape():
    txt = render([("a_b", "gauge", "помощ", [({"k": 'x"y\n'}, 1.5), ({}, float("nan")), ({}, 2)]),
                  ("c_total", "counter", "h", [({"bridge": "m"}, 7)])])
    assert '# TYPE a_b gauge' in txt and 'a_b{k="x\\"y\\n"} 1.5' in txt and "a_b 2" in txt and "nan" not in txt.lower()
    assert 'c_total{bridge="m"} 7' in txt and txt.endswith("\n")
    assert esc('a\\b') == 'a\\\\b'


def req(host="127.0.0.1", headers=None, cookie=None):
    h = [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]
    return Request({"type": "http", "method": "GET", "path": "/metrics", "headers": h,
                    "client": (host, 1234), "app": object()})


async def test_metrics_access_rules(monkeypatch):
    from fastapi import HTTPException
    from app.routes import metrics as mm
    monkeypatch.setattr(mm, "current_user", _no_user)
    await mm._authorized(req("127.0.0.1"))                                     # loopback без прокси → да
    for hdrs in ({"x-forwarded-for": "1.2.3.4"}, {"x-real-ip": "1.2.3.4"}, {"via": "1.1 proxy"}):
        with pytest.raises(HTTPException) as e:
            await mm._authorized(req("127.0.0.1", hdrs))                       # зад прокси → не
        assert e.value.status_code == 401
    with pytest.raises(HTTPException):
        await mm._authorized(req("10.0.0.5"))                                  # чужд адрес → не
    monkeypatch.setattr(mm, "settings", lambda: type("S", (), {"meshgate_metrics_token": "s3cret"})())
    await mm._authorized(req("10.0.0.5", {"authorization": "Bearer s3cret"}))
    with pytest.raises(HTTPException):
        await mm._authorized(req("10.0.0.5", {"authorization": "Bearer wrong"}))


async def test_metrics_roles(monkeypatch):
    from fastapi import HTTPException
    from app.routes import metrics as mm
    from app.security import CurrentUser

    async def viewer(_r):
        return CurrentUser(id="1", username="v", role="viewer")

    async def admin(_r):
        return CurrentUser(id="2", username="a", role="admin")
    monkeypatch.setattr(mm, "current_user", viewer)
    with pytest.raises(HTTPException) as e:
        await mm._authorized(req("10.0.0.5"))
    assert e.value.status_code == 403
    monkeypatch.setattr(mm, "current_user", admin)
    await mm._authorized(req("10.0.0.5", {"x-forwarded-for": "9.9.9.9"}))


async def _no_user(_r):
    return None


# ---- wiring към автоматизацията ----
def _svc():
    from app.automation.service import AutomationService
    svc = AutomationService.__new__(AutomationService)
    published = []

    class Bus:
        def publish(self, ev):
            published.append(ev)

    class Rules:
        def __init__(self, kinds):
            self.kinds = kinds

        def for_kind(self, k):
            return [1] if k in self.kinds else []
    svc.bus = Bus()
    svc.rules = Rules({"anomaly.spike"})
    return svc, published


def test_on_anomaly_publishes_kind_alias_and_resolved():
    svc, pub = _svc()
    item = {"id": 5, "kind": "flood", "subject": "!f1", "score": 6.0, "explain": "наводнение",
            "culprit": {"type": "node", "id": "!f1", "name": "Хълм"}}
    svc.on_anomaly([item], [])
    kinds = [e.kind for e in pub]
    assert kinds == ["anomaly.flood", "anomaly.spike"]        # псевдонимът само защото има правило
    e = pub[0]
    assert e.node_id == "!f1" and e.vars["severity"] == "warn" and e.vars["culprit_name"] == "Хълм"
    assert pub[1].vars["_alias"] is True and "_alias" not in e.vars
    nm = e.nm("main")
    assert nm["kind"] == "anomaly.flood" and nm["subject"]["type"] == "node" and nm["severity"] == "warn"
    assert nm["data"]["anomaly_id"] == 5 and nm["data"]["explain"] == "наводнение"
    svc.on_anomaly([], [item])
    assert pub[-1].kind == "anomaly.resolved" and pub[-1].vars["state"] == "resolved" and pub[-1].vars["severity"] == "info"


def test_on_anomaly_bridge_culprit_subject_and_spoof_severity():
    svc, pub = _svc()
    svc.on_anomaly([{"id": 1, "kind": "bridge_degraded", "subject": "b-uuid", "score": 3, "explain": "x",
                     "culprit": {"type": "bridge", "id": "b-uuid", "name": "Публичен"}},
                    {"id": 2, "kind": "spoof", "subject": "!aa", "score": 4, "explain": "y",
                     "culprit": {"type": "node", "id": "!aa", "name": "!aa"}}], [])
    b, s = pub[0], pub[-1]
    assert b.node_id is None and b.nm("main")["subject"] == {"type": "bridge", "id": "b-uuid", "name": "Публичен"}
    assert s.vars["severity"] == "critical" and s.nm("main")["severity"] == "critical"
    assert [e.kind for e in pub] == ["anomaly.bridge_degraded", "anomaly.spoof"]     # няма правило за anomaly.drop


def test_nm_topic_for_anomalies_is_single():
    from app.automation.events import nm_event_topic
    assert nm_event_topic("main", "anomaly.flood") == "nm/meshgate/main/events/anomaly"
    assert nm_event_topic("main", "anomaly.resolved") == "nm/meshgate/main/events/anomaly"
    assert nm_event_topic("main", "mesh.text") == "nm/meshgate/main/events/mesh.text"


def _rule(kind, params):
    from app.automation.engine import CompiledRule
    from app.automation.model import Limits
    return CompiledRule(id="r1", name="р", enabled=True, origin="user", kind=kind, params=params,
                        conditions=[], actions=[], limits=Limits())


def test_anomaly_rule_matching():
    from app.automation.engine import match_trigger
    from app.automation.events import AutoEvent
    ev = AutoEvent("anomaly.flood", 1.0, "!f1", {"score": 5.0, "anomaly_kind": "flood"})
    assert match_trigger(_rule("anomaly.flood", {}), ev, {}).matched
    assert match_trigger(_rule("anomaly.flood", {"min_score": 3}), ev, {}).matched
    assert not match_trigger(_rule("anomaly.flood", {"min_score": 9}), ev, {}).matched
    assert not match_trigger(_rule("anomaly.spoof", {}), ev, {}).matched             # друг вид
    rv = AutoEvent("anomaly.resolved", 1.0, "!f1", {"anomaly_kind": "spoof"})
    assert match_trigger(_rule("anomaly.resolved", {"anomaly_kind": "spoof"}), rv, {}).matched
    assert not match_trigger(_rule("anomaly.resolved", {"anomaly_kind": "flood"}), rv, {}).matched
