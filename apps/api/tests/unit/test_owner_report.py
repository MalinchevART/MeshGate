"""№23: отчет за собственика на зле настроен гейт."""
import pytest

from app.analytics import owner_report as R

A = {"kind": "misconfig_gw", "subject": "!aabbccdd", "window_s": 3600, "first_ts": "2026-11-15T10:00:00+00:00",
     "last_ts": "2026-11-15T10:59:00+00:00",
     "details": {"packets": 480, "reasons": [
         {"code": "no_hop", "share": 0.9, "text": "x"},
         {"code": "via_mqtt", "share": 0.62, "n": 300, "text": "x"},
         {"code": "regions", "regions": ["EU_868", "US"], "text": "x"},
         {"code": "channel", "n": 40, "examples": ["Sofia≠LongFast"], "text": "x"},
         {"code": "clock", "median_skew_s": 1800, "text": "x"}]}}


def test_bg_report_has_evidence_steps_and_no_auto_send():
    r = R.build(A, "Покрив", "bg", "МрежаБГ", lambda x: x[:10])
    t = r["text"]
    assert "Покрив (!aabbccdd)" in t and "МрежаБГ" in t and "480 пакета" in t
    assert "62% от пакетите ти са през MQTT" in t and "EU_868, US" in t and "Sofia≠LongFast" in t and "30 мин" in t
    assert len(r["evidence"]) == 5 and len(r["steps"]) == 5
    assert "Възможен проблем" in r["subject"] and "сверѝ" in t


def test_en_and_order_most_likely_first():
    r = R.build(A, "", "en", "Net")
    assert r["subject"].startswith("Possible configuration problem on gateway !aabbccdd")
    assert r["evidence"][0].startswith("62% of your packets are via MQTT")       # via_mqtt преди no_hop
    assert "Setting names differ" in r["text"] and r["text"].rstrip().endswith("clean!")


def test_only_misconfig_and_known_lang():
    with pytest.raises(ValueError):
        R.build({**A, "kind": "flood"}, "", "bg")
    with pytest.raises(ValueError):
        R.build(A, "", "de")


def test_unknown_code_falls_back_to_text():
    r = R.build({**A, "details": {"reasons": [{"code": "zzz", "text": "нещо странно"}]}}, "", "bg")
    assert r["evidence"] == ["нещо странно"] and r["steps"] == []
