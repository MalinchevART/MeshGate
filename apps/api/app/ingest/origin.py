"""Произход на служебните публикации (mg_origin) — доказуем, не само обявен (№3).

`mg_origin` е свойство, което всеки MQTT клиент може да си сложи. EMQX 5.9+ презаписва mg_user на всички
теми, но EMQX 5.8 (режим „rule“) го прави само за копията на msh/… — на другите теми и mg_user, и mg_origin
идват от клиента. Затова платформата подписва своите публикации: `mg_sig` = HMAC върху (произход, тема, тяло).
Подписът се вижда от абонатите, но важи само за същото съобщение — с него не може да се подпише друго."""

from __future__ import annotations

import hashlib
import hmac

ORIGIN_PROP = "mg_origin"
SIG_PROP = "mg_sig"


def _bytes(payload) -> bytes:
    if payload is None:
        return b""
    return payload.encode("utf-8") if isinstance(payload, str) else bytes(payload)


def sign(origin: str, topic: str, payload) -> str:
    from ..config import settings
    key = hashlib.sha256(b"mg-origin|" + settings().meshgate_secret_key.encode("utf-8")).digest()
    mac = hmac.new(key, digestmod=hashlib.sha256)
    for part in (origin.encode("utf-8"), topic.encode("utf-8"), _bytes(payload)):
        mac.update(len(part).to_bytes(8, "big") + part)      # дължината отпред: границите не се местят
    return mac.hexdigest()


def signed_props(origin: str, topic: str, payload) -> list[tuple[str, str]]:
    return [(ORIGIN_PROP, origin), (SIG_PROP, sign(origin, topic, payload))]


def verified(origin: str, topic: str, payload, user_props) -> bool:
    got = next((v for k, v in user_props or [] if k == SIG_PROP), None)
    return isinstance(got, str) and hmac.compare_digest(got.encode("utf-8"),
                                                        sign(origin, topic, payload).encode("ascii"))
