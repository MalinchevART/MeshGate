"""№32 Telegram: разбор на команди, роли, отказ без роля."""
import asyncio
from types import SimpleNamespace

from app.tgbot import TelegramInbound, allowed, parse_command, parse_duration


def test_parse_command():
    assert parse_command("/mute@MeshGateBot 1h") == ("mute", "1h")
    assert parse_command("/ack") == ("ack", "")
    assert parse_command("/send !a1b2c3d4 здравей") == ("send", "!a1b2c3d4 здравей")
    assert parse_command("просто текст") is None


def test_parse_duration():
    assert parse_duration("1h") == 1
    assert parse_duration("30m") == 0.5
    assert parse_duration("2ч") == 2
    assert parse_duration(None) == 1.0
    assert parse_duration("0") is None and parse_duration("абв") is None
    assert parse_duration("9d") is None          # над 7 дни


def test_roles():
    assert allowed("viewer", "gw") and allowed("viewer", "bridge")
    assert not allowed("viewer", "ack") and not allowed("admin", "send")
    assert allowed("operator", "ack") and allowed("admin", "mute")
    assert not allowed("admin", "unknown")


def test_no_role_and_viewer_are_refused_without_touching_db():
    app = SimpleNamespace(state=SimpleNamespace(pool=None))
    bot = TelegramInbound(app)
    ch = {"id": "x", "name": "t"}
    assert "няма роля" in asyncio.run(bot.execute(ch, None, "x", "gw", ""))
    assert "не може /ack" in asyncio.run(bot.execute(ch, "viewer", "x", "ack", ""))
    assert "Непозната" in asyncio.run(bot.execute(ch, "admin", "x", "foo", ""))
    assert bot.stats["denied"] == 2
