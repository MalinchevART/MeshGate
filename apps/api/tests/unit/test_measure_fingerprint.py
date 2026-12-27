"""Идея 5: подправен възел — и четирите невинни случая, които приличат на него."""
import random

from app.measure import fingerprint as F

GW = ["!00000001", "!00000002", "!00000003", "!00000004"]
HOME, AWAY = (5, -3, -10, 0), (-9, 6, 2, -12)
X = 0xB0000001


def build(place, n=120, noise=1.5, seed=1, node=X, off=lambda i, g: 0.0):
    rnd, out = random.Random(seed), []
    for i in range(n):
        common = rnd.uniform(-2, 2)                    # мощност / време: еднакво за всички уши
        for g, snr in zip(GW, place(i)):
            if snr is not None:
                out.append({"mesh_from": node, "packet_id": i + 1, "gateway_id": g, "ts": i * 5000.0,
                            "snr": snr + common + rnd.gauss(0, noise) + off(i, g)})
    return out


def one(rows, node=X):
    return next(i for i in F.analyze_rows(rows) if i["subject"] == f"!{node:08x}")


def test_two_places_alternating_is_suspected():
    r = one(build(lambda i: AWAY if i % 6 == 5 else HOME))
    assert (r["verdict"], r["odd"], r["level"]) == ("two", 20, "likely")
    assert not [k for k in r if "gateway" in k and k != "gateways"]      # никакви гейтове → никакво място


def test_ordinary_noise_is_the_same_node():
    r = one(build(lambda i: HOME, noise=2.5))
    assert r["verdict"] == "same" and r["odd"] < F.MIN_ODD


def test_moved_node_is_not_fake():
    assert one(build(lambda i: HOME if i < 80 else AWAY))["verdict"] == "moved"


def test_mobile_node_gets_no_verdict():
    rnd = random.Random(3)
    assert one(build(lambda i: [rnd.uniform(-18, 8) for _ in GW]))["verdict"] == "mobile"


def test_deafened_gateway_is_not_the_nodes_fault():
    """Гейт 1 губи 20 dB през ден — за всички податели."""
    rows = []
    for k in range(5):
        rows += build(lambda i: HOME, node=X + k, seed=k, off=lambda i, g: -20.0 if g == GW[0] and int(i * 5000 // 86400) % 2 else 0.0)
    assert one(rows)["verdict"] == "same"


def test_heard_only_where_it_is_never_heard():
    far = [("!00000009", 5.0), ("!0000000a", 2.0)]
    rows = build(lambda i: HOME)
    for i in range(8):
        rows += [{"mesh_from": X, "packet_id": 9000 + i, "gateway_id": g, "snr": s, "ts": 40_000.0 + i * 60_000} for g, s in far]
    assert one(rows)["verdict"] == "two"
    # същите пакети, но обичайните гейтове са били спрени → не се брои
    cut = [r for r in rows if r["packet_id"] >= 9000 or not any(abs(r["ts"] - 40_000 - k * 60_000) < 4000 for k in range(8))]
    assert one(cut)["verdict"] == "same"


def test_two_gateways_are_too_few():
    assert one(build(lambda i: (5, -3, None, None)))["verdict"] == "few"
