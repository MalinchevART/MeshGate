"""Е1ж: подредбата на нагласяемото табло в профила (sanitize_dash / sanitize_prefs)."""
import pytest

from app.prefs import effective_prefs, sanitize_dash, sanitize_pano, sanitize_prefs


def test_dash_ok_roundtrip():
    lay = {"noc": {"order": ["hero", "kpis", "heat"], "size": {"heat": "q", "kpis": "f"}, "hidden": ["zones"]}}
    assert sanitize_prefs({"dash": lay})["dash"] == lay


def test_dash_missing_parts_default_empty():
    assert sanitize_dash({"spatial": {}}) == {"spatial": {"order": [], "size": {}, "hidden": []}}


@pytest.mark.parametrize("bad", [
    [],                                                     # не е речник
    {"NOC": {}},                                            # облик с главни букви
    {"noc": {"size": {"heat": "x"}}},                       # непознат размер
    {"noc": {"order": ["a", "a"]}},                         # повторение
    {"noc": {"order": ["<script>"]}},                       # лошо име
    {"noc": {"order": [f"c{i}" for i in range(41)]}},       # над 40 карти
    {f"l{i}": {} for i in range(5)},                        # над 4 облика
])
def test_dash_rejects(bad):
    with pytest.raises(ValueError):
        sanitize_dash(bad)


def test_prefs_without_dash_untouched():
    assert "dash" not in sanitize_prefs({"language": "bg"})


def test_pano_ok_rounds():
    assert sanitize_prefs({"pano": {"core": [0.5, 0.1], "g:!a3f2c1d0": [0.123456, 1], "b:3f1e-x": [0, 0]}})["pano"] == {
        "core": [0.5, 0.1], "g:!a3f2c1d0": [0.1235, 1.0], "b:3f1e-x": [0.0, 0.0]}


def test_pano_drops_bad_keeps_good():
    """Невалидно закачане се изпуска, не проваля записа (иначе всички следващи тихо се губят)."""
    got = sanitize_pano({"g:!a0000001": [0.2, 0.3], "g:bridge:x1": [0.1, 0.1], "core": [1.2, 0.1], "c": [0.1],
                         "core2": [True, 0.1], "x:1": [0.1, 0.1], "<b>": [0, 0]})
    assert got == {"g:!a0000001": [0.2, 0.3], "g:bridge:x1": [0.1, 0.1]}


def test_pano_caps_300():
    assert len(sanitize_pano({f"b:b{i}": [0, 0] for i in range(400)})) == 300


def test_pano_not_dict():
    with pytest.raises(ValueError):
        sanitize_pano([["core", [0, 0]]])


def test_effective_prefs_has_empty_dash_and_pano():
    """Без тях клиентът пази подредбата на предишния потребител в същия браузър (localStorage)."""
    eff = effective_prefs({}, {})
    assert eff["dash"] == {} and eff["pano"] == {}
    assert effective_prefs({}, {"pano": {"core": [0.5, 0.5]}})["pano"] == {"core": [0.5, 0.5]}


def test_dash_defaults_only_known_looks():
    from pydantic import ValidationError
    from app.routes.admin import DashDefaultsIn
    assert DashDefaultsIn(look="noc").look == "noc"
    with pytest.raises(ValidationError):
        DashDefaultsIn(look="x" * 5000)


def test_motion_explain():
    assert sanitize_prefs({"motion": "calm", "explain": "expert"}) == {"motion": "calm", "explain": "expert"}
    eff = effective_prefs({}, {})
    assert eff["motion"] == "auto" and eff["explain"] == "beginner"
    assert sanitize_prefs({"motion": "auto"}) == {"motion": "auto"} and sanitize_prefs({"motion": "full"}) == {"motion": "full"}
    for bad in ({"motion": "wild"}, {"explain": "guru"}):
        with pytest.raises(ValueError):
            sanitize_prefs(bad)
