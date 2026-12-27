"""№10: оценка на гейт/мост — чисти функции + правило с gw_score (без БД)."""
from app.gw_analytics import SCORE_MIN_PACKETS, WEIGHTS, score_parts, score_total, score_view
from app.policy.engine import DENY, PASS, PolicyEngine, Rule
from app.policy.match import PolicyCtx, parse_match
from app.policy.runtime import PolicyRuntime


def _score(**kw):
    st = {"packets": 100, "unique_pkts": 30, "first_wins": 60, "dup_copies": 0,
          "latency_p50_ms": 0.0, "anomalies": 0}
    st.update(kw)
    parts = score_parts(st)
    return score_total(parts, st["packets"]), parts


def test_good_gateway_scores_high_and_parts_sum_up():
    sc, parts = _score()
    assert sc == 100
    assert {p["key"] for p in parts} == set(WEIGHTS)
    assert round(sum(p["contrib"] for p in parts)) == sc      # разбивката се събира в оценката


def test_bad_gateway_only_duplicates_scores_low():
    sc, _ = _score(unique_pkts=1, first_wins=2, dup_copies=300, latency_p50_ms=1800.0)
    assert sc is not None and sc < 30


def test_anomaly_penalty_and_missing_latency_renormalizes():
    sc0, _ = _score(latency_p50_ms=None)
    sc1, parts = _score(latency_p50_ms=None, anomalies=2)
    assert sc0 == 100 and sc1 < sc0
    lat = next(p for p in parts if p["key"] == "latency")
    assert lat["score"] is None and "contrib" not in lat


def test_too_few_packets_gives_no_score():
    parts = score_parts({"packets": SCORE_MIN_PACKETS - 1, "unique_pkts": 1, "first_wins": 1,
                         "dup_copies": 0})
    assert score_total(parts, SCORE_MIN_PACKETS - 1) is None
    assert score_view(None) == {"score": None, "score_info": None}


def _ctx(score):
    return PolicyCtx(gateway_id="!aaaa0001", gw_score=score, now=1000.0)


def test_match_gw_score_lt_gt():
    lt = parse_match({"gw_score_lt": 30})
    assert lt.matches(_ctx(10)) and not lt.matches(_ctx(30)) and not lt.matches(_ctx(80))
    assert not lt.matches(_ctx(None))          # без оценка не пресяваме
    gt = parse_match({"gw_score_gt": 70})
    assert gt.matches(_ctx(71)) and not gt.matches(_ctx(70))
    assert not lt.is_empty()


def test_rule_with_gw_score_denies_through_engine():
    eng = PolicyEngine()
    eng.update([Rule(id="r", name="r", stage="core", action="deny",
                     match=parse_match({"gw_score_lt": 30}))])
    assert eng.evaluate(_ctx(12), "core", 1000.0).verdict == DENY
    assert eng.evaluate(_ctx(90), "core", 1000.0).verdict == PASS


def test_runtime_fills_ctx_score_from_cache():
    rt = PolicyRuntime(pool=None)
    rt.engine.update([Rule(id="r", name="r", stage="core", action="deny",
                           match=parse_match({"gw_score_lt": 30}))])
    rt.rules = [Rule(id="r", name="r", stage="core", action="deny",
                     match=parse_match({"gw_score_lt": 30}))]
    rt.gw_scores = {"!aaaa0001": 12}
    c = PolicyCtx(gateway_id="!AAAA0001")
    assert rt.apply(c, "core").blocked and c.gw_score == 12
    rt.gw_scores = {"!aaaa0001": 80}
    assert not rt.apply(PolicyCtx(gateway_id="!aaaa0001"), "core").blocked


def test_filter_context_with_gw_score_builds_valid_match():
    from app.routes.filters import ContextIn, _ctx_to_match
    m, stage = _ctx_to_match(ContextIn(gw_score_lt=30))
    assert m == {"gw_score_lt": 30} and stage == "core"
    assert parse_match(m).gw_score_lt == 30
