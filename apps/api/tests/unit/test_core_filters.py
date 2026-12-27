"""Етап 5: филтър в ядрото — превод, двигател (Турну-Мъгуреле), предложението."""
import pytest

from app.analytics.point_advice import build_core_advice
from app.endpoints.core_filters import core_name, translate_core
from app.endpoints.filters import is_point_out
from app.policy.engine import DENY, PASS, WOULD_DENY, PolicyEngine, Rule, validate_rule
from app.policy.match import PolicyCtx


def _eng(stage, match, mode="enforce"):
    m, p = validate_rule(stage, "deny", mode, {}, match)
    return PolicyEngine([Rule(id="r", name="r", stage=stage, action="deny", match=m, mode=mode, enabled=True,
                              priority=100, params=p, seq=0)])


def test_turnu_core_stops_only_that_channel_from_that_gateway():
    stage, match, src = translate_core("gateway", "!AB12CD34", ["Sofia"])
    assert stage == "core" and match == {"gateway_ids": ["!ab12cd34"], "channels": ["Sofia"]} and src["id"] == "!ab12cd34"
    e = _eng(stage, match)
    assert e.evaluate(PolicyCtx(gateway_id="!ab12cd34", channel="Sofia"), "core").verdict == DENY
    assert e.evaluate(PolicyCtx(gateway_id="!ab12cd34", channel="Bulgaria"), "core").verdict == PASS
    assert e.evaluate(PolicyCtx(gateway_id="!00000001", channel="Sofia"), "core").verdict == PASS


def test_watch_mode_only_counts():
    stage, match, _ = translate_core("gateway", "ab12cd34", ["Sofia"])
    d = _eng(stage, match, "dry_run").evaluate(PolicyCtx(gateway_id="!ab12cd34", channel="Sofia"), "core")
    assert d.verdict == WOULD_DENY and not d.blocked


def test_node_source():
    stage, match, src = translate_core("node", "!0000beef", ["Sofia"])
    assert match["from_nodes"] == [0xBEEF] and src["id"] == "!0000beef"
    e = _eng(stage, match)
    assert e.evaluate(PolicyCtx(from_node=0xBEEF, channel="Sofia"), "core").blocked
    assert not e.evaluate(PolicyCtx(from_node=0xBEEF, channel="Bulgaria"), "core").blocked


def test_toward_bridge_is_point_out_and_node_refused():
    stage, match, _ = translate_core("gateway", "!ab12cd34", ["Sofia"], "bridge:11111111-1111-1111-1111-111111111111")
    assert stage == "egress" and is_point_out(stage, match["dst_zones"])
    e = _eng(stage, match)
    ctx = PolicyCtx(bridge_id="x", channel="Sofia", gateway_id="!ab12cd34", dst_zone="bridge:11111111-1111-1111-1111-111111111111")
    assert e.evaluate(ctx, "egress").blocked
    with pytest.raises(ValueError):
        translate_core("node", "!0000beef", ["Sofia"], "bridge:x")


@pytest.mark.parametrize("args", [("gateway", "!ab12cd34", []), ("gateway", "nonsense", ["S"]), ("x", "!ab12cd34", ["S"]),
                                  ("gateway", "!ab12cd34", ["S"], "air")])
def test_refused(args):
    with pytest.raises(ValueError):
        translate_core(*args)


def test_name():
    assert core_name({"kind": "gateway", "id": "!ab12cd34"}, ["Sofia"], None) == "Спри канал Sofia от гейт !ab12cd34 (в ядрото)"


def test_dominant_advice():
    rows = [{"gateway": "!ab12cd34", "channel": "Sofia", "packets": 900, "total": 1000, "gateways": 5},
            {"gateway": "!00000002", "channel": "Bulgaria", "packets": 400, "total": 1000, "gateways": 5},
            {"gateway": "!00000003", "channel": "Tiny", "packets": 900, "total": 900, "gateways": 1}]
    a = build_core_advice(rows, set())
    assert [x["key"] for x in a] == ["pt_core_dominant|!ab12cd34|Sofia"]
    assert a[0]["evidence"]["numbers"]["share_pct"] == 90 and a[0]["action"]["type"] == "navigate"
    assert build_core_advice(rows, {("!ab12cd34", "Sofia")}) == []


def test_all_advice_fit_the_table():
    """advisor_items: severity ∈ {info, warn}, subject е dict или None — иначе цялата партида пада."""
    import datetime as dt
    from app.analytics.point_advice import build_zone_advice
    now = dt.datetime(2026, 11, 20, tzinfo=dt.timezone.utc)
    lv = [{"level": 4, "mode": "dry_run", "enabled": True, "rules": ["r"], "watch_since": now - dt.timedelta(hours=30),
           "would_deny": 5, "pass": 1}]
    rows = [{"gateway": "!ab12cd34", "channel": "Sofia", "packets": 900, "total": 1000, "gateways": 5}]
    for a in build_zone_advice(lv, [{"channel": "X", "packets": 3}], now) + build_core_advice(rows, set()):
        assert a["severity"] in ("info", "warn")
        assert a["subject"] is None or isinstance(a["subject"], dict)
