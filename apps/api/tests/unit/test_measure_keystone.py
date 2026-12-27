"""Идея 12: какво губиш, ако възел падне — и невинните случаи, които приличат на загуба."""
from app.measure import keystone as K
from app.measure.relays import last_byte

X, S, D, P = 0xA1000058, 0xB0000001, 0xB0000002, 0xB0000003
G1, G2 = "!00000001", "!00000002"
H0 = 480_000
DOWN = {50, 51, 52, 120, 121, 122, 123, 200, 201, 202, 270, 271, 272}


def row(h, g, frm, relay=None, hops=0, own=False):
    return {"h": H0 + h, "gateway_id": g, "mesh_from": frm, "relay_node": last_byte(relay) if relay else None,
            "own": own, "n": 1, "hops": hops}


def net(down=DOWN, gw_down=(), s_down=None, s_via=True, hours=336):
    out = []
    for h in range(hours):
        for g in (G1, G2):
            if h not in gw_down:
                out.append(row(h, g, int(g[1:], 16), own=True))
                out += [row(h, g, D)] * 1                                   # чува се пряко, не зависи от X
        if h in gw_down:
            out.append(row(h, "!00000009", 0xD0000009))                      # системата слуша другаде
            out.append(row(h, "!00000009", 0xD000000A))
            continue
        if h not in down:
            out.append(row(h, G1, X))
        if h not in (down if s_down is None else s_down):
            out.append(row(h, G1, S, relay=X if s_via else None, hops=1 if s_via else 0))
        out.append(row(h, G1, P, relay=X, hops=1) if h not in down else row(h, G2, P, relay=None, hops=3))
    return out


def one(rows):
    return next(i for i in K.analyze_rows(rows, {X: 2})[0] if i["subject"] == "!a1000058")


def test_lost_and_longer_path():
    x = one(net())
    assert x["episodes"] == 4 and x["verdict"] == "key"
    assert [i["node"] for i in x["lost"]] == ["!b0000001"] and x["lost"][0]["lost"] == 4
    assert [(i["node"], i["hops"]) for i in x["longer"]] == [("!b0000003", 2.0)]


def test_fallen_gateway_is_not_a_fallen_node():
    """Невинен: гейтовете са били спрени — X и S изчезват заедно, но X не е причината."""
    x = one(net(down=set(), gw_down=DOWN, s_down=set()))
    assert x["verdict"] == "few" and x["episodes"] == 0


def test_node_that_never_passes_through_x_is_only_together():
    x = one(net(s_via=False))
    assert x["together"] == 1 and "!b0000001" not in [i["node"] for i in x["lost"]]


def test_node_still_heard_is_not_lost():
    assert not one(net(s_down=set()))["lost"]


def test_two_silences_are_not_enough():
    assert one(net(down={50, 51, 52, 200, 201, 202}))["verdict"] == "few"


def test_rare_talker_silence_is_its_normal_rhythm():
    hours = list(range(100))
    assert K.silences(list(range(0, 100, 4)), hours) == []
    assert K.silences([0, 1, 2, 3, 9, 10, 11], hours) == [[4, 5, 6, 7, 8]]


def test_tail_prob():
    assert abs(K.tail_prob([0.5, 0.5], 0) - 0.25) < 1e-9 and abs(K.tail_prob([0.5, 0.5], 1) - 0.75) < 1e-9
