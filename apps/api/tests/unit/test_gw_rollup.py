"""Ф3: математиката на gw_bridge_1h върху синтетични уши (чист еталон)."""
import datetime as dt

from app.ingest.gw_rollup import compute_rollup, hour_floor

T0 = dt.datetime(2026, 11, 10, 10, 0, 5, tzinfo=dt.timezone.utc)
A, B = "aaaaaaaa-0000-0000-0000-00000000000a", "bbbbbbbb-0000-0000-0000-00000000000b"


def ear(pid, gw, br, sec, copies=1, frm=1):
    return {"mesh_from": frm, "packet_id": pid, "gateway_id": gw, "bridge_id": br,
            "first_ts": T0 + dt.timedelta(seconds=sec), "copies": copies}


H = hour_floor(T0)


def test_single_ear_is_unique_first_win():
    r = compute_rollup([ear(1, "!g1", A, 0)])
    assert r == {("!g1", A, H): {"packets": 1, "unique_pkts": 1, "first_wins": 1, "dup_copies": 0}}


def test_same_gateway_two_bridges_unique_to_gateway_first_win_split():
    # G през A (по-рано) и през B: пакетът е на един гейт → unique и за двете уши,
    # един победител (A), и двете уши по 1 пакет
    r = compute_rollup([ear(1, "!g1", A, 0), ear(1, "!g1", B, 2)])
    assert r[("!g1", A, H)] == {"packets": 1, "unique_pkts": 1, "first_wins": 1, "dup_copies": 0}
    assert r[("!g1", B, H)] == {"packets": 1, "unique_pkts": 1, "first_wins": 0, "dup_copies": 0}


def test_two_gateways_not_unique_and_direct_key_is_none():
    r = compute_rollup([ear(1, "!g1", None, 3), ear(1, "!g2", A, 1)])
    assert r[("!g2", A, H)]["first_wins"] == 1 and r[("!g2", A, H)]["unique_pkts"] == 0
    assert r[("!g1", None, H)]["first_wins"] == 0 and r[("!g1", None, H)]["unique_pkts"] == 0


def test_dup_copies_is_copies_minus_one():
    r = compute_rollup([ear(1, "!g1", A, 0, copies=4), ear(2, "!g1", A, 1, copies=1),
                        ear(3, "!g1", A, 2, copies=2)])
    c = r[("!g1", A, H)]
    assert c["packets"] == 3 and c["dup_copies"] == 3 + 0 + 1


def test_tie_has_single_winner_and_sums_match():
    ears = [ear(p, g, b, 0) for p in range(1, 6) for g, b in (("!g1", A), ("!g2", B), ("!g3", None))]
    r = compute_rollup(ears)
    assert sum(c["first_wins"] for c in r.values()) == 5     # един победител на пакет
    assert sum(c["packets"] for c in r.values()) == 15


def test_packet_identity_includes_sender():
    # същото packet_id от различни податели = различни пакети
    r = compute_rollup([ear(7, "!g1", A, 0, frm=1), ear(7, "!g2", A, 1, frm=2)])
    assert r[("!g1", A, H)]["unique_pkts"] == 1 and r[("!g2", A, H)]["unique_pkts"] == 1


def test_hour_is_that_of_earliest_ear_and_emit_from_filters():
    late = ear(1, "!g1", A, 3600 - 5 + 0)  # 10:59:60 → следващия час
    first = ear(1, "!g2", B, 3000)         # 10:50:05
    r = compute_rollup([first, late])
    assert {k[2] for k in r} == {H}        # и двете в 10:00
    nxt = H + dt.timedelta(hours=1)
    assert compute_rollup([first, late], emit_from=nxt) == {}
