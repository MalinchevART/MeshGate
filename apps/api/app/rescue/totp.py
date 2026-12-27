"""Код от телефона (RFC 6238: SHA-1, 30 секунди, 6 цифри — каквото разбира всяко приложение) и резервни кодове."""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote

STEP = 30


def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode()


def code_at(secret: str, step: int) -> str:
    h = hmac.new(base64.b32decode(secret), struct.pack(">Q", step), hashlib.sha1).digest()
    o = h[-1] & 15
    return f"{(struct.unpack('>I', h[o:o + 4])[0] & 0x7FFFFFFF) % 1_000_000:06d}"


def match(secret: str, code: str, last_step: int = 0, now: float | None = None) -> int | None:
    """Стъпката на кода или None. Приема и съседните 30 секунди (часовникът на телефона); веднъж ползван код не важи пак."""
    code = "".join(c for c in code if c.isdigit())
    cur = int((time.time() if now is None else now) // STEP)
    for step in (cur, cur - 1, cur + 1):
        if step > last_step and len(code) == 6 and hmac.compare_digest(code_at(secret, step), code):
            return step
    return None


def uri(secret: str, account: str) -> str:
    return f"otpauth://totp/{quote('MeshGate:' + account)}?secret={secret}&issuer=MeshGate"


def recovery_codes(n: int = 8) -> list[str]:
    abc = "abcdefghjkmnpqrstuvwxyz23456789"
    return ["-".join("".join(secrets.choice(abc) for _ in range(5)) for _ in range(2)) for _ in range(n)]


def recovery_hash(code: str) -> str:
    return hashlib.sha256("".join(c for c in code.lower() if c.isalnum()).encode()).hexdigest()
