"""№29: пакет настройки — без тайни, разлики, валидация."""
from app import settings_pack as sp


def test_scrub_removes_secrets():
    c = {"bot_token": "x", "chat_id": "1", "to": "a@b", "url": "https://h/tok", "smtp_password": "p", "nested": {"api_key": "k", "ok": 1}}
    out = sp.scrub(c)
    assert out == {"chat_id": "1", "to": "a@b", "nested": {"ok": 1}}


def test_row_out_channel_has_no_secret():
    r = sp.row_out("notification_channels", {"name": "tg", "kind": "telegram", "topic_pattern": "#", "min_interval_s": 30,
                                             "enabled": True, "config": '{"bot_token":"T","chat_id":"5"}'})
    assert r["config"] == {"chat_id": "5"}


def test_diff_added_changed_same_only_here():
    cur = [{"name": "a", "priority": 1}, {"name": "b", "priority": 2}, {"name": "z", "priority": 9}]
    inc = [{"name": "a", "priority": 1}, {"name": "b", "priority": 5}, {"name": "c", "priority": 3}]
    d = sp.diff_section("routing_rules", cur, inc)
    assert d["added"] == ["c"] and d["same"] == 1 and d["only_here"] == ["z"]
    assert d["changed"] == [{"key": "b", "fields": ["priority"]}]


def test_diff_zone_composite_key_and_guard_key():
    d = sp.diff_section("zone_policy", [{"src_zone": "a", "dst_zone": "b", "action": "allow"}],
                        [{"src_zone": "a", "dst_zone": "b", "action": "deny"}])
    assert d["changed"][0]["key"] == "a|b"
    assert sp.key_of("bridge_guards", {"bridge": "B", "guard": "g"}) == "B|g"


def test_validate():
    assert sp.validate({"format": sp.FORMAT, "version": 1, "sections": {"routing_rules": []}}) is None
    assert sp.validate({"x": 1})
    assert sp.validate({"format": sp.FORMAT, "version": 9, "sections": {}})
    assert sp.validate({"format": sp.FORMAT, "version": 1, "sections": {"users": []}})
