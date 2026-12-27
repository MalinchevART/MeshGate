"""Ф11/5: адаптери (httpx MockTransport), HMAC подпис, тайни (Fernet), маскиране."""
import json
import logging
import time

import httpx
import pytest

from app.channels import adapters as A
from app.channels import secrets as S
from app.channels.registry import validate_config
from app.channels_glue import migrate_plaintext_secrets


def client_for(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def run(kind, cfg, **kw):
    seen = {}

    def h(req: httpx.Request):
        seen["req"] = req
        seen["body"] = req.content
        return httpx.Response(200, json={"ok": True})

    async with client_for(h) as c:
        await A.deliver(c, kind, cfg, A.Outgoing(**{"message": "Батерия 15% 🔋", **kw}))
    return seen


async def test_telegram():
    s = await run("telegram", {"bot_token": "1:AB", "chat_id": "-100"})
    assert str(s["req"].url) == "https://api.telegram.org/bot1:AB/sendMessage"
    assert json.loads(s["body"]) == {"chat_id": "-100", "text": "Батерия 15% 🔋"}


async def test_webhook_hmac_signature_roundtrip():
    s = await run("webhook", {"url": "https://x.test/h", "secret": "s3cr3t"}, severity="critical")
    req, body = s["req"], s["body"]
    ts, sig = req.headers[A.TIMESTAMP_HEADER], req.headers[A.SIGNATURE_HEADER]
    assert sig.startswith("sha256=")
    assert A.verify_signature("s3cr3t", ts, body, sig)
    assert not A.verify_signature("other", ts, body, sig)
    assert not A.verify_signature("s3cr3t", ts, body + b" ", sig)
    assert not A.verify_signature("s3cr3t", str(int(time.time()) - 4000), body, sig)   # остарял
    doc = json.loads(body)
    assert doc["message"] == "Батерия 15% 🔋" and doc["severity"] == "critical" and doc["source"] == "meshgate"


async def test_webhook_without_secret_has_no_signature_headers():
    s = await run("webhook", {"url": "https://x.test/h"})
    assert A.SIGNATURE_HEADER not in s["req"].headers


async def test_whatsapp_callmebot_params():
    s = await run("whatsapp", {"phone": "+359888123456", "apikey": "KEY123"})
    q = dict(s["req"].url.params)
    assert q["phone"] == "359888123456" and q["apikey"] == "KEY123" and "🔋" in q["text"]


async def test_ntfy():
    s = await run("ntfy", {"topic": "mg-alerts", "token": "tk_1"}, severity="critical", title="Т")
    assert str(s["req"].url) == "https://ntfy.sh"
    assert s["req"].headers["authorization"] == "Bearer tk_1"
    d = json.loads(s["body"])
    assert d["topic"] == "mg-alerts" and d["priority"] == 5 and d["title"] == "Т"
    s = await run("ntfy", {"topic": "t", "server": "http://ntfy.local:8080/"})
    assert str(s["req"].url) == "http://ntfy.local:8080"


async def test_gotify():
    s = await run("gotify", {"url": "http://g.local/", "app_token": "AppTok"}, severity="important")
    assert str(s["req"].url) == "http://g.local/message" and s["req"].headers["x-gotify-key"] == "AppTok"
    assert json.loads(s["body"])["priority"] == 6


async def test_pushover():
    s = await run("pushover", {"token": "T", "user": "U"}, severity="critical")
    assert str(s["req"].url) == "https://api.pushover.net/1/messages.json"
    from urllib.parse import parse_qs
    q = parse_qs(s["body"].decode())
    assert q["token"] == ["T"] and q["user"] == ["U"] and q["priority"] == ["1"]


async def test_discord_truncates_to_2000():
    s = await run("discord", {"webhook_url": "https://discord.com/api/webhooks/1/abc"}, message="я" * 3000)
    assert len(json.loads(s["body"])["content"]) == 2000


async def test_matrix_put_with_txn():
    s = await run("matrix", {"homeserver": "https://m.org", "room_id": "!r:m.org", "access_token": "mtk"})
    req = s["req"]
    assert req.method == "PUT" and "/rooms/%21r%3Am.org/send/m.room.message/" in str(req.url)
    assert req.headers["authorization"] == "Bearer mtk"
    assert json.loads(s["body"]) == {"msgtype": "m.text", "body": "Батерия 15% 🔋"}


async def test_apprise_stateless_and_key():
    s = await run("apprise", {"url": "http://apprise:8000/", "urls": ["tgram://a/b", "mailto://c"]}, severity="important")
    d = json.loads(s["body"])
    assert str(s["req"].url) == "http://apprise:8000/notify" and d["urls"] == "tgram://a/b,mailto://c" and d["type"] == "warning"
    s = await run("apprise", {"url": "http://apprise:8000", "config_key": "mykey"})
    assert str(s["req"].url) == "http://apprise:8000/notify/mykey"


async def test_email_uses_smtp(monkeypatch):
    sent = {}

    class FakeSMTP:
        def __init__(self, host, port, timeout=None): sent["host"] = host
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def send_message(self, msg): sent["to"] = msg["To"]; sent["body"] = msg.get_content()
        def starttls(self): pass
        def login(self, u, p): pass

    from app.config import settings
    monkeypatch.setattr(settings(), "smtp_host", "smtp.test")
    monkeypatch.setattr(A.smtplib, "SMTP", FakeSMTP)
    async with client_for(lambda r: httpx.Response(200)) as c:
        await A.deliver(c, "email", {"to": "a@b.bg"}, A.Outgoing(message="здрасти"))
    assert sent["to"] == "a@b.bg" and sent["host"] == "smtp.test" and "здрасти" in sent["body"]


@pytest.mark.parametrize("kind,cfg", [
    ("telegram", {}), ("ntfy", {}), ("gotify", {"url": "http://x"}), ("pushover", {"token": "t"}),
    ("discord", {}), ("matrix", {"homeserver": "https://m"}), ("apprise", {"url": "http://a"}),
    ("whatsapp", {"phone": "1"}), ("webhook", {}),
])
async def test_missing_config_raises_value_error(kind, cfg):
    async with client_for(lambda r: httpx.Response(200)) as c:
        with pytest.raises(ValueError):
            await A.deliver(c, kind, cfg, A.Outgoing(message="x"))


async def test_http_error_hides_url_and_secrets():
    async with client_for(lambda r: httpx.Response(500)) as c:
        with pytest.raises(RuntimeError) as ei:
            await A.deliver(c, "telegram", {"bot_token": "SUPERTOKEN", "chat_id": "1"}, A.Outgoing(message="x"))
    assert "SUPERTOKEN" not in str(ei.value) and "500" in str(ei.value)


def test_validate_config_new_kinds():
    assert validate_config("ntfy", {"topic": "x"})[0]
    assert not validate_config("ntfy", {})[0]
    assert not validate_config("discord", {"webhook_url": "https://evil.test/x"})[0]
    assert validate_config("discord", {"webhook_url": "https://discord.com/api/webhooks/1/x"})[0]
    assert not validate_config("matrix", {"homeserver": "https://m", "room_id": "!r"})[0]
    assert not validate_config("apprise", {"url": "http://a"})[0]
    assert validate_config("apprise", {"url": "http://a", "urls": "x://"})[0]
    assert not validate_config("nope", {})[0]


# ---- тайни -----------------------------------------------------------------------------

def test_secrets_roundtrip_split_mask():
    pub, sec = S.split_config("telegram", {"bot_token": "123:ABC", "chat_id": "5", "digest_hour": 7})
    assert pub == {"chat_id": "5", "digest_hour": 7} and sec == {"bot_token": "123:ABC"}
    blob = S.encrypt(sec)
    assert b"123:ABC" not in blob
    assert S.merge_config("telegram", pub, blob)["bot_token"] == "123:ABC"
    masked, names = S.mask_config("telegram", pub, blob)
    assert masked["bot_token"] == "***" and names == ["bot_token"] and "123:ABC" not in json.dumps(masked)
    # маскираната стойност не е тайна
    assert S.split_config("telegram", {"bot_token": "***", "chat_id": "5"})[1] == {}


def test_secret_key_change_makes_blob_unreadable(monkeypatch):
    from app.config import settings
    blob = S.encrypt({"apikey": "k"})
    monkeypatch.setattr(settings(), "meshgate_secret_key", "other-key")
    with pytest.raises(S.SecretError):
        S.decrypt(blob)
    masked, names = S.mask_config("whatsapp", {"phone": "1"}, blob)
    assert masked == {"phone": "1"} and names == []


class FakePool:
    def __init__(self, rows): self.rows, self.updates = rows, []
    async def fetch(self, q, *a): return self.rows
    async def execute(self, q, id_, cfg, blob): self.updates.append((id_, json.loads(cfg), blob))


async def test_migrate_plaintext_idempotent():
    rows = [
        {"id": 1, "kind": "telegram", "config": json.dumps({"bot_token": "T", "chat_id": "1"}), "secret_enc": None, "capabilities": "{}"},
        {"id": 2, "kind": "email", "config": json.dumps({"to": "a@b"}), "secret_enc": None, "capabilities": "{}"},
        {"id": 3, "kind": "whatsapp", "config": json.dumps({"phone": "1", "apikey": "***"}), "secret_enc": S.encrypt({"apikey": "K"}), "capabilities": "{}"},
    ]
    pool = FakePool(rows)
    assert await migrate_plaintext_secrets(pool) == 2      # 1 (плейнтекст) и 3 (остатъчна маска в config)
    id_, cfg, blob = pool.updates[0]
    assert id_ == 1 and cfg == {"chat_id": "1"} and S.decrypt(blob) == {"bot_token": "T"}
    # втори пас върху вече мигрирания ред не пипа нищо
    pool2 = FakePool([{"id": 1, "kind": "telegram", "config": json.dumps(cfg), "secret_enc": blob, "capabilities": "{}"}])
    assert await migrate_plaintext_secrets(pool2) == 0


def test_log_masking():
    assert S.mask_text("POST https://api.telegram.org/bot123:ABC/sendMessage") == "POST https://api.telegram.org/bot***/sendMessage"
    assert "KEY123" not in S.mask_text("GET https://api.callmebot.com/whatsapp.php?phone=1&apikey=KEY123&text=x")
    S.install_log_masking()
    lg = logging.getLogger("httpx")
    rec = logging.LogRecord("httpx", logging.WARNING, "", 0, 'HTTP Request: GET https://x?apikey=SECRET "200"', (), None)
    for f in lg.filters:
        f.filter(rec)
    assert "SECRET" not in rec.getMessage()
