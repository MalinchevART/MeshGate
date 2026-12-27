"""№25: парк на фърмуера — разпределения и подсказки."""
from app.enrich import fleet as F

HW = {43: "Heltec V3", 4: "T-Beam"}
RO = {0: "CLIENT", 2: "ROUTER", 3: "ROUTER_CLIENT"}


def row(i, fw="2.5.6.abc", hw=43, role=0, lat=None, lng=None):
    return {"node_id": f"!{i:08x}", "firmware": fw, "hw_model": hw, "role": role, "lat": lat, "lng": lng}


def test_parse():
    assert F.parse_fw("2.5.6.abcdef") == (2, 5, 6) and F.parse_fw("v2.3") == (2, 3, 0)
    assert F.parse_fw(None) is None and F.parse_fw("x") is None


def test_distribution_and_labels():
    rows = [row(1), row(2), row(3, fw="2.3.1.x", hw=4, role=2), row(4, fw=None, hw=None, role=None)]
    d = F.build(rows, HW, RO)
    assert d["total"] == 4 and d["latest"] is None or d["latest"]
    fw = {x["key"]: x["count"] for x in d["firmware"]}
    assert fw == {"2.5.6": 2, "2.3.1": 1, "?": 1}
    assert d["hardware"][0] == {"key": "43", "label": "Heltec V3", "count": 2, "share": 0.5}
    assert {x["label"] for x in d["role"]} == {"CLIENT", "ROUTER", "?"}


def test_old_firmware_hint_uses_latest_with_two_nodes():
    rows = [row(1, fw="2.7.1"), row(2, fw="2.7.1"), row(3, fw="2.4.9"), row(4, fw="2.6.0"), row(5, fw="9.9.9")]
    d = F.build(rows, HW, RO)
    assert d["latest"] == "2.7.1"                   # самотният 9.9.9 не определя „най-ново“
    old = next(x for x in d["hints"] if x["kind"] == "old_firmware")
    assert old["nodes"] == ["!00000003"] and old["latest"] == "2.7.1"      # 2.6.0 е само 1 минорна версия назад


def test_old_rule():
    assert F.is_old((2, 3, 0), (2, 5, 0)) and not F.is_old((2, 4, 0), (2, 5, 0)) and F.is_old((1, 9, 0), (2, 0, 0))
    assert not F.is_old(None, (2, 5, 0))


def test_router_in_dense_area():
    rows = [row(1, role=2, lat=42.0, lng=23.0)] + [row(10 + i, lat=42.0 + i * 0.0005, lng=23.0) for i in range(12)]
    rows.append(row(99, role=3, lat=43.5, lng=25.0))      # самотен router — ок
    d = F.build(rows, HW, RO)
    dense = next(h for h in d["hints"] if h["kind"] == "router_dense")
    assert dense["nodes"] == ["!00000001"] and dense["items"][0]["near"] == 12 and dense["items"][0]["role"] == "ROUTER"


def test_client_in_dense_area_not_flagged_and_empty():
    rows = [row(1, role=0, lat=42.0, lng=23.0)] + [row(10 + i, lat=42.0, lng=23.0) for i in range(12)]
    assert not [h for h in F.build(rows, HW, RO)["hints"] if h["kind"] == "router_dense"]
    e = F.build([], HW, RO)
    assert e["total"] == 0 and e["firmware"] == [] and e["hints"] == []


def test_unknown_firmware_hint():
    d = F.build([row(i, fw=None) for i in range(4)] + [row(9)], HW, RO)
    assert any(h["kind"] == "firmware_unknown" for h in d["hints"])
