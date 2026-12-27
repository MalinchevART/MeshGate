"""Етап 7: опознаване (фази по време и ниво) и профили навън — чистата част и двигателят."""
from datetime import datetime, timedelta, timezone

from app.endpoints.learning import Point, default_profile, desired_rules, effective_profile, phase_of
from app.policy.engine import PolicyEngine, Rule
from app.policy.match import PolicyCtx, parse_match

NOW = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)


def ago(h: float) -> datetime:
    return NOW - timedelta(hours=h)


def test_phase_by_level_and_time():
    assert phase_of(4, ago(1), NOW, 24, 48).phase == 0
    assert phase_of(4, ago(1), NOW, 24, 48).next_at == ago(1) + timedelta(hours=24)
    assert phase_of(4, ago(25), NOW, 24, 48).phase == 1
    assert phase_of(4, ago(49), NOW, 24, 48).phase == 2
    # ниво 6: списък 2 само ръчно — остава на списък 1 завинаги
    p = phase_of(6, ago(500), NOW, 48, None)
    assert (p.phase, p.next_phase) == (1, None)
    # 1–3 и 7 не се опознават
    for lv in (1, 2, 3, 7):
        assert phase_of(lv, ago(0), NOW, 24, 48).phase == -1


def test_hold_and_release_win_over_time():
    assert phase_of(4, ago(500), NOW, 24, 48, hold=True).phase == 0
    assert phase_of(4, ago(0), NOW, 24, 48, released=True).phase == 2
    assert phase_of(4, ago(0), NOW, None, None).phase == 0      # без срокове — слуша, докато човек не реши


def test_profiles_default_by_zone():
    assert default_profile(2) == "own" and default_profile(4) == "common"
    assert effective_profile(5, None) == "common" and effective_profile(5, "friends") == "friends"


MODES = {lv: ("enforce", True) for lv in range(1, 8)}


def _engine(rules: list[dict]) -> PolicyEngine:
    return PolicyEngine([Rule(id=r["factory_key"], name=r["name"], stage=r["stage"], action=r["action"],
                              match=parse_match(r["match"]), mode=r["mode"], priority=r["priority"])
                         for r in rules])


def test_rules_group_by_level_and_phase():
    pts = [Point("e1", "gateway", "!AAAA0001", 4, 0, "common"), Point("e2", "gateway", "!aaaa0002", 4, 0, "common"),
           Point("e3", "gateway", "!aaaa0003", 4, 1, "common"), Point("e4", "gateway", "!aaaa0004", 4, 2, "common")]
    rules = {r["factory_key"]: r for r in desired_rules(pts, ["LongFast"], ["Sofia"], MODES)}
    assert rules["L4:learn0:gw"]["match"]["gateway_ids"] == ["!aaaa0001", "!aaaa0002"]
    assert rules["L4:learn1:gw"]["match"] == {"gateway_ids": ["!aaaa0003"], "channels_not": ["LongFast"]}
    assert not any("e4" in k or "!aaaa0004" in str(r["match"]) for k, r in rules.items())   # фаза 2 — само етап 3


def test_no_members_no_rule():
    # празен gateway_ids би хванал ВСИЧКО — правило без членове не се прави
    assert desired_rules([Point("e", "gateway", "!a", 4, 2, "common")], ["LongFast"], [], MODES) == []


def test_engine_listen_list1_list2():
    pts = [Point("e0", "gateway", "!00000001", 4, 0, "common"), Point("e1", "gateway", "!00000002", 4, 1, "common")]
    eng = _engine(desired_rules(pts, ["LongFast"], ["Sofia"], MODES))
    ev = lambda gw, ch: eng.evaluate(PolicyCtx(gateway_id=gw, channel=ch), "core", 1.0).blocked
    assert ev("!00000001", "LongFast") and ev("!00000001", "Sofia")          # слуша: нищо не влиза
    assert not ev("!00000002", "LongFast") and ev("!00000002", "Sofia")      # списък 1: само общите
    assert not ev("!00000003", "Sofia")                                      # друг гейт — не го засяга


def test_list2_block_per_point():
    pts = [Point("ex", "gateway", "!00000009", 5, 2, "common", list2_block=("Sofia", "NotInList2"))]
    rules = desired_rules(pts, ["LongFast"], ["Sofia", "Plovdiv"], MODES)
    assert [r["match"]["channels"] for r in rules] == [["Sofia"]]           # само каналите от списък 2
    eng = _engine(rules)
    assert eng.evaluate(PolicyCtx(gateway_id="!00000009", channel="Sofia"), "core", 1.0).blocked
    assert not eng.evaluate(PolicyCtx(gateway_id="!00000009", channel="Plovdiv"), "core", 1.0).blocked


def test_profile_out_rules():
    pts = [Point("b1", "remote_bridge", "br-1", 5, -1, "common"), Point("b2", "remote_bridge", "br-2", 5, -1, "friends"),
           Point("b3", "remote_bridge", "br-3", 5, -1, "own"),
           Point("g1", "gateway", "!0000000a", 4, 2, "common", air=False)]       # не е цел на изхода — няма „навън“
    rules = {r["factory_key"]: r for r in desired_rules(pts, ["LongFast"], ["Sofia"], MODES)}
    assert set(rules) == {"L5:out_common:br", "L5:out_friends:br"}
    eng = _engine(list(rules.values()))
    out = lambda b, ch: eng.evaluate(PolicyCtx(bridge_id=b, channel=ch, dst_zone=f"bridge:{b}"), "egress", 1.0).blocked
    assert not out("br-1", "LongFast") and out("br-1", "Sofia")
    assert not out("br-2", "Sofia") and out("br-2", "Secret")
    assert not out("br-3", "Secret")


def test_radio_behind_local_bridge_not_caught_by_gateway_rules():
    # радиото зад MeshControl е „гейт“ по темата (ниво 4, нов) — пакетите му идват с личния акаунт
    pts = [Point("r", "gateway", "!0000beef", 4, 0, "common")]
    eng = _engine(desired_rules(pts, ["LongFast"], [], MODES, suite_users=["nm-meshcontrol-a"]))
    ctx = lambda u: PolicyCtx(gateway_id="!0000beef", channel="Sofia", username=u)
    assert not eng.evaluate(ctx("nm-meshcontrol-a"), "core", 1.0).blocked
    assert eng.evaluate(ctx("public"), "core", 1.0).blocked
    assert eng.evaluate(ctx(None), "core", 1.0).blocked          # без потребител (не е EMQX) — хваща


def test_factory_gateway_rules_skip_suite_users():
    from app.endpoints.factory import desired_rules as fdr
    rs = fdr(4, ["!0000beef"], [], ["LongFast"], "enforce", True, [], ["nm-meshcontrol-a"])
    assert all(r["match"].get("usernames_not") == ["nm-meshcontrol-a"] for r in rs if "gateway_ids" in r["match"])


def test_long_member_lists_are_split_not_cut():
    from app.endpoints.learning import MAX_IDS, MAX_ZONES
    gws = [Point(f"g{i}", "gateway", f"!{i:08x}", 4, 0, "common") for i in range(MAX_IDS + 5)]
    brs = [Point(f"b{i}", "remote_bridge", f"br-{i}", 5, -1, "common") for i in range(MAX_ZONES + 3)]
    rules = {r["factory_key"]: r for r in desired_rules(gws + brs, ["LongFast"], [], MODES)}
    assert len(rules["L4:learn0:gw"]["match"]["gateway_ids"]) == MAX_IDS
    assert len(rules["L4:learn0.2:gw"]["match"]["gateway_ids"]) == 5
    assert len(rules["L5:out_common:br"]["match"]["dst_zones"]) == MAX_ZONES
    assert len(rules["L5:out_common.2:br"]["match"]["dst_zones"]) == 3
    from app.routes.zone_levels import _tpl
    assert _tpl("L4:learn0.2:gw") == "learn0" and _tpl("L5:out_common.2:br") == "out_common"


def test_out_profile_stops_packet_without_channel():
    eng = _engine(desired_rules([Point("b1", "remote_bridge", "br-1", 5, -1, "common")], ["LongFast"], [], MODES))
    ctx = PolicyCtx(bridge_id="br-1", channel=None, dst_zone="bridge:br-1", topic="msh/EU_868/2/map/")
    assert eng.evaluate(ctx, "egress", 1.0).blocked
    # навътре правилото за списък 1 НЕ хваща пакет без канал (той минава към останалите правила)
    eng2 = _engine(desired_rules([Point("g", "gateway", "!00000001", 4, 1, "common")], ["LongFast"], [], MODES))
    assert not eng2.evaluate(PolicyCtx(gateway_id="!00000001", channel=None), "core", 1.0).blocked


def test_new_gateway_triggers_callback_once():
    import asyncio

    from app.ingest.obs_writer import ObsWriter

    async def go():
        w = ObsWriter(object())
        seen = []
        w.on_new_gateways = lambda g: seen.append(sorted(g))

        async def nop(*_a):
            return None
        w._write = nop
        w._gw = {("!aaaa0001", "LongFast"): [1, 1.0]}
        await w.flush()
        w._gw = {("!aaaa0001", "Sofia"): [1, 2.0], ("!aaaa0002", "LongFast"): [1, 2.0]}
        await w.flush()
        w._gw = {("!aaaa0002", "LongFast"): [1, 3.0]}
        await w.flush()
        return seen
    assert asyncio.run(go()) == [["!aaaa0001"], ["!aaaa0002"]]
