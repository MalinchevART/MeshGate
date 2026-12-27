"""Идея 11: кой кого заглушава — и общо натоварен ефир, който прилича на заглушаване."""
import random

from app.measure import collisions as C

V, W = "!00000001", "!00000002"
A = [0xA0000001 + i for i in range(4)]
B = 0xB0000001


def net(jam=0.0, busy=0.0, n=600, clock=0.0, jitter=0.0, seed=2):
    """jam: шанс В да изпусне пакет едновременно с Б; busy: шанс да изпусне какъвто и да е пакет."""
    rnd, out, pid = random.Random(seed), [], 0

    def put(frm, t, v_hears):
        nonlocal pid
        pid += 1
        for g in (V, W, "!00000003"):
            if g == V and not v_hears:
                continue
            out.append({"mesh_from": frm, "packet_id": pid, "gateway_id": g, "direct": True,
                        "rx": float(int(t)) + (clock if g == V else 0.0) + (rnd.uniform(-jitter, jitter) if jitter else 0.0)})

    for i in range(n):
        t0 = 1_000_000.0 + i * 900
        a = A[i % 4]
        near = i % 10 == 0
        put(B, t0, True)
        put(a, t0 + (0 if near else 40), not (rnd.random() < (jam if near else 0.0) or rnd.random() < busy))
    return out


def test_jamming_pair_is_found():
    items, meta = C.analyze_rows(net(jam=0.7, busy=0.05))
    assert meta["time_ok"] and meta["spread_s"] == 0
    it = next(i for i in items if i["node"] == f"!{B:08x}")
    assert it["gateway"] == V and it["loss_near"] > 0.5 and it["loss_usual"] < 0.12 and it["level"] == "likely"
    assert it["victims"] and all(v["node"] != f"!{B:08x}" for v in it["victims"])


def test_generally_busy_air_blames_nobody():
    items, meta = C.analyze_rows(net(jam=0.0, busy=0.4))
    assert items == [] and meta["pairs_checked"] > 0


def test_wrong_clock_is_corrected():
    items, meta = C.analyze_rows(net(jam=0.7, clock=3600.0))
    assert meta["time_ok"] and any(i["node"] == f"!{B:08x}" for i in items)


def test_scattered_clocks_give_no_answer():
    items, meta = C.analyze_rows(net(jam=0.7, jitter=20.0))
    assert items == [] and meta["time_ok"] is False


def test_too_few_coincidences():
    items, meta = C.analyze_rows(net(jam=0.9, n=100))          # 10 съвпадения
    assert items == [] and meta["pairs_few"] > 0
