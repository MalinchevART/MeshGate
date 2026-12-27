"""Идеи 13 и 14: гейтовете се проверяват един друг; през кой гейт да се изпрати."""
from app.measure import reach as R
from app.measure import witnesses as W

G = ["!00000001", "!00000002", "!00000003", "!00000004"]


def pkts(n=100, bad=None, gws=4, **odd):
    out = []
    for i in range(n):
        for g in G[:gws]:
            e = {"mesh_from": 7, "packet_id": i, "gateway_id": g, "hop_start": 3, "hop_limit": 2, "size": 40, "ts": i * 100.0}
            if g == bad and i % 5 == 0:
                for k, v in odd.items():
                    e[k] = e["ts"] + v if k == "ts" else v
            out.append(e)
    return out


def of(rows, g):
    return next(i for i in W.analyze_rows(rows)[0] if i["subject"] == g)


def test_rewritten_hops_point_to_one_gateway():
    rows = pkts(bad=G[2], hop_start=7)
    assert of(rows, G[2])["verdict"] == "differs" and of(rows, G[2])["why"] == ["hops"] and of(rows, G[2])["hops"] == 20
    assert all(of(rows, g)["verdict"] == "agrees" for g in (G[0], G[1], G[3]))


def test_open_upload_is_not_a_lie():
    """Невинен: качва пакета отворен → 6 байта по-малко. Друг: съвсем друг размер."""
    r = of(pkts(bad=G[1], size=34), G[1])
    assert r["verdict"] == "agrees" and r["form"] == 20 and r["size"] == 0
    assert of(pkts(bad=G[1], size=120), G[1])["why"] == ["size"]


def test_old_packets_and_no_majority():
    assert of(pkts(bad=G[0], ts=4000.0), G[0])["why"] == ["late"]
    two = [{**e, "hop_start": 5} if e["gateway_id"] in G[:2] else e for e in pkts()]     # 2 срещу 2
    assert all(i["verdict"] == "agrees" for i in W.analyze_rows(two)[0])
    assert W.analyze_rows(pkts(gws=2)) == ([], {"shared": 0, "form": 0})
    assert of(pkts(n=20, bad=G[0], hop_start=7), G[0])["verdict"] == "few"


def T(i, g):
    return {"id": i, "gateway_id": g}


def test_plan_picks_the_fewest_gateways():
    big, small = {f"n{i}" for i in range(92)}, {f"n{i}" for i in range(80, 96)}
    p = R.plan([T("a", "A"), T("b", "B")], {"A": big, "B": small})
    assert p["pick"] == ["a"] and p["pick_share"] == round(92 / 96, 3)                  # вторият добавя под 5 %
    p = R.plan([T("a", "A"), T("b", "B")], {"A": {"1", "2"}, "B": {"3", "4", "5"}})
    assert p["pick"] == ["b", "a"] and p["pick_share"] == 1.0
    assert R.plan([T("a", "A")], {})["pick"] == []


def test_best_gateway_for_a_node():
    x = lambda d, c=0.9, s=1.0: {"d": d, "c": c, "s": s, "k": 50}
    items, clear = R.for_node([("g1", x(0.3)), ("g2", x(0.9)), ("g3", x(0.1))])
    assert [i["gateway"] for i in items] == ["g2", "g1", "g3"] and clear
    assert R.for_node([("g1", x(0.8)), ("g2", x(0.9))])[1] is False
    assert R.for_node([]) == ([], False)


def test_rarely_heard_node_is_not_covered():
    rows = [{"gateway_id": "g", "mesh_from": 1, "total": 100, "direct": 5, "close": 5, "snr": 1.0},
            {"gateway_id": "g", "mesh_from": 2, "total": 100, "direct": 60, "close": 70, "snr": 1.0}]
    assert [n["n"] for n in R.per_gateway(rows)[0]["nodes"]] == ["!00000002"]
