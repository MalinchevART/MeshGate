"""Тайни на каналите: Fernet (cryptography е вече зависимост) с ключ, изведен от
`runtime.current().secret_key` през HKDF-SHA256. Смяна на ключа прави съхранените
тайни нечетими (канал → ясна грешка „въведи тайните отново“)."""

from __future__ import annotations

import base64
import json
import logging
import re
from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from . import runtime

log = logging.getLogger("channels")

MASK = "***"

# кои полета на config са тайни, по вид канал
SECRET_FIELDS: dict[str, tuple[str, ...]] = {
    "telegram": ("bot_token",),
    "whatsapp": ("apikey",),
    "webhook": ("secret", "token"),
    "ntfy": ("token",),
    "gotify": ("app_token",),
    "pushover": ("token", "user"),
    "discord": ("webhook_url",),
    "matrix": ("access_token",),
    "apprise": ("urls", "config_key"),
    "email": (),
    "viber": ("auth_token",),
    "slack": ("webhook_url",),
    "teams": ("webhook_url",),
    "signal": ("token",),
    "sms": ("url", "body", "token", "password"),
    "mqtt": (),
    "homeassistant": ("token",),
}


class SecretError(RuntimeError):
    pass


@lru_cache(maxsize=8)
def _fernet_for(key: str, salt: bytes, info: bytes) -> Fernet:
    raw = HKDF(algorithm=hashes.SHA256(), length=32, salt=salt, info=info).derive(key.encode("utf-8"))
    return Fernet(base64.urlsafe_b64encode(raw))


def fernet() -> Fernet:
    rt = runtime.current()
    if not rt.secret_key:
        raise SecretError("няма таен ключ (runtime.secret_key) — тайните не могат да се пазят")
    return _fernet_for(rt.secret_key, rt.kdf_salt, rt.kdf_info)


def encrypt(secrets: dict) -> bytes | None:
    if not secrets:
        return None
    return fernet().encrypt(json.dumps(secrets, ensure_ascii=False).encode("utf-8"))


def decrypt(blob: bytes | memoryview | None) -> dict:
    if not blob:
        return {}
    try:
        return json.loads(fernet().decrypt(bytes(blob)).decode("utf-8"))
    except (InvalidToken, ValueError) as exc:
        raise SecretError("тайните не се разшифроват (сменен MESHGATE_SECRET_KEY?) — "
                          "въведи ги отново") from exc


def split_config(kind: str, cfg: dict) -> tuple[dict, dict]:
    """Пълен config → (публичен, тайни). Празните/маскираните не са тайни."""
    fields = SECRET_FIELDS.get(kind, ())
    pub = dict(cfg or {})
    sec: dict = {}
    for f in fields:
        v = pub.pop(f, None)
        if v not in (None, "", MASK):
            sec[f] = v
    return pub, sec


def merge_config(kind: str, public: dict | str | None, blob) -> dict:
    """Публичен config + дешифрирани тайни → пълен config за адаптера. При
    нечетима тайна хвърля SecretError (извикващият я превръща в ясна грешка)."""
    pub = json.loads(public) if isinstance(public, str) else dict(public or {})
    pub.update(decrypt(blob))
    return pub


def mask_config(kind: str, public: dict | str | None, blob) -> tuple[dict, list[str]]:
    """За API: публичният config + MASK за зададените тайни; плюс списък на
    полетата с тайна. Тайните НИКОГА не излизат."""
    pub = json.loads(public) if isinstance(public, str) else dict(public or {})
    set_fields: list[str] = [f for f in SECRET_FIELDS.get(kind, ()) if pub.get(f)]  # непрехвърлена плейнтекст
    try:
        set_fields += [f for f in decrypt(blob) if f not in set_fields]
    except SecretError:
        pass
    for f in SECRET_FIELDS.get(kind, ()):
        pub.pop(f, None)
    for f in set_fields:
        pub[f] = MASK
    return pub, sorted(set_fields)


# --- маскиране в логовете -------------------------------------------------------

_LOG_MASKS = [
    (re.compile(r"(/bot)[^/\s\"']+(/)"), r"\1***\2"),
    (re.compile(r"(apikey=)[^&\s\"']+", re.I), r"\1***"),
    (re.compile(r"(token=)[^&\s\"']+", re.I), r"\1***"),
    (re.compile(r"(/api/webhooks/\d+/)[^/\s\"']+"), r"\1***"),
    (re.compile(r"(access_token=)[^&\s\"']+", re.I), r"\1***"),
    (re.compile(r"(sig=)[^&\s\"']+", re.I), r"\1***"),                       # Power Automate / Teams
    (re.compile(r"(/services/[A-Z0-9]+/[A-Z0-9]+/)[A-Za-z0-9]+"), r"\1***"),   # Slack incoming webhook
    (re.compile(r"(/webhookb2/|/IncomingWebhook/)[^\s\"']+"), r"\1***"),       # Teams (стар конектор)
    (re.compile(r"(X-Viber-Auth-Token[\"': ]+)[0-9a-f-]{16,}", re.I), r"\1***"),
]


def mask_text(s: str) -> str:
    for rx, rep in _LOG_MASKS:
        s = rx.sub(rep, s)
    return s


class _MaskFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
            masked = mask_text(msg)
            if masked != msg:
                record.msg, record.args = masked, ()
        except Exception:
            pass
        return True


def install_log_masking(extra_loggers: tuple[str, ...] = ()) -> None:
    """httpx логва пълния URL на всяка заявка (INFO) — а в него са Telegram токенът,
    CallMeBot apikey и т.н. Маскираме на източника и вдигаме нивото на httpx."""
    for name in ("httpx", "httpcore", "channels", *extra_loggers, *runtime.current().log_names):
        lg = logging.getLogger(name)
        if not any(isinstance(f, _MaskFilter) for f in lg.filters):
            lg.addFilter(_MaskFilter())
    logging.getLogger("httpx").setLevel(logging.WARNING)
