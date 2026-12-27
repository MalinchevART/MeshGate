"""Регистър на каналите: валидация по вид, SSRF полета, възможности. Без зависимости от продукта."""

from __future__ import annotations

from urllib.parse import urlparse

import re

from .adapters import CAPABILITIES, KINDS, SMS_VARS, template_vars, topic_problem

# полета с URL/хост, които се проверяват срещу SSRF при запис (вътрешни адреси
# само с allow_internal, както при webhook/мостовете)
URL_FIELDS: dict[str, tuple[str, ...]] = {
    "webhook": ("url",), "ntfy": ("server",), "gotify": ("url",),
    "matrix": ("homeserver",), "apprise": ("url",),
    "viber": ("api_base",), "slack": ("webhook_url",), "teams": ("webhook_url",),
    "signal": ("api_url",), "sms": ("url",), "homeassistant": ("url",),
}

_HTTP = ("http://", "https://")
_NUM_RX = re.compile(r"^\+?\d{5,16}$")
_HA_SERVICE = re.compile(r"^[a-z0-9_]{1,64}$")


def validate_config(kind: str, cfg: dict) -> tuple[bool, str]:
    cfg = cfg or {}
    # бриф часът е общ за всички видове; bool е подклас на int — True не е валиден час
    dh = cfg.get("digest_hour")
    if dh is not None and (isinstance(dh, bool) or not isinstance(dh, int) or not 0 <= dh <= 23):
        return False, "digest_hour трябва да е цяло число 0–23"
    if kind == "telegram":
        if not cfg.get("bot_token") or not cfg.get("chat_id"):
            return False, "telegram изисква bot_token и chat_id"
    elif kind == "email":
        if not cfg.get("to") or "@" not in str(cfg.get("to")):
            return False, "email изисква валиден получател (to)"
    elif kind == "webhook":
        if not str(cfg.get("url") or "").startswith(_HTTP):
            return False, "webhook изисква http(s) url"
    elif kind == "whatsapp":
        phone = str(cfg.get("phone") or "")
        if not phone or not phone.lstrip("+").isdigit():
            return False, "whatsapp (CallMeBot) изисква phone (само цифри) и apikey"
        if not cfg.get("apikey"):
            return False, "whatsapp (CallMeBot) изисква apikey (от callmebot.com)"
    elif kind == "ntfy":
        if not cfg.get("topic"):
            return False, "ntfy изисква topic"
    elif kind == "gotify":
        if not str(cfg.get("url") or "").startswith(("http://", "https://")) or not cfg.get("app_token"):
            return False, "gotify изисква url (http/https) и app_token"
    elif kind == "pushover":
        if not cfg.get("token") or not cfg.get("user"):
            return False, "pushover изисква token (приложение) и user (ключ)"
    elif kind == "discord":
        host = urlparse(str(cfg.get("webhook_url") or "")).hostname or ""
        if host not in ("discord.com", "discordapp.com", "canary.discord.com", "ptb.discord.com"):
            return False, "discord изисква webhook_url от discord.com"
    elif kind == "matrix":
        if not str(cfg.get("homeserver") or "").startswith(("http://", "https://")) \
                or not cfg.get("room_id") or not cfg.get("access_token"):
            return False, "matrix изисква homeserver (http/https), room_id и access_token"
    elif kind == "apprise":
        if not str(cfg.get("url") or "").startswith(("http://", "https://")):
            return False, "apprise изисква url на apprise-api (http/https)"
        if not cfg.get("urls") and not cfg.get("config_key"):
            return False, "apprise изисква urls или config_key"
    elif kind == "viber":
        if not cfg.get("auth_token") or not cfg.get("receiver"):
            return False, "viber изисква auth_token (на бота) и receiver (Viber ID на получателя)"
    elif kind == "slack":
        if not str(cfg.get("webhook_url") or "").startswith("https://"):
            return False, "slack изисква webhook_url (https://hooks.slack.com/services/…)"
    elif kind == "teams":
        if not str(cfg.get("webhook_url") or "").startswith("https://"):
            return False, "teams изисква webhook_url (https://…, от Workflows/Power Automate)"
        if cfg.get("format") not in (None, "", "adaptive", "text"):
            return False, "teams: format трябва да е adaptive или text"
    elif kind == "signal":
        if not str(cfg.get("api_url") or "").startswith(_HTTP):
            return False, "signal изисква api_url на signal-cli-rest-api (http/https)"
        if not _NUM_RX.match(str(cfg.get("number") or "")):
            return False, "signal изисква number — твоят регистриран номер, напр. +359888123456"
        rc = cfg.get("recipients")
        rl = [x.strip() for x in (rc if isinstance(rc, list) else str(rc or "").replace(";", ",").split(",")) if str(x).strip()]
        if not rl:
            return False, "signal изисква recipients (един или повече номера/групи)"
    elif kind == "sms":
        return _sms_valid(cfg)
    elif kind == "mqtt":
        topic = str(cfg.get("topic") or "")
        bad = topic_problem(topic.replace("{severity}", "info"))
        if bad:
            return False, "mqtt: " + bad
        if cfg.get("qos") not in (None, 0, 1):
            return False, "mqtt: qos е 0 или 1"
        if cfg.get("payload") not in (None, "", "json", "text"):
            return False, "mqtt: payload е json или text"
    elif kind == "homeassistant":
        if not str(cfg.get("url") or "").startswith(_HTTP) or not cfg.get("token"):
            return False, "homeassistant изисква url (http/https) и token (дълготраен)"
        if not _HA_SERVICE.match(str(cfg.get("service") or "notify")):
            return False, "homeassistant: service е само малки букви, цифри и _ (напр. mobile_app_telefon)"
        if cfg.get("data") is not None and not isinstance(cfg.get("data"), dict):
            return False, "homeassistant: data трябва да е JSON обект"
    else:
        return False, f"непознат вид канал {kind!r}"
    return True, ""


def _sms_valid(cfg: dict) -> tuple[bool, str]:
    url, body = str(cfg.get("url") or ""), str(cfg.get("body") or "")
    if not url.startswith(_HTTP):
        return False, "sms изисква url (http/https) — шаблон с {to} {text}"
    if str(cfg.get("method") or "POST").upper() not in ("GET", "POST", "PUT"):
        return False, "sms: method е GET, POST или PUT"
    if cfg.get("body_format") not in (None, "", "form", "json", "raw"):
        return False, "sms: body_format е form, json или raw"
    used = template_vars(url) | template_vars(body)
    bad = sorted(used - set(SMS_VARS))
    if bad:
        return False, f"sms: непознат запълнител {{{bad[0]}}} (позволени: {', '.join(SMS_VARS)})"
    if "text" not in used:
        return False, "sms: шаблонът трябва да съдържа {text}"
    if "to" in used and not cfg.get("to"):
        return False, "sms: шаблонът ползва {to}, но липсва to (телефон на получателя)"
    if "token" in used and not cfg.get("token"):
        return False, "sms: шаблонът ползва {token}, но липсва token"
    ml = cfg.get("max_len")
    if ml is not None and (isinstance(ml, bool) or not isinstance(ml, int) or not 20 <= ml <= 2000):
        return False, "sms: max_len е цяло число 20–2000"
    return True, ""


def url_hosts(kind: str, cfg: dict) -> list[str]:
    out = []
    for f in URL_FIELDS.get(kind, ()):
        v = str(cfg.get(f) or "")
        if v:
            out.append(urlparse(v).hostname or "")
    return out


def capabilities(kind: str) -> dict:
    return dict(CAPABILITIES.get(kind, {}))


__all__ = ["KINDS", "validate_config", "url_hosts", "capabilities"]
