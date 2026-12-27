"""№9: карантина за нов гейт — чисти функции, зона и матрица (без БД)."""
import datetime as dt

import pytest

from app.policy.engine import PolicyEngine
from app.policy.match import PolicyCtx
from app.zones.classify import Registry, classify, valid_zone
from app.zones.matrix import DEFAULTS, build_rules
from app.zones.quarantine import DEFAULTS as QD, clean_settings, decide_entry, evaluate_release

NOW = dt.datetime(2026, 11, 15, 12, 0, tzinfo=dt.timezone.utc)


def test_defaults_are_advice_24h():
    assert QD["mode"] == "advice" and QD["hours"] == 24      # по подразбиране само предложение


def test_decide_entry_by_mode_and_trust():
    adv, auto, off = (clean_settings({"mode": m}) for m in ("advice", "auto", "off"))
    assert decide_entry(adv, "observed", "mqtt") == "suggested"
    assert decide_entry(auto, "observed", "mqtt") == "active"
    assert decide_entry(off, "observed", "mqtt") == "exempt"
    assert decide_entry(auto, "trusted", "mqtt") == "exempt"      # собствен гейт не се карантинира
    assert decide_entry(auto, "observed", "bridge") == "exempt"


@pytest.mark.parametrize("bad", [{"mode": "x"}, {"hours": 0}, {"min_score": 101}, {"min_packets": True}])
def test_settings_validation(bad):
    with pytest.raises(ValueError):
        clean_settings(bad)


def _rel(**kw):
    base = dict(since=NOW - dt.timedelta(hours=30), until=NOW - dt.timedelta(hours=6), now=NOW,
                packets=500, anomalies=0, score=80)
    base.update(kw)
    return evaluate_release(clean_settings({}), **base)


def test_release_when_all_criteria_met():
    assert _rel()["ready"] is True


@pytest.mark.parametrize("kw,failed", [
    ({"until": NOW + dt.timedelta(hours=2)}, "time"), ({"packets": 10}, "packets"),
    ({"anomalies": 1}, "anomalies"), ({"score": 20}, "score"), ({"score": None}, "score"),
])
def test_release_blocked_by_each_criterion(kw, failed):
    r = _rel(**kw)
    assert r["ready"] is False and r["checks"][failed] is False


REG = Registry(trusted={"!aaaa0001": None}, cred_kind={}, quarantined=frozenset({"!bbbb0001", "!aaaa0001"}))


def test_new_gateway_classified_quarantine_but_trusted_never():
    t = "msh/EU_868/2/e/LongFast/{}"
    c = classify(t.format("!bbbb0001"), gateway_id="!BBBB0001", reg=REG)
    assert c.zone == "quarantine" and c.dst == "core"
    assert classify(t.format("!aaaa0001"), gateway_id="!aaaa0001", reg=REG).zone == "own"
    assert classify(t.format("!cccc0001"), gateway_id="!cccc0001", reg=REG).zone == "external"
    assert valid_zone("quarantine")


def _eng():
    cells = [dict(src_zone=s, dst_zone=d, action=a, params=p) for s, d, a, p, _ in DEFAULTS]
    return PolicyEngine(build_rules(cells))


@pytest.mark.parametrize("dst,blocked", [("bridge:abc", True), ("air", True), ("own", True),
                                         ("internal", True), ("core", False)])
def test_quarantine_zone_observes_but_forwards_nothing(dst, blocked):
    d = _eng().evaluate(PolicyCtx(src_zone="quarantine", dst_zone=dst), "egress")
    assert d.blocked is blocked


def test_non_gateway_ids_are_exempt():
    cfg = clean_settings({"mode": "auto"})
    assert decide_entry(cfg, "observed", "mqtt", "nm/pe2bdf") == "exempt"
    assert decide_entry(cfg, "observed", "mqtt", "!deadbeef") == "active"
