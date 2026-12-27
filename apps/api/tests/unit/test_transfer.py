"""Пренасяне на средата: прекриптиране с нов ключ и отделно име пред външните брокери."""
import json

import pytest

from app import transfer
from app.bridge import engine
from app.channels.secrets import _fernet_for

OLD, NEW = _fernet_for("стар", b"s", b"i"), _fernet_for("нов", b"s", b"i")


def test_rekey_in_text_and_json():
    a, b = OLD.encrypt(b"parola"), OLD.encrypt(b'{"token":"x"}')
    raw = b'{"p": "enc:' + a + b'", "q": "' + b + b'"}'
    out, n, bad = transfer.rekey_bytes(raw, OLD, NEW)
    assert (n, bad) == (2, 0)
    d = json.loads(out)
    assert NEW.decrypt(d["p"][4:]) == b"parola" and NEW.decrypt(d["q"]) == b'{"token":"x"}'


def test_rekey_leaves_unreadable():
    raw = b"enc:" + NEW.encrypt(b"x")
    out, n, bad = transfer.rekey_bytes(raw, OLD, _fernet_for("трети", b"s", b"i"))
    assert (out, n, bad) == (raw, 0, 1)


@pytest.mark.parametrize("inst,tail", [("main", ""), ("devops", "-devops")])
def test_bridge_client_id(monkeypatch, inst, tail):
    monkeypatch.setattr(engine.settings(), "meshgate_instance", inst)
    assert engine.client_id("bridge", "12345678-aaaa") == "meshgate-bridge-12345678" + tail
