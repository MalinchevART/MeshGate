"""Канални адаптери: всеки е `async def send(client, cfg, out)`; `cfg` е ПЪЛНИЯТ
(слят с тайните) config. Само httpx (+smtplib за имейл) — нула нови зависимости.
Грешките не носят URL/тайни (raise_for_status_safe). Модулът не знае за продукта-домакин:
всичко външно идва през `runtime` (виж README.md)."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import re
import smtplib
import time
import uuid
from dataclasses import dataclass, field, replace
from email.message import EmailMessage
from typing import Awaitable, Callable
from urllib.parse import quote, quote_plus

import httpx

from . import runtime
from ._http import check, raise_for_status_safe, snippet

SEND_TIMEOUT_S = 10.0
TOLERANCE_S = 300.0              # подписът важи ±5 мин около времето си
SIGNATURE_HEADER = "X-MeshGate-Signature"
TIMESTAMP_HEADER = "X-MeshGate-Timestamp"


@dataclass
class Outgoing:
    message: str
    topic: str = "notify"
    severity: str = "info"
    title: str | None = None
    extra: dict = field(default_factory=dict)
    link: str | None = None          # връзка „отвори“ (канали с `link` в CAPABILITIES я носят сами)


def sign_body(secret: str, ts: str, body: bytes) -> str:
    """HMAC-SHA256 над `<timestamp>.<тяло>` → hex; хедърът е `sha256=<hex>`."""
    mac = hmac.new(secret.encode("utf-8"), ts.encode("ascii") + b"." + body, hashlib.sha256)
    return mac.hexdigest()


def normalize_signature(header: str) -> str:
    return (header or "").strip().removeprefix("sha256=").strip().lower()


def verify_signature(secret: str, ts: str, body: bytes, header: str, *,
                     now: float | None = None, tolerance_s: float = TOLERANCE_S) -> bool:
    """Проверка на подпис (входящи hooks и тестове): постоянно време + прозорец за
    времето срещу повторно пускане."""
    try:
        t = float(ts)
    except (TypeError, ValueError):
        return False
    if abs((time.time() if now is None else now) - t) > tolerance_s:
        return False
    try:
        want = sign_body(secret, ts, body)
    except UnicodeEncodeError:                 # време с не-ASCII цифри
        return False
    return hmac.compare_digest(normalize_signature(header).encode("utf-8"), want.encode("ascii"))


def _app() -> str:
    return runtime.current().app_name


def _prio(sev: str) -> int:
    return {"info": 3, "important": 4, "critical": 5}.get(sev, 3)


# ---- адаптерите -------------------------------------------------------------------

async def telegram(client: httpx.AsyncClient, cfg: dict, out: Outgoing) -> None:
    token, chat = str(cfg.get("bot_token") or ""), str(cfg.get("chat_id") or "")
    if not token or not chat:
        raise ValueError("липсват bot_token/chat_id в конфигурацията")
    base = str(cfg.get("api_base") or "https://api.telegram.org").rstrip("/")
    body = {"chat_id": chat, "text": out.message[:4096]}
    if out.extra.get("buttons"):     # №32: бутони под известието (ack / тишина) — отговорът идва като callback_query
        body["reply_markup"] = {"inline_keyboard": out.extra["buttons"]}
    r = await client.post(f"{base}/bot{token}/sendMessage", json=body)
    raise_for_status_safe(r)


async def email(client: httpx.AsyncClient, cfg: dict, out: Outgoing) -> None:
    to = str(cfg.get("to") or "")
    if not to:
        raise ValueError("липсва получател (to) в конфигурацията")
    s = runtime.current()
    host = s.smtp_host or ""
    if not host:
        raise ValueError("SMTP не е конфигуриран (smtp_host)")
    msg = EmailMessage()
    msg["Subject"] = out.title or f"{s.app_name}: {out.topic}"
    msg["From"] = s.smtp_from or f"{s.sender_slug}@localhost"
    msg["To"] = to
    msg.set_content(out.message)
    if out.extra.get("html"):        # №33: седмичният отчет е и HTML (текстът остава за клиенти без HTML)
        msg.add_alternative(str(out.extra["html"]), subtype="html")

    def _smtp() -> None:
        port = int(s.smtp_port or 587)
        with smtplib.SMTP(host, port, timeout=SEND_TIMEOUT_S) as srv:
            user = s.smtp_user or ""
            if user:
                srv.starttls()
                srv.login(user, s.smtp_password or "")
            srv.send_message(msg)

    await asyncio.to_thread(_smtp)


async def webhook(client: httpx.AsyncClient, cfg: dict, out: Outgoing) -> None:
    url = str(cfg.get("url") or "")
    if not url:
        raise ValueError("липсва url в конфигурацията")
    payload = {"topic": out.topic, "message": out.message, "source": runtime.current().sender_slug,
               "severity": out.severity, **out.extra}
    if out.title:
        payload["title"] = out.title
    if out.link:
        payload["link"] = out.link
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    secret = str(cfg.get("secret") or "")
    if secret:
        ts = str(int(time.time()))
        headers[TIMESTAMP_HEADER] = ts
        headers[SIGNATURE_HEADER] = "sha256=" + sign_body(secret, ts, body)
    if cfg.get("token"):
        headers["Authorization"] = f"Bearer {cfg['token']}"
    r = await client.post(url, content=body, headers=headers)
    raise_for_status_safe(r)


async def whatsapp(client: httpx.AsyncClient, cfg: dict, out: Outgoing) -> None:
    """CallMeBot: личен номер + безплатен apikey; apikey се маскира в логовете."""
    phone = str(cfg.get("phone") or "").replace("+", "")
    apikey = str(cfg.get("apikey") or "")
    if not phone or not apikey:
        raise ValueError("липсват phone/apikey (CallMeBot)")
    r = await client.get(str(cfg.get("api_url") or "https://api.callmebot.com/whatsapp.php"),
                         params={"phone": phone, "apikey": apikey, "text": out.message})
    raise_for_status_safe(r)


async def ntfy(client: httpx.AsyncClient, cfg: dict, out: Outgoing) -> None:
    topic = str(cfg.get("topic") or "")
    if not topic:
        raise ValueError("липсва topic (ntfy)")
    server = str(cfg.get("server") or "https://ntfy.sh").rstrip("/")
    headers = {}
    if cfg.get("token"):
        headers["Authorization"] = f"Bearer {cfg['token']}"
    # JSON публикуване: заглавие/съобщение с кирилица без хедър кодиране
    r = await client.post(server, headers=headers,
                          json={"topic": topic, "message": out.message,
                                "title": out.title or _app(),
                                "priority": _prio(out.severity), "tags": ["satellite_antenna"],
                                **({"click": out.link} if out.link else {})})
    raise_for_status_safe(r)


async def gotify(client: httpx.AsyncClient, cfg: dict, out: Outgoing) -> None:
    url, tok = str(cfg.get("url") or "").rstrip("/"), str(cfg.get("app_token") or "")
    if not url or not tok:
        raise ValueError("липсват url/app_token (Gotify)")
    r = await client.post(f"{url}/message", headers={"X-Gotify-Key": tok},
                          json={"title": out.title or _app(), "message": out.message,
                                "priority": {"info": 3, "important": 6, "critical": 9}.get(out.severity, 3)})
    raise_for_status_safe(r)


async def pushover(client: httpx.AsyncClient, cfg: dict, out: Outgoing) -> None:
    tok, user = str(cfg.get("token") or ""), str(cfg.get("user") or "")
    if not tok or not user:
        raise ValueError("липсват token/user (Pushover)")
    base = str(cfg.get("api_base") or "https://api.pushover.net").rstrip("/")
    data = {"token": tok, "user": user, "message": out.message[:1024],
            "title": out.title or _app(),
            "priority": {"info": 0, "important": 1, "critical": 1}.get(out.severity, 0)}
    r = await client.post(f"{base}/1/messages.json", data=data)
    raise_for_status_safe(r)


async def discord(client: httpx.AsyncClient, cfg: dict, out: Outgoing) -> None:
    url = str(cfg.get("webhook_url") or "")
    if not url:
        raise ValueError("липсва webhook_url (Discord)")
    r = await client.post(url, json={"content": out.message[:2000], "username": _app()})
    raise_for_status_safe(r)


async def matrix(client: httpx.AsyncClient, cfg: dict, out: Outgoing) -> None:
    """Matrix Client-Server API, само изпращане (вход — Ф14/A13)."""
    hs, room, tok = (str(cfg.get("homeserver") or "").rstrip("/"), str(cfg.get("room_id") or ""),
                     str(cfg.get("access_token") or ""))
    if not hs or not room or not tok:
        raise ValueError("липсват homeserver/room_id/access_token (Matrix)")
    txn = uuid.uuid4().hex
    r = await client.put(
        f"{hs}/_matrix/client/v3/rooms/{quote(room, safe='')}/send/m.room.message/{txn}",
        headers={"Authorization": f"Bearer {tok}"},
        json={"msgtype": "m.text", "body": out.message})
    raise_for_status_safe(r)


async def apprise(client: httpx.AsyncClient, cfg: dict, out: Outgoing) -> None:
    """HTTP към apprise-api контейнер (профил `apprise`, не Python пакет):
    stateless `POST /notify` със списък urls, или запазена конфигурация `/notify/<key>`."""
    base = str(cfg.get("url") or "").rstrip("/")
    if not base:
        raise ValueError("липсва url на apprise-api")
    key = str(cfg.get("config_key") or "")
    body = {"body": out.message, "title": out.title or _app(),
            "type": {"info": "info", "important": "warning", "critical": "failure"}.get(out.severity, "info")}
    if key:
        ep = f"{base}/notify/{quote(key, safe='')}"
    else:
        urls = cfg.get("urls")
        if not urls:
            raise ValueError("липсват urls или config_key (Apprise)")
        body["urls"] = urls if isinstance(urls, str) else ",".join(urls)
        ep = f"{base}/notify"
    r = await client.post(ep, json=body)
    raise_for_status_safe(r)


# ---- нови канали: Viber, Slack, Teams, Signal, SMS, MQTT, Home Assistant ---------------

_SEV_ICON = {"info": "ℹ️", "important": "⚠️", "critical": "🚨"}


def _plain(out: Outgoing, limit: int) -> str:
    """Заглавие + текст + връзка като обикновен текст (за канали без богат формат)."""
    parts = [out.title] if out.title and out.title not in out.message else []
    parts.append(out.message)
    if out.link and out.link not in out.message:
        parts.append(out.link)
    return "\n".join(parts)[:limit]


def _recipients(v) -> list[str]:
    if isinstance(v, (list, tuple)):
        return [str(x).strip() for x in v if str(x).strip()]
    return [x.strip() for x in str(v or "").replace(";", ",").split(",") if x.strip()]


async def viber(client: httpx.AsyncClient, cfg: dict, out: Outgoing) -> None:
    """Viber бот (Public Account API). HTTP 200 не значи успех — истинският резултат е `status` в тялото."""
    tok, rcv = str(cfg.get("auth_token") or ""), str(cfg.get("receiver") or "")
    if not tok or not rcv:
        raise ValueError("липсват auth_token/receiver (Viber)")
    base = str(cfg.get("api_base") or "https://chatapi.viber.com/pa").rstrip("/")
    name = (str(cfg.get("sender_name") or "") or _app())[:28]
    r = await client.post(f"{base}/send_message", headers={"X-Viber-Auth-Token": tok},
                          json={"receiver": rcv, "min_api_version": 1, "sender": {"name": name},
                                "type": "text", "text": _plain(out, 7000)})
    check(r, "Viber")
    try:
        doc = r.json()
    except ValueError:
        raise RuntimeError("Viber: отговорът не е JSON")
    if doc.get("status") != 0:
        raise RuntimeError(f"Viber: {doc.get('status_message') or 'грешка'} (status {doc.get('status')})")


def _slack_esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


async def slack(client: httpx.AsyncClient, cfg: dict, out: Outgoing) -> None:
    """Slack incoming webhook (съвместим и с Mattermost/Rocket.Chat)."""
    url = str(cfg.get("webhook_url") or "")
    if not url:
        raise ValueError("липсва webhook_url (Slack)")
    lines = []
    if out.title:
        lines.append(f"{_SEV_ICON.get(out.severity, '')} *{_slack_esc(out.title)}*".strip())
    lines.append(_slack_esc(out.message))
    if out.link:
        lines.append(f"<{out.link}|Отвори>")
    body: dict = {"text": "\n".join(lines)[:3000]}
    for k in ("channel", "username"):
        if cfg.get(k):
            body[k] = str(cfg[k])
    r = await client.post(url, json=body)
    check(r, "Slack")


async def teams(client: httpx.AsyncClient, cfg: dict, out: Outgoing) -> None:
    """Microsoft Teams: Workflows/Power Automate webhook (Adaptive Card; по подразбиране) или
    остарелия конектор (`format: "text"` → {"text": …})."""
    url = str(cfg.get("webhook_url") or "")
    if not url:
        raise ValueError("липсва webhook_url (Teams)")
    if str(cfg.get("format") or "adaptive") == "text":
        body: dict = {"text": _plain(out, 20000)}
    else:
        color = {"critical": "Attention", "important": "Warning"}.get(out.severity, "Default")
        blocks = []
        if out.title:
            blocks.append({"type": "TextBlock", "text": out.title, "weight": "Bolder", "size": "Medium",
                           "wrap": True, "color": color})
        blocks.append({"type": "TextBlock", "text": out.message[:20000], "wrap": True})
        card: dict = {"type": "AdaptiveCard", "version": "1.4",
                      "$schema": "http://adaptivecards.io/schemas/adaptive-card.json", "body": blocks}
        if out.link:
            card["actions"] = [{"type": "Action.OpenUrl", "title": "Отвори", "url": out.link}]
        body = {"type": "message", "attachments": [{
            "contentType": "application/vnd.microsoft.card.adaptive", "contentUrl": None, "content": card}]}
    r = await client.post(url, json=body)
    check(r, "Teams")


async def signal(client: httpx.AsyncClient, cfg: dict, out: Outgoing) -> None:
    """Signal през signal-cli-rest-api (`POST /v2/send`); адресът на услугата се задава."""
    base, number = str(cfg.get("api_url") or "").rstrip("/"), str(cfg.get("number") or "")
    rcpt = _recipients(cfg.get("recipients"))
    if not base or not number or not rcpt:
        raise ValueError("липсват api_url/number/recipients (Signal)")
    headers = {"Authorization": f"Bearer {cfg['token']}"} if cfg.get("token") else {}
    r = await client.post(f"{base}/v2/send", headers=headers,
                          json={"message": _plain(out, 4000), "number": number, "recipients": rcpt})
    check(r, "Signal")


SMS_VARS = ("to", "text", "title", "from", "severity", "token")
_VAR_RX = re.compile(r"\{(\w+)\}")


def template_vars(tpl: str) -> set[str]:
    return set(_VAR_RX.findall(tpl or ""))


def fill_template(tpl: str, values: dict, mode: str) -> str:
    """Подставя {име} с подходящо кодиране: url/form → процентно, json → екраниране, raw → както е."""
    def enc(v: str) -> str:
        if mode == "url":
            return quote(v, safe="")
        if mode == "form":
            return quote_plus(v)
        if mode == "json":
            return json.dumps(v, ensure_ascii=False)[1:-1]
        return v

    def rep(m: re.Match) -> str:
        k = m.group(1)
        if k not in values:
            raise ValueError(f"непознат запълнител {{{k}}} (позволени: {', '.join(SMS_VARS)})")
        return enc(str(values[k]))

    return _VAR_RX.sub(rep, tpl)


async def sms(client: httpx.AsyncClient, cfg: dict, out: Outgoing) -> None:
    """SMS през произволен HTTP доставчик: адрес и тяло са шаблони с {to} {text} {title} {from}
    {severity} {token}. Успехът е HTTP 2xx (+ по избор `ok_contains` в отговора)."""
    url_tpl = str(cfg.get("url") or "")
    if not url_tpl:
        raise ValueError("липсва url (SMS шаблон на адреса)")
    method = str(cfg.get("method") or "POST").upper()
    max_len = int(cfg.get("max_len") or 480)
    vals = {"to": str(cfg.get("to") or ""), "text": _plain(out, max_len), "title": out.title or "",
            "from": str(cfg.get("sender") or ""), "severity": out.severity, "token": str(cfg.get("token") or "")}
    url = fill_template(url_tpl, vals, "url")
    kw: dict = {}
    headers: dict = {}
    body_tpl = str(cfg.get("body") or "")
    if body_tpl and method != "GET":
        fmt = str(cfg.get("body_format") or "form")
        kw["content"] = fill_template(body_tpl, vals, {"json": "json", "raw": "raw"}.get(fmt, "form")).encode("utf-8")
        headers["Content-Type"] = {"json": "application/json", "raw": "text/plain; charset=utf-8"}.get(
            fmt, "application/x-www-form-urlencoded")
    if cfg.get("user"):
        kw["auth"] = (str(cfg["user"]), str(cfg.get("password") or ""))
    elif cfg.get("token") and "{token}" not in url_tpl + body_tpl:
        headers["Authorization"] = f"Bearer {cfg['token']}"
    r = await client.request(method, url, headers=headers, **kw)
    check(r, "SMS")
    ok = str(cfg.get("ok_contains") or "")
    if ok and ok not in (r.text or ""):
        raise RuntimeError(f"SMS: доставчикът не потвърди (няма „{ok}“ в отговора): {snippet(r)}")


def mqtt_topic(cfg: dict, out: Outgoing) -> str:
    return str(cfg.get("topic") or "").replace("{severity}", out.severity)


async def mqtt(client: httpx.AsyncClient, cfg: dict, out: Outgoing) -> None:
    """Публикува известието в MQTT тема през изхода на продукта-домакин (`runtime.mqtt_publish`) —
    без собствена MQTT зависимост. Полезен за табла, Node-RED, Home Assistant, звънци."""
    rt = runtime.current()
    if rt.mqtt_publish is None:
        raise RuntimeError("MQTT изходът не е свързан в този продукт (runtime.mqtt_publish)")
    topic = mqtt_topic(cfg, out)
    bad = topic_problem(topic, rt)
    if bad:
        raise ValueError(bad)
    if str(cfg.get("payload") or "json") == "text":
        payload = out.message.encode("utf-8")
    else:
        doc = {"title": out.title, "message": out.message, "severity": out.severity, "topic": out.topic,
               "link": out.link, "source": rt.sender_slug, "ts": int(time.time())}
        payload = json.dumps(doc, ensure_ascii=False).encode("utf-8")
    qos = 1 if int(cfg.get("qos") or 0) == 1 else 0
    await rt.mqtt_publish(topic, payload, qos, bool(cfg.get("retain")))


def topic_problem(topic: str, rt: "runtime.Runtime | None" = None) -> str | None:
    t = (topic or "").strip()
    if not t:
        return "празна MQTT тема"
    if len(t) > 256 or t != topic or "#" in t or "+" in t or t.startswith(("$", "/")) or "\x00" in t:
        return "MQTT темата не бива да има wildcard (# +), да започва с $ или / и да е до 256 знака"
    rt = rt or runtime.current()
    if rt.mqtt_topic_check is not None:
        return rt.mqtt_topic_check(t)
    return None


async def homeassistant(client: httpx.AsyncClient, cfg: dict, out: Outgoing) -> None:
    """Home Assistant: `POST /api/services/notify/<услуга>` с дълготраен токен."""
    base, tok = str(cfg.get("url") or "").rstrip("/"), str(cfg.get("token") or "")
    service = str(cfg.get("service") or "notify")
    if not base or not tok:
        raise ValueError("липсват url/token (Home Assistant)")
    data = dict(cfg.get("data") or {}) if isinstance(cfg.get("data"), dict) else {}
    if out.link:
        data.setdefault("url", out.link)
    body: dict = {"message": _plain(Outgoing(message=out.message, link=out.link), 4000),
                  "title": out.title or _app()}
    if data:
        body["data"] = data
    r = await client.post(f"{base}/api/services/notify/{quote(service, safe='')}",
                          headers={"Authorization": f"Bearer {tok}"}, json=body)
    check(r, "Home Assistant")


ADAPTERS: dict[str, Callable[[httpx.AsyncClient, dict, Outgoing], Awaitable[None]]] = {
    "telegram": telegram, "email": email, "webhook": webhook, "whatsapp": whatsapp,
    "ntfy": ntfy, "gotify": gotify, "pushover": pushover, "discord": discord,
    "matrix": matrix, "apprise": apprise,
    "viber": viber, "slack": slack, "teams": teams, "signal": signal, "sms": sms,
    "mqtt": mqtt, "homeassistant": homeassistant,
}

# възможности (за API/UI и за capabilities колоната): `title`/`link` = адаптерът ги показва сам;
# иначе `fold()` ги слива в текста (за извикващи, които ги имат отделно — напр. /v1/ext/notify)
CAPABILITIES: dict[str, dict] = {
    "telegram": {"send": True, "inbound": True, "title": False, "link": False, "priority": False, "max_len": 4096},
    "email": {"send": True, "inbound": False, "title": True, "link": False, "priority": False, "max_len": 20000},
    "webhook": {"send": True, "inbound": False, "title": True, "link": True, "priority": False, "hmac": True},
    "whatsapp": {"send": True, "inbound": False, "title": False, "link": False, "priority": False, "max_len": 1000},
    "ntfy": {"send": True, "inbound": False, "title": True, "link": True, "priority": True, "max_len": 4096},
    "gotify": {"send": True, "inbound": False, "title": True, "link": False, "priority": True, "max_len": 10000},
    "pushover": {"send": True, "inbound": False, "title": True, "link": False, "priority": True, "max_len": 1024},
    "discord": {"send": True, "inbound": False, "title": False, "link": False, "priority": False, "max_len": 2000},
    "matrix": {"send": True, "inbound": "planned", "title": False, "link": False, "priority": False},
    "apprise": {"send": True, "inbound": False, "title": True, "link": False, "priority": True},
    "viber": {"send": True, "inbound": False, "title": True, "link": True, "priority": False, "max_len": 7000},
    "slack": {"send": True, "inbound": False, "title": True, "link": True, "priority": False, "max_len": 3000},
    "teams": {"send": True, "inbound": False, "title": True, "link": True, "priority": False, "max_len": 20000},
    "signal": {"send": True, "inbound": False, "title": True, "link": True, "priority": False, "max_len": 4000},
    "sms": {"send": True, "inbound": False, "title": True, "link": True, "priority": False, "max_len": 480},
    "mqtt": {"send": True, "inbound": False, "title": True, "link": True, "priority": False, "retain": True},
    "homeassistant": {"send": True, "inbound": False, "title": True, "link": True, "priority": False, "max_len": 4000},
}
KINDS = tuple(ADAPTERS)


def fold(kind: str, out: Outgoing) -> Outgoing:
    """Слива заглавието и връзката в текста за видове, които не ги показват сами."""
    caps = CAPABILITIES.get(kind, {})
    msg, title, link = out.message, out.title, out.link
    if title and not caps.get("title") and title not in msg:
        msg = f"{title}\n{msg}"
    if link and not caps.get("link") and link not in msg:
        msg = f"{msg}\n{link}"
    return replace(out, message=msg, link=link if caps.get("link") else None)


async def deliver(client: httpx.AsyncClient, kind: str, cfg: dict, out: Outgoing) -> None:
    fn = ADAPTERS.get(kind)
    if fn is None:
        raise ValueError(f"непознат вид канал {kind!r}")
    await fn(client, cfg or {}, out)
