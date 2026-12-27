"""Известия: човешки грешки, получател, готов списък „Кажи ми, когато…“."""
from app.automation.model import RuleDefinition, validate_rule
from app.notify import center


def test_humanize_known_and_unknown():
    assert "chat_id" in center.humanize_error("Bad Request: chat not found")
    assert "достъп" in center.humanize_error("HTTP 401 Unauthorized")
    assert "навреме" in center.humanize_error("ReadTimeout")
    assert "никой не слуша" in center.humanize_error("All connection attempts failed")
    assert "празна грешка" in center.humanize_error("")
    assert center.humanize_error("странно нещо").startswith("Изпращането не успя")


def test_recipient_hides_secrets():
    assert center.recipient_of("telegram", {"chat_id": "42", "bot_token": "SECRET"}) == "чат 42"
    r = center.recipient_of("webhook", {"url": "http://127.0.0.1:9911/hook?token=SECRET"})
    assert r == "127.0.0.1:9911/hook" and "SECRET" not in r
    assert center.recipient_of("whatsapp", {"phone": "+359888123456"}).startswith("+359")
    assert center.recipient_of("email", {"to": "a@b.bg"}) == "a@b.bg"


def test_every_simple_alert_builds_a_valid_rule():
    for key in center.SIMPLE_ALERTS:
        rule = center.build_rule(key, ["00000000-0000-0000-0000-000000000001"], "23:00", "07:00")
        defn = RuleDefinition.model_validate({**rule, "enabled": True})
        v = validate_rule(defn)
        assert v["valid"], (key, v["errors"])
        if center.SIMPLE_ALERTS[key]["severity"] == "critical":
            assert rule["conditions"] == [], key           # критичното минава и през тихите часове
        else:
            assert rule["conditions"][0]["value"] == {"start": "07:00", "end": "23:00"}
        assert center.synthetic_event_vars(key)["_simulated"] is True


def test_no_quiet_hours_no_condition():
    assert center.build_rule("critical", ["x"], None, None)["conditions"] == []
    assert center.valid_hhmm("23:00") and not center.valid_hhmm("25:00")


def test_weekly_report_render_and_email_html(monkeypatch):
    import asyncio
    import httpx
    from app.channels import adapters
    from app.notify import report
    d = {"at": "16.11.2026 08:00",
         "metrics": [{"label": "Пакети", "cur": 120, "prev": 100, "delta": report._delta(120, 100)}],
         "anomalies": [{"kind": "flood", "subject": "Нод <b>", "n": 2, "score": 7.5, "explain": "много"}],
         "gateways": [{"gateway": "ГК", "packets": 90, "nodes": 12, "score": 88}]}
    assert report._delta(120, 100) == "+20%" and report._delta(5, 0) == "ново" and report._delta(0, 0) == "—"
    txt, html = report.render_text(d), report.render_html(d)
    assert "седмичен отчет" in txt and "+20%" in txt and "ГК" in txt
    assert "&lt;b&gt;" in html and "<table" in html           # HTML се екранира

    sent = {}

    class FakeSMTP:
        def __init__(self, *a, **k): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def starttls(self): pass
        def login(self, *a): pass
        def send_message(self, m): sent["m"] = m

    monkeypatch.setattr(adapters.smtplib, "SMTP", FakeSMTP)
    from app.channels import runtime
    monkeypatch.setattr(runtime, "_provider", lambda: runtime.Runtime(smtp_host="h", smtp_port=25, smtp_from="a@b"))
    asyncio.run(adapters.email(None, {"to": "x@y.bg"}, adapters.Outgoing(message=txt, extra={"html": html})))
    kinds = [p.get_content_type() for p in sent["m"].walk()]
    assert "text/plain" in kinds and "text/html" in kinds


def test_alert_only_for_selected_devices():
    from app.automation.engine import eval_condition
    rule = center.build_rule("bridge_down", ["x"], None, None, ["br-1"])
    cond = RuleDefinition.model_validate({**rule, "enabled": True}).conditions[0]
    assert eval_condition(cond, {"culprit_id": "br-1"})[0] and not eval_condition(cond, {"culprit_id": "br-2"})[0]
    assert center.synthetic_event_vars("bridge_down", ["br-1"])["culprit_id"] == "br-1"      # „Пробвай“ минава през ограничението
    assert center.build_rule("bridge_down", ["x"], None, None, [])["conditions"] == []       # празно = всички
    assert center.build_rule("critical", ["x"], None, None, ["br-1"])["conditions"] == []    # не е за устройство
