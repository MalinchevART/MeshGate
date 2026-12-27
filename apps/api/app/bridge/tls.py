"""TLS към външен брокер: plain (без), verify (сертификатът се проверява), insecure (шифровано, без проверка)."""
from __future__ import annotations

import ssl


def tls_context(mode: str | None) -> ssl.SSLContext | None:
    if mode not in ("verify", "insecure"):
        return None
    ctx = ssl.create_default_context()
    if mode == "insecure":
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    return ctx
