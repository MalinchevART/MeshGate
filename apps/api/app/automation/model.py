"""Pydantic модел на правило за автоматизация (08 §2). Wire форматът е snake_case.

Валидацията има две нива:
 • Pydantic (форма) → 422 при запис;
 • `validate_rule()` (семантика) → списък грешки/предупреждения: anomaly.* е placeholder, mqtt.publish в msh/ е
   забранен (downlink firewall), cron/интервал/праг имат смислени граници."""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from ..policy.downlink import downlink_channel, probe
from ..routing.model import PayloadTerm
from .cron import CronError, parse_cron

# --- тригери ------------------------------------------------------------------
TRIGGER_KINDS = (
    "mesh.text", "mesh.telemetry", "mesh.position",
    "node.new", "node.silent", "node.renamed", "node.identity_changed",
    "critical.opened", "critical.resolved",
    "anomaly.flood", "anomaly.misconfig_gw", "anomaly.spoof",   # Ф7: нова аномалия (AnalyticsEngine)
    "anomaly.gateway_silent", "anomaly.bridge_degraded", "anomaly.unknown_port", "anomaly.gateway_deaf",
    "anomaly.resolved",                       # Ф7: аномалията е затворена (авто/ръчно)
    "anomaly.spike", "anomaly.drop",          # псевдоними: spike = flood; drop = gateway_silent | bridge_degraded
    "bridge.guard", "gateway.down", "schedule", "hook",
    "mqtt.topic",                             # вътрешен: паритет с темите на известията
    "nm.event",                               # Център: събитие nm.event.v1 от продукт на комплекта
    "gateway.new",                            # нов гейт се появи в трафика (Известия: „Кажи ми, когато…“)
    "backup.failed",                          # бекъпът не мина (cron или ръчно)
)
NM_SEVERITIES = ("info", "warn", "critical")
POLLED_KINDS = ("node.silent", "bridge.guard", "gateway.down")
PLACEHOLDER_TRIGGERS: tuple = ()          # от Ф7 anomaly.* са вързани към net_anomalies
ANOMALY_KINDS = ("flood", "misconfig_gw", "spoof", "gateway_silent", "bridge_degraded", "unknown_port", "gateway_deaf")

TELEMETRY_METRICS = ("battery", "voltage", "temperature", "channel_util", "snr", "rssi")

# --- условия -------------------------------------------------------------------
COND_OPS = ("eq", "ne", "gt", "gte", "lt", "lte", "contains", "exists", "in", "in_window")
# известни полета (в events.py): други имена също са допустими (param.*, state_*),
# но неизвестно име без `.`/`_` префикс се отбелязва като предупреждение
KNOWN_FIELDS = (
    "hops", "snr", "rssi", "via_mqtt", "role", "hw_model", "channel", "gateway",
    "gateway_name", "bridge", "battery", "voltage", "temperature", "channel_util",
    "text", "node_id", "long_name", "short_name", "name", "lat", "lng", "zone",
    "value", "threshold", "time", "portnum", "tags", "topic", "severity", "origin",
    "critical_kind", "nodes_online", "name_quality",
    "product", "instance", "type", "title", "subject_id", "subject_name", "event_id", "data",  # nm.event
    "anomaly_kind", "anomaly_id", "score", "explain", "culprit_type", "culprit_id", "culprit_name", "state",  # Ф7
    "reason", "auto",
)

# --- действия ------------------------------------------------------------------
ACTION_TYPES = (
    "notify", "webhook", "mqtt.publish", "tag_node", "set_state",
    "escalate",     # placeholder (P2, A6)
)
SEVERITIES = ("info", "important", "critical")


class Trigger(BaseModel):
    kind: str
    # параметри по вид (виж validate_rule): metric/op/threshold/hysteresis,
    # zone/mode, hours, cron/every_s, hook_id, topic_pattern, guard/gt …
    params: dict[str, Any] = Field(default_factory=dict)

    @field_validator("kind")
    @classmethod
    def _kind(cls, v: str) -> str:
        if v not in TRIGGER_KINDS:
            raise ValueError(f"непознат тригер {v!r} (позволени: {', '.join(TRIGGER_KINDS)})")
        return v


class Condition(BaseModel):
    field: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z_][A-Za-z0-9_.]*$")
    op: str
    value: Any = None

    @field_validator("op")
    @classmethod
    def _op(cls, v: str) -> str:
        if v not in COND_OPS:
            raise ValueError(f"непознат оператор {v!r} (позволени: {', '.join(COND_OPS)})")
        return v


class Action(BaseModel):
    type: str
    # notify: channel_id, severity, template, title, gate, legacy
    # webhook: url, template, secret_channel_id, allow_internal
    # mqtt.publish: topic, template, qos, retain
    # tag_node: tag, remove | set_state: key, value
    params: dict[str, Any] = Field(default_factory=dict)

    @field_validator("type")
    @classmethod
    def _type(cls, v: str) -> str:
        if v not in ACTION_TYPES:
            raise ValueError(f"непознато действие {v!r} (позволени: {', '.join(ACTION_TYPES)})")
        return v


class Limits(BaseModel):
    cooldown_s: int = Field(default=0, ge=0, le=7 * 86400)       # на (правило, нод)
    max_fires_per_min: int = Field(default=30, ge=1, le=600)      # на правило
    max_chain_depth: int = Field(default=2, ge=0, le=2)
    dry_run: bool = False


class RuleDefinition(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    description: str | None = Field(default=None, max_length=500)
    enabled: bool = False
    trigger: Trigger
    conditions: list[Condition] = Field(default_factory=list, max_length=16)
    actions: list[Action] = Field(min_length=1, max_length=8)
    limits: Limits = Field(default_factory=Limits)

    @model_validator(mode="after")
    def _shape(self) -> "RuleDefinition":
        return self


# --------------------------------------------------------------------------------
# семантична валидация
# --------------------------------------------------------------------------------

_HHMM = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")


def _num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def check_topic(topic: str) -> str | None:
    """mqtt.publish: никога към радиото (downlink) и никога в msh/ изобщо."""
    t = (topic or "").strip()
    if not t:
        return "празна тема"
    if t.startswith(("msh/", "$")) or t == "msh" or "#" in t or "+" in t:
        return "mqtt.publish към msh/… (и към $-теми, wildcard) е забранен — downlink firewall"
    if downlink_channel(t)[0] or downlink_channel(probe(t))[0]:
        return "темата е downlink към радиото — забранена"
    return None


def validate_trigger(t: Trigger) -> tuple[list[str], list[str]]:
    errs: list[str] = []
    warns: list[str] = []
    p, k = t.params, t.kind
    if k == "mesh.telemetry":
        m = p.get("metric")
        if m not in TELEMETRY_METRICS:
            errs.append(f"trigger.metric трябва да е един от {', '.join(TELEMETRY_METRICS)}")
        if p.get("op", "lt") not in ("lt", "lte", "gt", "gte"):
            errs.append("trigger.op трябва да е lt|lte|gt|gte")
        if not _num(p.get("threshold")):
            errs.append("trigger.threshold е задължително число")
        h = p.get("hysteresis", 0)
        if not _num(h) or h < 0:
            errs.append("trigger.hysteresis трябва да е число ≥ 0")
        if p.get("mode", "edge") not in ("edge", "level"):
            errs.append("trigger.mode трябва да е edge|level")
    elif k == "mesh.position":
        z = p.get("zone")
        if not isinstance(z, dict) or not all(_num(z.get(x)) for x in ("lat", "lng", "radius_m")) \
                or z.get("radius_m", 0) <= 0:
            errs.append("trigger.zone = {lat, lng, radius_m>0, name?} е задължително")
        if p.get("mode", "leave") not in ("enter", "leave"):
            errs.append("trigger.mode трябва да е enter|leave")
    elif k == "node.silent":
        h = p.get("hours", 12)
        if not _num(h) or not 0.1 <= h <= 24 * 30:
            errs.append("trigger.hours трябва да е между 0.1 и 720")
    elif k in ("critical.opened", "critical.resolved"):
        ck = p.get("critical_kind")
        if ck is not None and ck not in ("battery", "deadletter", "silence", "geofence", "system"):
            errs.append("trigger.critical_kind: battery|deadletter|silence|geofence|system")
    elif k in PLACEHOLDER_TRIGGERS:
        warns.append(f"{k} е placeholder — правилото няма да се задейства")
    elif k == "anomaly.resolved":
        ak = p.get("anomaly_kind")
        if ak is not None and ak not in ANOMALY_KINDS:
            errs.append("trigger.anomaly_kind: " + "|".join(ANOMALY_KINDS))
    elif k.startswith("anomaly."):
        ms = p.get("min_score")
        if ms is not None and (not _num(ms) or ms < 0):
            errs.append("trigger.min_score трябва да е число ≥ 0")
    elif k == "bridge.guard":
        if not isinstance(p.get("guard"), str) or not p.get("guard"):
            errs.append("trigger.guard е задължително (име на защита, напр. echo)")
        if not _num(p.get("gt")) or p.get("gt", -1) < 0:
            errs.append("trigger.gt е задължително число ≥ 0 (брой в прозореца)")
        w = p.get("window_min", 5)
        if not _num(w) or not 1 <= w <= 60:
            errs.append("trigger.window_min трябва да е 1–60")
        if p.get("verdict", "block") not in ("block", "would_block"):
            errs.append("trigger.verdict трябва да е block|would_block")
    elif k == "gateway.down":
        m = p.get("minutes", 10)
        if not _num(m) or not 1 <= m <= 24 * 60:
            errs.append("trigger.minutes трябва да е 1–1440")
    elif k == "schedule":
        cron, every = p.get("cron"), p.get("every_s")
        if bool(cron) == bool(every):
            errs.append("schedule иска точно едно от cron (5 полета) или every_s")
        elif cron:
            try:
                parse_cron(str(cron))
            except CronError as exc:
                errs.append(f"trigger.cron: {exc}")
        else:
            if not _num(every) or not 60 <= every <= 7 * 86400:
                errs.append("trigger.every_s трябва да е между 60 и 604800")
    elif k == "hook":
        if not re.match(r"^[a-z0-9][a-z0-9_-]{2,39}$", str(p.get("hook_id") or "")):
            errs.append("trigger.hook_id е задължително (a-z0-9_-, 3–40 знака)")
    elif k == "mqtt.topic":
        if not isinstance(p.get("topic_pattern"), str) or not p["topic_pattern"]:
            errs.append("trigger.topic_pattern е задължително")
    elif k == "nm.event":
        # филтри (всички по желание): product, instance, type (glob, напр. link.*), severity
        # (минимална: info < warn < critical) или severities (списък)
        for key in ("product", "instance", "type"):
            v = p.get(key)
            if v is not None and (not isinstance(v, str) or not re.match(r"^[A-Za-z0-9_.*?\-]{1,96}$", v)):
                errs.append(f"trigger.{key}: низ (a-z 0-9 _ . - и * ?)")
        sev = p.get("severity")
        if sev is not None and sev not in NM_SEVERITIES:
            errs.append("trigger.severity: info|warn|critical (минимална тежест)")
        sevs = p.get("severities")
        if sevs is not None and (not isinstance(sevs, list) or not sevs or any(x not in NM_SEVERITIES for x in sevs)):
            errs.append("trigger.severities: непразен списък от info|warn|critical")
        if not any(p.get(x) for x in ("product", "type", "severity", "severities")):
            warns.append("nm.event без филтри ще се задейства от всяко събитие на комплекта")
    return errs, warns


def validate_condition(c: Condition) -> list[str]:
    errs: list[str] = []
    if c.op == "in_window":
        v = c.value
        s, e = (v.get("start"), v.get("end")) if isinstance(v, dict) else (None, None)
        if isinstance(v, str) and "-" in v:
            s, e = [x.strip() for x in v.split("-", 1)]
        if not (isinstance(s, str) and isinstance(e, str) and _HHMM.match(s) and _HHMM.match(e)):
            errs.append(f"условие {c.field}: in_window иска {{start:'HH:MM', end:'HH:MM'}} или 'HH:MM-HH:MM'")
    elif c.op == "in":
        if not isinstance(c.value, list) or not c.value:
            errs.append(f"условие {c.field}: in иска непразен списък")
    elif c.op in ("gt", "gte", "lt", "lte") and not _num(c.value):
        errs.append(f"условие {c.field}: {c.op} иска число")
    return errs


def validate_action(a: Action, i: int) -> tuple[list[str], list[str]]:
    errs: list[str] = []
    warns: list[str] = []
    p, n = a.params, f"действие {i + 1} ({a.type})"
    if a.type == "notify":
        if not p.get("channel_id"):
            errs.append(f"{n}: channel_id е задължително")
        if p.get("severity", "info") not in SEVERITIES:
            errs.append(f"{n}: severity трябва да е info|important|critical")
    elif a.type == "webhook":
        u = str(p.get("url") or "")
        if not u.startswith(("http://", "https://")) and not p.get("secret_channel_id"):
            errs.append(f"{n}: url (http/https) е задължителен")
    elif a.type == "mqtt.publish":
        bad = check_topic(str(p.get("topic") or ""))
        if bad:
            errs.append(f"{n}: {bad}")
        if p.get("qos", 0) not in (0, 1, 2):
            errs.append(f"{n}: qos 0–2")
    elif a.type == "tag_node":
        if not re.match(r"^[\w.-]{1,32}$", str(p.get("tag") or "")):
            errs.append(f"{n}: tag е задължителен (до 32 знака)")
    elif a.type == "set_state":
        if not re.match(r"^[\w.-]{1,48}$", str(p.get("key") or "")):
            errs.append(f"{n}: key е задължителен")
    elif a.type == "escalate":
        warns.append(f"{n}: placeholder (P2/A6) — не прави нищо")
    return errs, warns


def validate_rule(rule: RuleDefinition) -> dict:
    """→ {valid, errors[], warnings[]}. Мутира нищо."""
    errs, warns = validate_trigger(rule.trigger)
    for c in rule.conditions:
        errs.extend(validate_condition(c))
        base = c.field.split(".")[0]
        if base not in KNOWN_FIELDS and not base.startswith(("param", "state", "_")):
            warns.append(f"условие: непознато поле {c.field!r} — ще пасне само ако събитието го носи")
    for i, a in enumerate(rule.actions):
        e, w = validate_action(a, i)
        errs.extend(e)
        warns.extend(w)
    if rule.limits.max_chain_depth > 2:
        errs.append("max_chain_depth ≤ 2")
    return {"valid": not errs, "errors": errs, "warnings": warns}


def condition_term(c: Condition) -> PayloadTerm | None:
    """Условие → routing PayloadTerm (еднакви оператори с routing/match.py).
    Стойността на полето се подава като {"v": стойност} (плосък речник, без
    вложени пътища — „param.x“ е ключ, не път); in/in_window са в engine.py."""
    if c.op in ("in", "in_window"):
        return None
    return PayloadTerm(path="$.v", op=c.op, value=c.value)


Severity = Literal["info", "important", "critical"]
