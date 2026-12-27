"""Ф0b: нормализация, качество и графемно рязане на имена."""
from app.names import (classify_name, name_bytes, normalize_name,
                       truncate_graphemes)


def test_nfc_and_strip_invisible():
    # "е" + комбиниращ бревис -> NFC; zero-width и bidi се махат
    s, dirty = normalize_name("Ка​фе‮!")
    assert s == "Кафе!" and dirty is True
    s2, d2 = normalize_name("é")
    assert s2 == "é" and d2 is False


def test_zwj_kept_only_between_emoji():
    fam = "\U0001F468‍\U0001F469‍\U0001F467"
    assert normalize_name(fam) == (fam, False)
    s, dirty = normalize_name("a‍b")
    assert s == "ab" and dirty is True


def test_empty_after_clean_is_none():
    assert normalize_name("​‎") == (None, True)
    assert normalize_name(None) == (None, False)


def test_classify_quality():
    assert classify_name("Хълм-1", "H1") == "ok"
    assert classify_name("Meshtastic a1b2", "a1b2") == "default"
    assert classify_name("meshtastic FFFF", None) == "default"
    assert classify_name("x" * 40, "ab") == "oversize"
    assert classify_name("x" * 39, "ab") == "ok"
    assert classify_name("LZ0BAN❄️🇧🇬❄️", "SWG") == "ok"   # реално име, 26 B
    assert classify_name("ok", "12345") == "suspicious"          # short > 4 B
    assert classify_name("ok", "ab", dirty=True) == "suspicious"  # bidi/zw
    assert classify_name(None, None) == "unknown"
    # кирилица е 2 B/символ: 20 букви = 40 B
    assert name_bytes("а" * 20) == 40 and classify_name("а" * 20, "ab") == "oversize"


def test_truncate_graphemes_never_splits_emoji():
    fam = "\U0001F468‍\U0001F469‍\U0001F467"   # 18 B
    assert truncate_graphemes("ab" + fam, 8) == "ab"
    assert truncate_graphemes("ab" + fam, 20) == "ab" + fam
    assert truncate_graphemes("éx", 3) == "é"
    assert truncate_graphemes(None, 4) is None


# ---------- NameResolver / показване ----------

import asyncio

from app.names import NameResolver, resolve_entry


def test_resolve_entry_fallback_order():
    full = resolve_entry("!AABB0001", {"long_name": "Хълм север", "short_name": "ХС",
                                       "name_quality": "ok", "alias": "x"})
    assert full["title"] == "x" and full["origin"] == "alias" and full["badge"] == "ХС"   # прякорът печели
    assert full["id"] == "!aabb0001" and full["alias"] == "x" and full["quality"] == "ok"
    full2 = resolve_entry("!AABB0001", {"long_name": "Хълм север", "short_name": "ХС", "name_quality": "ok"})
    assert full2["title"] == "Хълм север" and full2["origin"] == "nodeinfo" and full2["mark"] == ""
    assert resolve_entry("!a", {"short_name": "AB"})["title"] == "AB"
    assert resolve_entry("!a", {"mapreport_name": "MR"})["title"] == "MR"
    al = resolve_entry("!a", {"alias": "Дядо"})
    assert al["title"] == "Дядо" and al["badge"] == "?" or al["badge"]
    unk = resolve_entry("!ab12", None)
    # не е възел-ID (8 hex) -> няма какво да се измисля; старите ключове са непроменени
    assert {k: unk[k] for k in ("id", "badge", "title", "quality", "alias", "long_name",
                                "short_name", "heuristic")} == {
        "id": "!ab12", "badge": "?", "title": "!ab12", "quality": "unknown",
        "alias": None, "long_name": None, "short_name": None, "heuristic": False}


def test_default_name_gets_question_badge_and_heuristic_flag():
    d = resolve_entry("!a1b2c3d4", {"long_name": "Meshtastic c3d4", "short_name": "c3d4",
                                    "name_quality": "default"})
    assert d["badge"] == "?" and d["heuristic"] is True
    assert d["raw_title"] == "Meshtastic c3d4"           # фабричното име е „няма име“ -> временно
    assert d["origin"] == "unnamed" and d["temporary"] is False and d["title"] == "!a1b2c3d4"


def test_badge_truncated_by_graphemes():
    r = resolve_entry("!a", {"long_name": "L", "short_name": "ab\U0001F468‍\U0001F469",
                             "name_quality": "suspicious"})
    assert r["badge"] == "ab"


class _Pool:
    def __init__(self):
        self.calls = 0

    async def fetch(self, *_a):
        self.calls += 1
        return [{"node_id": "!aa", "long_name": "Лонг", "short_name": "Ш",
                 "alias": None, "name_quality": "ok", "mapreport_name": None}]


def test_resolver_caches_and_invalidates():
    async def go():
        p = _Pool()
        r = NameResolver(p)
        assert (await r.info("!AA"))["title"] == "Лонг"
        await r.info("!aa")
        assert p.calls == 1
        assert await r.display("!aa") == "Лонг (Ш)"
        r.invalidate()
        await r.info("!aa")
        assert p.calls == 2
        assert await r.display("!zz") == "!zz"
    asyncio.run(go())


def test_render_message_name_placeholders():
    from app.notify.engine import render_message

    nm = {"title": "Хълм север", "long_name": "Хълм север", "short_name": "ХС"}
    out = render_message("t", {"node": "!aa"}, "local",
                         template="{name}|{long_name}|{short_name}|{node}", names=nm)
    assert out == "Хълм север|Хълм север|ХС|!aa"
    bare = render_message("t", {"node": "!aa"}, "local",
                          template="{name}|{long_name}|{short_name}")
    assert bare == "!aa|—|—"
    assert "Хълм север (!aa)" in render_message("t", {"node": "!aa", "text": "x"}, "local", names=nm)


# ---- умни етикети (names-ui) ----
import datetime as _dt

NID = "!a1b23d5a"


def test_label_priority_chain():
    r = {"long_name": "Лонг", "short_name": "Л", "name_quality": "ok", "mapreport_name": "МР",
         "alias": "Прякор", "old_name": "Старо", "old_at": None, "external_name": "Нет",
         "hw_model": 4, "role": 2}
    o = lambda **kw: resolve_entry(NID, {**r, **kw}, gateway="Витоша")["origin"]
    assert o() == "alias"
    assert o(alias=None) == "nodeinfo"
    assert o(alias=None, long_name=None, short_name=None) == "mapreport"
    assert o(alias=None, long_name=None, short_name=None, mapreport_name=None) == "old"
    assert o(alias=None, long_name=None, short_name=None, mapreport_name=None, old_name=None) == "external"
    assert o(alias=None, long_name=None, short_name=None, mapreport_name=None, old_name=None,
             external_name=None) == "unnamed"
    assert o(alias=None, long_name=None, short_name=None, mapreport_name=None, old_name=None,
             external_name=None, hw_model=None, role=None) == "unnamed"


def test_marks_and_old_note():
    now = _dt.datetime(2026, 11, 15, tzinfo=_dt.timezone.utc)
    e = resolve_entry(NID, {"old_name": "Хълм", "old_at": now - _dt.timedelta(days=40)}, now=now)
    assert e["origin"] == "old" and e["mark"] == "🕓" and e["old_days"] == 40 and e["note"] == "от преди 40 дни"
    assert resolve_entry(NID, {"old_name": "Hill", "old_at": now - _dt.timedelta(days=2)},
                         lang="en", now=now)["note"] == "from 2 days ago"
    assert resolve_entry(NID, {"alias": "A"})["mark"] == "✎"
    assert resolve_entry(NID, {"mapreport_name": "M"})["mark"] == "≈"
    assert resolve_entry(NID, {"external_name": "E"})["mark"] == "🌐"


def test_enriched_response_keeps_old_keys():
    e = resolve_entry(NID, {"long_name": "Л", "short_name": "Ш", "name_quality": "ok"})
    for k in ("id", "badge", "title", "quality", "alias", "long_name", "short_name", "heuristic"):
        assert k in e


