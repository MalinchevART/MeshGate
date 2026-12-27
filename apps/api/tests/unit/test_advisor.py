"""№11: съветникът — правила върху изкуствено подготвени данни (без БД)."""
from app.analytics.advisor import build_advice

BID = "0b5a7c1e-1111-2222-3333-444455556666"


def gw(pk, u, first=0, dup=0, trust="observed"):
    return {"packets": pk, "unique_pkts": u, "first_wins": first, "dup_copies": dup, "trust": trust}


DATA = {
    "period_h": 24,
    "gateways": {
        "!aaaa0001": gw(400, 0, first=20, dup=900),            # само дубликати
        "!aaaa0002": gw(300, 15, first=40),                    # оценка 12, 5% уникално
        "!aaaa0003": gw(200, 4, first=5),                      # оценка 20
        "!aaaa0004": gw(150, 6, first=8),                      # оценка 25
        "!aaaa0005": gw(500, 300, first=400),                  # добър
        "!aaaa0006": gw(900, 0, trust="trusted"),              # собствен — не се предлага
        "!aaaa0007": gw(20, 0),                                # твърде малко данни
    },
    "scores": {"!aaaa0001": {"score": 8, "packets": 400}, "!aaaa0002": {"score": 12, "packets": 300},
               "!aaaa0003": {"score": 20, "packets": 200}, "!aaaa0004": {"score": 25, "packets": 150},
               "!aaaa0005": {"score": 90, "packets": 500}, "!aaaa0006": {"score": 5, "packets": 900}},
    "guards": [{"bridge_id": BID, "bridge": "Публичен", "guard": "region", "would": 120, "passed": 880, "blocked": 0},
               {"bridge_id": BID, "bridge": "Публичен", "guard": "stale", "would": 10, "passed": 990, "blocked": 0}],
}
NAMES = {"!aaaa0001": "Хълма", "!aaaa0002": "Селото"}


def by_kind(adv):
    out = {}
    for a in adv:
        out.setdefault(a["kind"], []).append(a)
    return out


def test_advisor_finds_the_prepared_problems():
    k = by_kind(build_advice(DATA, NAMES))
    assert [a["subject"]["id"] for a in k["dup_only"]] == ["!aaaa0001"]
    assert {a["subject"]["id"] for a in k["low_score"]} == {"!aaaa0002", "!aaaa0003", "!aaaa0004"}
    assert len(k["weak_group"]) == 1 and k["weak_group"][0]["action"]["context"] == {"gw_score_lt": 30}
    assert [a["action"]["guard"] for a in k["guard_monitor"]] == ["region"]       # „stale“ е под прага


def test_low_score_not_duplicated_with_dup_only_and_skips_trusted_and_good():
    k = by_kind(build_advice(DATA, NAMES))
    ids = {a["subject"]["id"] for a in k["low_score"]}
    assert "!aaaa0001" not in ids                       # вече има „само дубликати“
    assert not ids & {"!aaaa0005", "!aaaa0006", "!aaaa0007"}
    assert "!aaaa0002" in ids                           # 5% уникално при оценка 12


def test_every_advice_has_two_languages_evidence_and_action():
    for a in build_advice(DATA, NAMES):
        for f in ("title", "body", "why"):
            assert a[f]["bg"] and a[f]["en"], (a["key"], f)
        assert a["evidence"]["period_h"] == 24 and a["evidence"]["numbers"]
        assert a["action"]["type"] in ("filter", "guard_mode")
        assert a["key"].startswith(a["kind"])


def test_names_replace_ids_in_texts():
    k = by_kind(build_advice(DATA, NAMES))
    t = k["dup_only"][0]["title"]
    assert "Хълма" in t["bg"] and "Хълма" in t["en"]
    assert "!aaaa0001" not in t["bg"] + t["en"]


def test_guard_action_is_a_proposal_not_a_change():
    g = by_kind(build_advice(DATA, NAMES))["guard_monitor"][0]
    assert g["action"] == {"type": "guard_mode", "bridge_id": BID, "guard": "region", "mode": "enforce"}
    assert g["evidence"]["numbers"]["would_block"] == 120


def test_quiet_network_gives_no_advice():
    quiet = {"period_h": 24, "gateways": {"!bbbb0001": gw(500, 300, first=400)},
             "scores": {"!bbbb0001": {"score": 90, "packets": 500}}, "guards": []}
    assert build_advice(quiet, {}) == []
