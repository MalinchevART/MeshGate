"""ФZ/3: матрицата между зоните през общия PolicyEngine (решения, специфичност,
allow_channels, monitor, броячи/пръстен в ZoneRuntime)."""
import time

from app.policy.engine import PolicyEngine
from app.policy.match import PolicyCtx
from app.zones.matrix import DEFAULTS, build_rules, validate_cell
from app.zones.runtime import ZoneRuntime
import pytest

B = "bridge:0b5a7c1e-1111-2222-3333-444455556666"


def cells(extra=()):
    c = {(s, d): dict(src_zone=s, dst_zone=d, action=a, params=p) for s, d, a, p, _ in DEFAULTS}
    for x in extra:   # както PK (src,dst) в zone_policy: по-късният замества
        c[(x["src_zone"], x["dst_zone"])] = x
    return list(c.values())


def ev(eng, src, dst, stage="core", channel=None):
    return eng.evaluate(PolicyCtx(src_zone=src, dst_zone=dst, channel=channel), stage)


def engine(extra=()):
    return PolicyEngine(build_rules(cells(extra)))


@pytest.mark.parametrize("src,dst,blocked", [
    (B, "own", True), (B, "air", True), (B, "internal", True),
    ("external", "internal", True), ("external", "air", True),
    ("iot", "air", True), ("iot", "own", True),
    ("own", "air", False), ("internal", "air", False), ("internal", "own", False),
    ("own", "core", False), (B, "core", False), ("external", "core", False),
    ("ha", "ha", False),
])
@pytest.mark.parametrize("stage", ["edge", "core", "egress"])
def test_default_matrix(src, dst, blocked, stage):
    assert ev(engine(), src, dst, stage).blocked is blocked


def test_own_to_bridge_default_is_monitor_not_block():
    d = ev(engine(), "own", B, "egress", "LongFast")
    assert not d.blocked and d.verdict == "would_deny"


def test_own_to_bridge_allow_channels_deny():
    e = engine([dict(src_zone="own", dst_zone="bridge:*", action="deny",
                     params={"allow_channels": ["LongFast"]})])
    assert not ev(e, "own", B, "egress", "LongFast").blocked
    assert ev(e, "own", B, "egress", "Private").blocked
    assert ev(e, "own", B, "egress", None).blocked


def test_specific_bridge_beats_wildcard():
    e = engine([dict(src_zone="own", dst_zone=B, action="deny", params={}),
                dict(src_zone="own", dst_zone="bridge:*", action="allow", params={})])
    assert ev(e, "own", B, "egress", "X").blocked
    assert not ev(e, "own", "bridge:other", "egress", "X").blocked


def test_allow_overrides_default_deny():
    e = engine([dict(src_zone="bridge:*", dst_zone="air", action="allow", params={})])
    assert not ev(e, B, "air", "egress").blocked      # админът е отворил bridge→air
    assert ev(e, "external", "air", "egress").blocked  # останалите default-и важат


def test_validate_cell():
    assert validate_cell("own", "bridge:*", "deny", {"allow_channels": [" A "]}) == {"allow_channels": ["A"]}
    for args in [("nope", "own", "deny", {}), ("own", "air", "block", {}),
                 ("air", "own", "deny", {}), ("own", "air", "deny", {"allow_channels": "x"})]:
        with pytest.raises(ValueError):
            validate_cell(*args)


def test_runtime_counts_flows_and_samples():
    rt = ZoneRuntime(None)
    rt.apply_config(cells(), {}, {})
    ctx = PolicyCtx(src_zone="external", dst_zone="internal", topic="nm/x", gateway_id="!g")
    assert rt.evaluate(ctx, "core").blocked
    ok = PolicyCtx(src_zone="own", dst_zone="core", topic="msh/EU/2/e/LongFast/!a")
    assert not rt.evaluate(ok, "core").blocked
    mon = PolicyCtx(src_zone="own", dst_zone=B, topic="msh/EU/2/e/Priv/!a")
    assert not rt.evaluate(mon, "egress").blocked
    pend = {(s, d, v): n for (m, s, d, v), n in rt._pending.items()}
    assert pend[("external", "internal", "deny")] == 1
    assert pend[("own", "core", "allow")] == 1
    assert pend[("own", B, "monitor")] == 1
    assert rt.samples("external", "internal")[0]["topic"] == "nm/x"
    assert rt.samples("own", "bridge:*")[0]["verdict"] == "monitor"
    assert mon.channel == "Priv"   # каналът се взема от темата


def test_policy_runtime_merges_filters_and_zones():
    from app.policy.runtime import PolicyRuntime
    pr = PolicyRuntime(None)
    rt = ZoneRuntime(None)
    rt.apply_config(cells(), {}, {})
    pr.zones = rt
    assert pr.apply(PolicyCtx(src_zone="external", dst_zone="internal"), "core").blocked
    assert not pr.apply(PolicyCtx(src_zone="external", dst_zone="core"), "core").blocked
    assert not pr.apply(PolicyCtx(), "core").blocked   # без зони — матрицата не участва
    assert pr.apply_zone(PolicyCtx(src_zone=B, dst_zone="air"), "egress").blocked
