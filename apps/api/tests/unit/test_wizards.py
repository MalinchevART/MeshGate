"""№13: логика на съветниците — текуща стъпка и „първи пакет“."""
import pytest

from app import wizards as W


def test_all_kinds_have_steps():
    assert set(W.KINDS) == set(W.STEPS) == {"gateway", "bridge", "ha", "n8n", "telegram"}
    assert all(3 <= len(v) <= 4 for v in W.STEPS.values())


def test_current_is_first_undone():
    r = W.evaluate("gateway", {"broker": True})
    assert [s["done"] for s in r["steps"]] == [True, False, False]
    assert r["current"] == "credential" and not r["done"] and r["first"] is None
    assert [s["current"] for s in r["steps"]] == [False, True, False]


def test_done_with_first_packet():
    first = {"gateway": {"id": "!a", "name": "Покрив"}}
    r = W.evaluate("gateway", {"broker": 1, "credential": 1, "first_packet": True, "first": first})
    assert r["done"] and r["current"] is None and r["first"] == first


def test_first_hidden_until_packet():
    r = W.evaluate("bridge", {"exists": 1, "first": {"x": 1}})
    assert r["first"] is None


def test_unknown_kind():
    with pytest.raises(ValueError):
        W.evaluate("nope", {})
