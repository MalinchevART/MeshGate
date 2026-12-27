"""Идея 6: кой рутер пречи — виновният се хваща, невинният, който прилича на него, не."""
import itertools

from app.measure import roles as R
from app.measure.relays import Resolver, last_byte

X, Y = 0xA1000058, 0xA2000064               # X = рутерът под съмнение, Y = друг ретранслатор
SRC = [0xB0000001 + i for i in range(6)]
GW = [f"!0000000{i}" for i in range(1, 5)]
DAY = 86400.0
_pid = itertools.count(1)


def pkt(src, ears, t):
    """ears: (гейт, ретранслатор | None, скокове)"""
    pid = next(_pid)
    return [{"mesh_from": src, "packet_id": pid, "gateway_id": g, "relay_node": last_byte(r) if r else None, "hops": h, "ts": t}
            for g, r, h in ears]


def base():
    out = []                                 # X и Y се чуват пряко от гейтовете → байтът има име
    for g in GW:
        out += pkt(X, [(g, None, 0)], 0.0) + pkt(Y, [(g, None, 0)], 0.0)
    return out


def traffic(with_x, without_x, n=15):
    out = base()
    for s in SRC:
        for i in range(n):
            out += pkt(s, with_x, i * DAY / 4) + pkt(s, without_x, i * DAY / 4)
    return out


def of(items, subj):
    return next(i for i in items if i["subject"] == subj)


def test_bad_router_is_caught():
    it = R.judge(traffic([(GW[0], X, 2)], [(g, Y, 1) for g in GW[:3]], n=20), {X: 2, Y: 0})
    x = of(it, "!a1000058")
    assert (x["verdict"], x["level"]) == ("hurts", "sure")
    assert x["reach_with"] == 1.0 and x["reach_without"] == 3.0 and x["share"] == 0.5 and x["extra_hops"] == 1.0
    assert it[0]["subject"] == "!a1000058"


def test_busy_but_good_router_is_not_accused():
    """Невинен: носи същия голям дял, но с него пакетът стига по-далеч."""
    x = of(R.judge(traffic([(g, X, 1) for g in GW[:4]], [(GW[0], Y, 1)]), {X: 2}), "!a1000058")
    assert x["share"] == 0.5 and x["verdict"] == "helps"


def test_same_reach_is_neutral():
    e = [(g, X, 1) for g in GW[:2]], [(g, Y, 1) for g in GW[:2]]
    assert of(R.judge(traffic(*e), {X: 2}), "!a1000058")["verdict"] == "neutral"


def test_few_packets_or_short_time_accuse_nobody():
    bad = [(GW[0], X, 2)], [(g, Y, 1) for g in GW[:3]]
    assert of(R.judge(traffic(*bad, n=6), {X: 2}), "!a1000058")["verdict"] == "few"      # 36 пакета
    ears = [{**e, "ts": e["ts"] / 1000} for e in traffic(*bad)]
    assert of(R.judge(ears, {X: 2}), "!a1000058")["verdict"] == "few"                     # под 24 ч


def test_ambiguous_byte_names_nobody():
    twin = 0xC3000058                         # същият последен байт, чут пряко от същия гейт
    ears = traffic([(GW[0], X, 2)], [(g, Y, 1) for g in GW[:3]]) + pkt(twin, [(GW[0], None, 0)], 0.0)
    it = R.judge(ears, {X: 0, twin: 2})
    x = of(it, "byte:58")
    assert x["level"] == "suspect" and x["candidates"] == ["!c3000058", "!a1000058"]      # рутерът отпред
    assert not [i for i in it if i["subject"] == "!a1000058"]
    # CLIENT_MUTE не препредава → остава един и името е ясно
    assert of(R.judge(ears, {X: 0, twin: 1}), "!a1000058")["verdict"] == "hurts"


def test_direct_neighbour_wins_over_far_namesake_and_zero_byte():
    r = Resolver([("g", 0x11000058)], [0x11000058, 0x22000058], {})
    assert r.subject("g", 0x58) == "!11000058" and r.subject("far", 0x58) == "byte:58"
    assert last_byte(0x12345600) == 0xFF
