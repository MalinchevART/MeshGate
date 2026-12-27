"""Авто-предложенията за точките: всяко правило се пали точно когато трябва и само предлага."""
import datetime as dt

from app.analytics.point_advice import build_point_advice

NOW = dt.datetime(2026, 11, 19, 20, 0, tzinfo=dt.timezone.utc)
H = dt.timedelta(hours=1)


def pt(**kw):
    base = {"id": "e1", "kind": "gateway", "ref_id": "!a1b2c3d4", "name": "Покрив", "trust_level": 4,
            "trust_default": 4, "custom": False, "account": "common", "created_at": NOW - 1 * H, "born": NOW - 30 * 24 * H,
            "first_seen": NOW - 30 * 24 * H, "last_heard": NOW - 0.1 * H, "quarantine": "exempt"}
    base.update(kw)
    return base


def kinds(points, gws=None):
    return sorted(a["kind"] for a in build_point_advice(points, gws or {}, NOW))


def test_new_point_only_when_untrusted_and_fresh():
    assert kinds([pt(born=NOW - 2 * H)]) == ["pt_new"]
    assert kinds([pt(born=NOW - 30 * H)]) == []          # редът в endpoints е нов, но гейтът е стар
    assert kinds([pt(born=NOW - 2 * H, trust_level=1, account="own")]) == []
    assert kinds([pt(born=NOW - 2 * H, custom=True)]) == []


def test_many_new_points_grouped():
    many = [pt(id=f"e{i}", ref_id=f"!0000000{i}", born=NOW - 2 * H) for i in range(8)]
    assert kinds(many) == ["pt_new_many"]
    assert kinds(many[:5]) == ["pt_new"] * 5


def test_trust_without_account():
    a = build_point_advice([pt(trust_level=1, custom=True)], {}, NOW)
    assert [x["kind"] for x in a] == ["pt_trust_no_account"]
    assert a[0]["action"] == {"type": "endpoint_reset", "endpoint_id": "e1", "to": "/points/e1"}
    assert a[0]["severity"] == "warn"
    assert kinds([pt(trust_level=1, custom=True, account="own")]) == []
    assert kinds([pt(kind="remote_bridge", ref_id="b1", trust_level=3, custom=True)]) == ["pt_trust_no_account"]
    assert kinds([pt(kind="remote_bridge", ref_id="b1", trust_level=4, custom=True)]) == []   # DMZ — без възражение
    assert kinds([pt(trust_level=2, custom=False)]) == []          # само ръчно сменено


def test_silent_trusted():
    assert kinds([pt(trust_level=1, account="own", last_heard=NOW - 30 * H)]) == ["pt_silent_trusted"]
    assert kinds([pt(trust_level=1, account="own", last_heard=NOW - 2 * H)]) == []
    assert kinds([pt(trust_level=4, last_heard=NOW - 30 * H)]) == []


def test_trust_candidate():
    good = {"!a1b2c3d4": {"packets": 500, "unique_pkts": 150}}
    assert kinds([pt()], good) == ["pt_trust_candidate"]
    assert kinds([pt()], {"!a1b2c3d4": {"packets": 500, "unique_pkts": 20}}) == []      # малко уникални
    assert kinds([pt()], {"!a1b2c3d4": {"packets": 50, "unique_pkts": 40}}) == []       # малко пакети
    assert kinds([pt(first_seen=NOW - 3 * 24 * H)], good) == []                          # под седмица
    assert kinds([pt(quarantine="active")], good) == []
    assert kinds([pt(last_heard=NOW - 5 * H)], good) == []
    a = build_point_advice([pt()], good, NOW)[0]
    assert a["action"] == {"type": "navigate", "to": "/gateways/!a1b2c3d4#gw-mode"}  # котвата отваря „Режим на гейта“ (т.1 Е1)
    assert a["title"]["bg"] and a["title"]["en"] and a["why"]["bg"] and a["why"]["en"]
