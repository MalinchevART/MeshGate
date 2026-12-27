"""Ф11/2: безопасен шаблонен рендер — примери и property-style проверки
(кирилица, емоджи; без hypothesis — детерминиран генератор)."""
import random

import pytest

from app.automation.template import PART_BYTES, VAR_NAMES, parts_estimate, render, tokens, utf8_len

V = {"long_name": "Хълм 🏔️ База", "short_name": "ХЛМ", "battery": 19.0, "voltage": 3.71234,
     "snr": 5.25, "empty": None, "ts": 1_700_000_000, "text": "Здравей, свят! 👋"}


def r(t, v=V, **kw):
    return render(t, v, **kw)


def test_basic_and_literal_unknown():
    assert r("{short_name}: {text}").text == "ХЛМ: Здравей, свят! 👋"
    out = r("a {nope} b {long_name|nofilter} c")
    assert out.text == "a {nope} b {long_name|nofilter} c"
    assert out.unknown == ["{nope}", "{long_name|nofilter}"]


def test_empty_values_and_default():
    assert r("{empty}").text == "—"
    assert r("{empty|default:няма}").text == "няма"
    assert r("{battery|default:x}").text == "19"


def test_filters():
    assert r("{short_name|lower}").text == "хлм"
    assert r("{long_name|upper}").text == "ХЪЛМ 🏔️ БАЗА"
    assert r("{voltage|round:2}").text == "3.71"
    assert r("{battery|round}%").text == "19%"
    assert r("{snr|round:1}").text == "5.2" or r("{snr|round:1}").text == "5.3"
    assert r("{text|trunc:5}").text == "Здрав…"
    assert r("{text|trunc:50}").text == V["text"]
    assert r("{short_name|bytes}").text == "6"          # 3 кирилски × 2 B
    assert r("{short_name|bytes:3}").text == "Х"        # не насред буква
    assert r("{ts|ago}", now=1_700_000_000 + 125 * 60).text == "преди 2 ч"
    assert r("{ts|ago}", now=1_700_000_010).text == "току-що"


def test_chain_and_dotted_keys():
    assert render("{param.x|upper|trunc:2}", {"param.x": "abcdef"}).text == "AB…"


def test_bytes_and_parts():
    out = render("{text}", {"text": "я" * 150})
    assert out.bytes == 300 and out.parts == 2
    assert parts_estimate(0) == 0 and parts_estimate(200) == 1 and parts_estimate(201) == 2


def test_tokens_and_varnames():
    assert tokens("{a} x {b|upper:1}") == ["{a}", "{b|upper:1}"]
    for need in ("long_name", "short_name", "name", "maps_url", "param", "chat_user"):
        assert need == "param" or need in VAR_NAMES


ALPHABET = list("абвгдежзийклмнопрстуфхцчшщъьюяАБВ abc XYZ 019 .,:!?-") + ["🏔️", "👋", "🇧🇬", "👨‍👩‍👧", "é", "́", "{", "}", "|"]


def _rand_text(rng, n):
    return "".join(rng.choice(ALPHABET) for _ in range(n))


@pytest.mark.parametrize("seed", range(40))
def test_property_never_raises_and_byte_accounting(seed):
    rng = random.Random(seed)
    names = ["a", "b", "c.d"]
    vars_ = {k: rng.choice([None, "", _rand_text(rng, rng.randint(0, 30)), rng.random() * 100, rng.randint(-5, 500)])
             for k in names}
    tpl = ""
    for _ in range(rng.randint(1, 8)):
        pick = rng.random()
        if pick < 0.4:
            tpl += _rand_text(rng, rng.randint(0, 10))
        else:
            f = rng.choice(["", "|upper", "|lower", "|round:1", "|trunc:3", "|bytes:5", "|bytes", "|default:х", "|ago", "|zzz"])
            tpl += "{" + rng.choice(names + ["zz"]) + f + "}"
    out = render(tpl, vars_)
    assert out.bytes == len(out.text.encode("utf-8"))
    out.text.encode("utf-8")  # валиден UTF-8 (няма суррогати)
    assert out.parts == parts_estimate(out.bytes)


@pytest.mark.parametrize("seed", range(40))
def test_property_bytes_filter_bound_and_prefix(seed):
    rng = random.Random(1000 + seed)
    s = _rand_text(rng, rng.randint(0, 60)).replace("{", "(").replace("}", ")").replace("|", "/")
    for n in (0, 1, 2, 3, 5, 8, 13, 40):
        out = render("{v|bytes:%d}" % n, {"v": s}).text
        assert len(out.encode("utf-8")) <= max(n, 1) or out == "—"
        assert s.startswith(out) or out == "—"


def test_text_without_braces_unchanged():
    t = "Само текст 🏔️ без токени — {не токен}"
    assert render(t, {}).text == t


def test_hostile_template_is_inert():
    out = render("{__class__} {a.__class__} {a|upper:{b}} {{a}}", {"a": "x"})
    assert "{__class__}" in out.text and "x" in out.text


def test_render_collapses_duplicate_id_for_unnamed_node():
    """QA 16.11: „{name} ({node_id})“ при безименен възел = „!4627815f (!4627815f)“."""
    out = render("🆕 Нов възел: {name} ({node_id}) през {gateway_name}",
                 {"name": "!4627815f", "node_id": "!4627815f", "gateway_name": "!4e56b5cd"}).text
    assert out == "🆕 Нов възел: !4627815f през !4e56b5cd"
    named = render("{name} ({node_id})", {"name": "Витоша", "node_id": "!4627815f"}).text
    assert named == "Витоша (!4627815f)"
