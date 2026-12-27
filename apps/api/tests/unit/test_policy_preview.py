"""Ф4: математиката на preview — SQL условието е точно огледало на MeshMatch.matches."""

from app.policy.match import parse_match
from app.policy.preview import _hit_sql


def test_empty_match_is_true():
    args: list = []
    sql, ign = _hit_sql(parse_match({}), args)
    assert sql == "true" and args == [] and ign == []


def test_all_fields_become_parameters_in_order():
    args: list = []
    sql, ign = _hit_sql(parse_match({
        "bridge_ids": ["b1", "direct"], "gateway_ids": ["!AA"], "channels": ["X"],
        "portnums": ["TEXT_MESSAGE_APP"], "from_nodes": ["!00000010"],
        "min_hops": 1, "max_hops": 2, "size_gt": 10, "source_kind": "bridge",
        "to": "broadcast", "topics": ["msh/#"]}), args)
    assert args == [["b1", "direct"], ["!aa"], ["X"], [1], [16], 1, 2, 10]
    assert sql.count("$") == 8 and "bridge_id IS NOT NULL" in sql
    assert ign == ["to", "topics"]          # не са в packet_obs → честно изброени
    assert "hop_start > 0" in sql           # hop_start=0 е „неизвестно"


def test_source_kind_variants():
    for kind, frag in (("direct", "bridge_id IS NULL"), ("bridge", "bridge_id IS NOT NULL"), ("iot", "false")):
        sql, _ = _hit_sql(parse_match({"source_kind": kind}), [])
        assert sql == frag
