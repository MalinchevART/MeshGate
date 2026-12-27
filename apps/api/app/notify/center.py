"""Известия: общите помощници — човешки грешки, получател, готов списък
„Кажи ми, когато…“ (прости правила отгоре на автоматизацията) и здравето на системата."""

from __future__ import annotations

import json
import re
import time
from urllib.parse import urlparse

# ------------------------------------------------------------------ грешки на човешки език

_ERR_RULES: list[tuple[re.Pattern, str]] = [
    (re.compile(r"Viber: .*status (5|6|7|8)\b|receiverNotSubscribed|NotSubscribed", re.I), "Viber: получателят не е абониран за бота или ID-то е грешно — той трябва първо да отвори бота."),
    (re.compile(r"Viber: .*status (2|3)\b|invalid auth token|invalidAuthToken", re.I), "Viber: токенът на бота е грешен или ботът е деактивиран."),
    (re.compile(r"no_service|invalid_token|channel_not_found|channel_is_archived", re.I), "Slack отказа адреса на webhook-а — създай нов Incoming Webhook и го въведи отново."),
    (re.compile(r"MQTT изходът не е свързан|няма връзка с брокера", re.I), "Няма връзка с MQTT брокера на продукта — каналът „MQTT тема“ не може да публикува сега."),
    (re.compile(r"SMS: .*(не потвърди|ok_contains)", re.I), "SMS доставчикът не потвърди изпращането — провери номера, кредита и шаблона на заявката."),
    (re.compile(r"chat not found|chat_id", re.I), "Telegram не намира този чат — провери chat_id и дали си написал първо на бота."),
    (re.compile(r"bot was blocked|forbidden: bot", re.I), "Ботът е блокиран или няма право да пише в чата."),
    (re.compile(r"\b401\b|unauthori[sz]ed|invalid token|bad credentials", re.I), "Доставчикът отказа достъп — токенът/ключът е грешен или изтекъл."),
    (re.compile(r"\b403\b|forbidden", re.I), "Доставчикът забрани заявката (403) — нямаш право или ключът е за друго."),
    (re.compile(r"\b404\b|not found", re.I), "Адресът не е намерен (404) — провери URL, тема или идентификатор."),
    (re.compile(r"\b429\b|too many requests|rate.?limit", re.I), "Доставчикът ограничава заявките (429) — опитай по-късно."),
    (re.compile(r"\b5\d\d\b|bad gateway|service unavailable", re.I), "Доставчикът има проблем от своя страна (5xx) — не е от настройките ти."),
    (re.compile(r"timeout|timed out", re.I), "Доставчикът не отговори навреме — мрежата или услугата е недостъпна."),
    (re.compile(r"connection refused|connecterror|errno 111|all connection attempts failed", re.I), "Връзката е отказана — на този адрес и порт никой не слуша."),
    (re.compile(r"name or service not known|nodename|getaddrinfo|temporary failure in name", re.I), "Името на сървъра не се разпознава (DNS) — грешен хост или няма интернет."),
    (re.compile(r"ssl|certificate", re.I), "Проблем със сертификата (SSL) на отсрещната страна."),
    (re.compile(r"smtp|535|authentication", re.I), "Пощенският сървър отказа вход или връзка — провери SMTP настройките в deploy/.env."),
    (re.compile(r"apikey|api key", re.I), "Ключът (apikey) не е приет от доставчика."),
]


def humanize_error(raw: str | None) -> str:
    """Кратко обяснение на български; суровият текст остава в скоби."""
    raw = (raw or "").strip() or "(празна грешка — обикновено изтекло време)"
    for rx, text in _ERR_RULES:
        if rx.search(raw):
            return f"{text} [{raw[:160]}]"
    return f"Изпращането не успя: {raw[:200]}"


# ------------------------------------------------------------------ получател (без тайни)

def recipient_of(kind: str | None, cfg: dict) -> str | None:
    cfg = cfg or {}
    try:
        if kind == "telegram":
            return f"чат {cfg.get('chat_id')}" if cfg.get("chat_id") else None
        if kind == "email":
            return str(cfg.get("to") or "") or None
        if kind in ("webhook", "gotify", "apprise"):
            u = urlparse(str(cfg.get("url") or ""))
            return f"{u.hostname}{':' + str(u.port) if u.port else ''}{u.path}"[:120] if u.hostname else None
        if kind == "whatsapp":
            ph = str(cfg.get("phone") or "")
            return ph[:4] + "…" + ph[-2:] if len(ph) > 6 else ph or None
        if kind == "ntfy":
            return f"тема {cfg.get('topic')}" if cfg.get("topic") else None
        if kind == "pushover":
            return "потребител pushover"
        if kind == "discord":
            return "discord webhook"
        if kind == "matrix":
            return str(cfg.get("room_id") or "") or None
        if kind == "viber":
            r = str(cfg.get("receiver") or "")
            return f"Viber {r[:4]}…" if r else None
        if kind in ("slack", "teams"):
            return f"{kind} webhook"
        if kind == "signal":
            rc = cfg.get("recipients")
            first = (rc[0] if isinstance(rc, list) and rc else str(rc or "").split(",")[0]).strip()
            return f"Signal {first[:4]}…{first[-2:]}" if len(first) > 6 else (first or None)
        if kind == "sms":
            ph = str(cfg.get("to") or "")
            return ph[:4] + "…" + ph[-2:] if len(ph) > 6 else ph or None
        if kind == "mqtt":
            return f"тема {cfg.get('topic')}" if cfg.get("topic") else None
        if kind == "homeassistant":
            h = urlparse(str(cfg.get("url") or "")).hostname
            return f"{h} · notify.{cfg.get('service') or 'notify'}" if h else None
    except Exception:
        return None
    return None


# ------------------------------------------------------------------ „Кажи ми, когато…“

# key → (заглавие, подсказка, тригер, условия, важност, шаблон, пауза между две известия в секунди)
SIMPLE_ALERTS: dict[str, dict] = {
    "critical": dict(title="има критично събитие", hint="слаба батерия, мълчащ възел, мъртви букви, оградата на зона…",
                     trigger={"kind": "critical.opened", "params": {}}, severity="critical",
                     template="🚨 Критично: {kind_label} — {text}", cooldown=0),
    "new_gateway": dict(title="се появи нов гейт", hint="гейт, който не е бил виждан досега, започва да праща трафик",
                        trigger={"kind": "gateway.new", "params": {}}, severity="important",
                        template="📡 Нов гейт в мрежата: {gateway}", cooldown=0),
    "gateway_silent": dict(title="гейт замълчи", hint="гейт, който преди е говорел, спира да праща",
                           trigger={"kind": "anomaly.gateway_silent", "params": {}}, severity="important",
                           template="🔇 Гейт замълчал: {culprit_name} — {explain}", cooldown=1800),
    "bridge_down": dict(title="мост падне", hint="мостът към друг брокер се влоши или спре",
                        trigger={"kind": "anomaly.bridge_degraded", "params": {}}, severity="critical",
                        template="🌉 Мост с проблем: {culprit_name} — {explain}", cooldown=900),
    "flood": dict(title="има наводнение от нод", hint="един нод залива мрежата с пакети",
                  trigger={"kind": "anomaly.flood", "params": {}}, severity="important",
                  template="🌊 Наводнение: {culprit_name} — {explain}", cooldown=1800),
    "gateway_deaf": dict(title="гейт оглушал", hint="гейтът пише, но почти не чува съседите си",
                         trigger={"kind": "anomaly.gateway_deaf", "params": {}}, severity="important",
                         template="🙉 Гейт оглушал: {culprit_name} — {explain}", cooldown=3600),
    "unknown_node": dict(title="се появи непознат възел", hint="възел, който не е бил виждан досега",
                         trigger={"kind": "node.new", "params": {}}, severity="info",
                         template="🆕 Непознат възел: {name} ({node_id}) през {gateway_name}", cooldown=0),
    "backup_failed": dict(title="бекъпът не мине", hint="нощният или ръчният бекъп е пропаднал или архивът е лош",
                          trigger={"kind": "backup.failed", "params": {}}, severity="critical",
                          template="💾 Бекъпът не мина: {text}", cooldown=3600),
}

RULE_PREFIX = "Известие: "


def rule_name(key: str) -> str:
    return RULE_PREFIX + SIMPLE_ALERTS[key]["title"]


# кое известие за какво устройство е: само тези могат да се ограничат до избрани
DEVICE_KIND = {"gateway_silent": "gateway", "gateway_deaf": "gateway", "bridge_down": "bridge"}


def build_rule(key: str, channel_ids: list[str], quiet_start: str | None, quiet_end: str | None,
               device_ids: list[str] | None = None) -> dict:
    a = SIMPLE_ALERTS[key]
    conds = []
    # критичното минава винаги, и през тихите часове: спряното известие не идва по-късно
    if a["severity"] != "critical" and quiet_start and quiet_end and quiet_start != quiet_end:
        # тихи часове = извън прозореца [край → начало]
        conds.append({"field": "time", "op": "in_window", "value": {"start": quiet_end, "end": quiet_start}})
    if device_ids and key in DEVICE_KIND:
        conds.append({"field": "culprit_id", "op": "in", "value": list(device_ids)})
    return {
        "name": rule_name(key),
        "description": f"Кажи ми, когато {a['title']} (управлява се от Известия → Кажи ми, когато…)",
        "trigger": a["trigger"], "conditions": conds,
        "actions": [{"type": "notify", "params": {"channel_id": c, "severity": a["severity"], "template": a["template"]}}
                    for c in channel_ids],
        "limits": {"cooldown_s": a["cooldown"], "max_fires_per_min": 30},
    }


_HHMM = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")


def valid_hhmm(s: str | None) -> bool:
    return s is None or s == "" or bool(_HHMM.match(s))


def synthetic_event_vars(key: str, device_ids: list[str] | None = None) -> dict:
    """Изкуствено събитие за „Пробвай правилото“ — същите полета като истинското."""
    a = SIMPLE_ALERTS[key]
    base = {"text": "ПРОБА — изкуствено събитие, нищо реално не се е случило", "severity": a["severity"],
            "name": "проба", "_simulated": True}
    k = a["trigger"]["kind"]
    if k.startswith("anomaly."):
        base.update(anomaly_kind=k.split(".", 1)[1], kind_label="проба", state="open", score=9.9,
                    explain="изкуствено събитие от бутона „Пробвай“", culprit_type="gateway",
                    culprit_id=(device_ids or ["!0000test"])[0], culprit_name="ПРОБА-гейт", subject="проба",
                    anomaly_id="sim-" + key, _subject={"type": "gateway", "id": "!0000test", "name": "ПРОБА-гейт"})
    elif k == "critical.opened":
        base.update(critical_kind="battery", kind_label="слаба батерия (проба)", event_key="sim:" + key, value=5)
    elif k == "gateway.new":
        base.update(gateway="!0000test", text="гейт !0000test")
    elif k == "node.new":
        base.update(name="ПРОБА-възел", gateway="!0000test", gateway_name="ПРОБА-гейт")
    return base


# ------------------------------------------------------------------ здраве на системата

async def health(pool, automation=None, notify=None) -> dict:
    r = await pool.fetchrow(
        "SELECT count(*) FILTER (WHERE status='sent') AS sent,"
        " count(*) FILTER (WHERE status='failed') AS failed,"
        " count(*) FILTER (WHERE status='skipped') AS skipped"
        " FROM notification_log WHERE ts > now() - interval '24 hours' AND topic <> 'meshgate/test'")
    ch = await pool.fetch(
        "SELECT name, enabled, last_ok_at, last_error, last_error_at, last_test_at, last_test_ok FROM notification_channels")
    unchecked = [c["name"] for c in ch if c["enabled"] and c["last_ok_at"] is None and c["last_test_at"] is None]
    failing = [c["name"] for c in ch if c["enabled"] and c["last_error"]]
    mode = getattr(automation, "mode", "legacy") if automation is not None else "legacy"
    leader = "automation/service.py" if mode == "new" else "notify/engine.py"
    simple_on = await pool.fetchval("SELECT count(*) FROM simple_alerts WHERE enabled")
    failed = int(r["failed"] or 0)
    sent = int(r["sent"] or 0)
    level = "ok"
    if failing or failed:
        level = "warn"
    if ch and not [c for c in ch if c["enabled"]]:
        level = "warn"
    return {
        "sent_24h": sent, "failed_24h": failed, "skipped_24h": int(r["skipped"] or 0),
        "channels": len(ch), "channels_enabled": len([c for c in ch if c["enabled"]]),
        "unchecked": unchecked, "failing": failing, "simple_enabled": int(simple_on or 0),
        "engine": {"mode": mode, "leader": leader,
                   "note": ("Водещ за известията по MQTT теми е старият двигател (notify/engine.py); новият "
                            "(automation/service.py) работи в сянка за тях и самостоятелно води всички правила "
                            "„Кажи ми, когато…“ и ръчните правила." if mode == "legacy" else
                            "Водещ е новият двигател (automation/service.py); старият е спрян за темите.")},
        "level": level, "at": time.time(),
    }
