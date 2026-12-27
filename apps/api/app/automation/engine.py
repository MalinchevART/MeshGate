"""Чистото ядро на автоматизацията: Тригер → Условия → Лимити → Планирани действия.
Без I/O и без часовник (now се подава) — всичко се тества на единица.

Състоянието на правилото е `RuleState`: по нод {armed, last_fire, inside, …} и
плъзгащ прозорец на задействанията (max_fires_per_min)."""

from __future__ import annotations

import datetime as dt
import re
from collections import deque
from dataclasses import dataclass, field
from typing import Any

from ..bridge.rules import mqtt_match
from ..critical import haversine_m
from ..notify.engine import SEVERITY_RANK, in_quiet_hours, render_message
from ..routing.match import term_matches
from .events import AutoEvent
from .model import Condition, Limits, condition_term
from .template import Rendered, render

# --- шаблони по подразбиране (когато action.params.template липсва) ----------------
DEFAULT_TEMPLATES = {
    "mesh.text": "💬 {name}: {text}",
    "mesh.telemetry": "📊 {name}: {metric} {value} (праг {threshold})",
    "mesh.position": "📍 {name} — {zone} ({value} m)",
    "node.new": "🆕 Нов възел: {name} ({node_id})",
    "gateway.new": "📡 Нов гейт в мрежата: {gateway}",
    "backup.failed": "💾 Бекъпът не мина: {text}",
    "node.silent": "🔇 {name} мълчи от {value} ч (праг {threshold} ч)",
    "node.renamed": "✏️ {node_id} вече е „{name}“ (беше „{old_name}“)",
    "node.identity_changed": "🔑 Нов ключ за {name} ({node_id}) — проверете идентичността",
    "critical.opened": "🚨 {kind_label}: {name} {value}",
    "critical.resolved": "✅ Приключи: {kind_label} {name}",
    "bridge.guard": "🛡 Защита {metric} на моста: {value} за {threshold}",
    "gateway.down": "📡 Гейтът {name} мълчи от {value} мин",
    "schedule": "⏰ {rule_name} · {date} {time}",
    "hook": "🔔 Hook {rule_name}: {text}",
    "mqtt.topic": "{topic}: {text}",
    "nm.event": "[{product}] {type}: {title}",
    "anomaly": "🛰 Аномалия ({kind_label}): {explain}",
    "anomaly.resolved": "✅ Аномалията приключи ({kind_label}): {culprit_name}",
}
NM_SEV_RANK = {"info": 0, "warn": 1, "critical": 2}


@dataclass
class RuleState:
    nodes: dict[str, dict] = field(default_factory=dict)
    fires: deque = field(default_factory=deque)     # времена на задействания (≤60 s)
    dirty: set[str] = field(default_factory=set)    # нодове с променено състояние
    last_skip_log: dict[str, float] = field(default_factory=dict)

    def node(self, key: str) -> dict:
        return self.nodes.setdefault(key, {})


@dataclass
class CompiledRule:
    id: str
    name: str
    enabled: bool
    origin: str
    kind: str
    params: dict
    conditions: list[Condition]
    actions: list[dict]            # [{"type":..., "params":{...}}]
    limits: Limits
    channel_ref: str | None = None
    description: str | None = None

    @classmethod
    def from_row(cls, r: dict) -> "CompiledRule":
        import json as _j

        def js(v, default):
            if isinstance(v, str):
                try:
                    return _j.loads(v)
                except ValueError:
                    return default
            return v if v is not None else default

        trig = js(r["trigger"], {})
        return cls(
            id=str(r["id"]), name=r["name"], enabled=bool(r["enabled"]), origin=r.get("origin") or "user",
            kind=trig.get("kind", ""), params=trig.get("params") or {},
            conditions=[Condition.model_validate(c) for c in js(r["conditions"], [])],
            actions=[{"type": a.get("type"), "params": a.get("params") or {}} for a in js(r["actions"], [])],
            limits=Limits.model_validate(js(r.get("limits"), {})),
            channel_ref=str(r["channel_ref"]) if r.get("channel_ref") else None,
            description=r.get("description"))


@dataclass
class Decision:
    rule_id: str
    status: str            # fired | dry_run | shadow | skipped | nomatch | error
    reason: str = ""
    steps: list[dict] = field(default_factory=list)
    actions: list[dict] = field(default_factory=list)     # планирани действия
    vars: dict = field(default_factory=dict)
    node_key: str = "*"
    log: bool = False      # да се запише ли в журнала (nomatch никога)

    @property
    def fired(self) -> bool:
        return self.status in ("fired", "dry_run", "shadow")


# ---------------------------------------------------------------------------------
# условия
# ---------------------------------------------------------------------------------

def _hhmm(s: str) -> int:
    h, m = s.split(":")
    return int(h) * 60 + int(m)


def in_window(now_hhmm: str, spec: Any) -> bool:
    if isinstance(spec, dict):
        s, e = spec.get("start"), spec.get("end")
    else:
        s, e = [x.strip() for x in str(spec).split("-", 1)]
    t, a, b = _hhmm(now_hhmm), _hhmm(s), _hhmm(e)
    return a <= t < b if a <= b else (t >= a or t < b)


def eval_condition(c: Condition, v: dict) -> tuple[bool, str]:
    val = v.get(c.field)
    if c.op == "in_window":
        t = v.get("time") if c.field == "time" else val
        t = t if isinstance(t, str) and re.match(r"^\d{1,2}:\d{2}", t) else v.get("time", "00:00")
        ok = in_window(t[:5].zfill(5), c.value)
        return ok, f"{c.field}({t}) в прозорец {c.value}"
    if c.op == "in":
        ok = val in c.value or (isinstance(val, str) and val.lower() in [str(x).lower() for x in c.value])
        return ok, f"{c.field}({val!r}) in {c.value}"
    doc = {"v": val} if val is not None else {}
    term = condition_term(c)
    ok, why = term_matches(term, doc)
    return ok, why.replace("$.v", c.field)


# ---------------------------------------------------------------------------------
# тригери
# ---------------------------------------------------------------------------------

@dataclass
class TrigResult:
    matched: bool
    reason: str = ""
    extra: dict = field(default_factory=dict)        # value/threshold/zone/metric …
    commit: dict | None = None                       # промени по нод-състоянието при fire/consume
    track: dict | None = None                        # безусловно проследяване (напр. inside)


def _crossed(op: str, v: float, thr: float) -> bool:
    return {"lt": v < thr, "lte": v <= thr, "gt": v > thr, "gte": v >= thr}[op]


def match_telemetry(p: dict, ev: AutoEvent, ns: dict) -> TrigResult:
    metric, op = p["metric"], p.get("op", "lt")
    v = ev.vars.get(metric)
    if not isinstance(v, (int, float)) or isinstance(v, bool):
        return TrigResult(False, f"{metric} липсва")
    thr, hyst, mode = float(p["threshold"]), float(p.get("hysteresis", 0) or 0), p.get("mode", "edge")
    extra = {"metric": metric, "value": v, "threshold": thr}
    crossed = _crossed(op, v, thr)
    if mode == "level":
        return TrigResult(crossed, f"{metric}={v} {op} {thr}", extra)
    armed = ns.get("armed", True)
    if armed:
        if crossed:
            return TrigResult(True, f"{metric}={v} {op} {thr}: прагът е прекосен", extra, commit={"armed": False})
        return TrigResult(False, f"{metric}={v}: не е под/над прага", extra)
    # разоръжен: пак ли е „чисто" отвъд прага + хистерезис?
    back = (v - thr >= hyst) if op in ("lt", "lte") else (thr - v >= hyst)
    if not crossed and back:
        return TrigResult(False, f"{metric}={v}: върнато извън хистерезиса ({hyst}) — ново прекосяване ще задейства",
                          extra, track={"armed": True})
    return TrigResult(False, f"{metric}={v}: още разоръжено (хистерезис {hyst})", extra)


def match_position(p: dict, ev: AutoEvent, ns: dict) -> TrigResult:
    lat, lng = ev.vars.get("lat"), ev.vars.get("lng")
    if lat is None or lng is None:
        return TrigResult(False, "без позиция")
    z = p["zone"]
    d = haversine_m(lat, lng, float(z["lat"]), float(z["lng"]))
    inside = d <= float(z["radius_m"])
    prev = ns.get("inside")
    extra = {"zone": z.get("name") or "зона", "value": round(d), "threshold": round(float(z["radius_m"]))}
    mode = p.get("mode", "leave")
    fire = prev is not None and ((mode == "leave" and prev and not inside)
                                 or (mode == "enter" and (not prev) and inside))
    return TrigResult(fire, f"{'вътре' if inside else 'извън'} зоната ({round(d)} m); преди: {prev}",
                      extra, track={"inside": inside})


def match_trigger(rule: CompiledRule, ev: AutoEvent, ns: dict) -> TrigResult:
    k, p = rule.kind, rule.params
    if k == "mqtt.topic":
        if ev.kind != "mqtt.topic":
            return TrigResult(False)
        ok = bool(ev.topic) and mqtt_match(p["topic_pattern"], ev.topic)
        return TrigResult(ok, f"тема {ev.topic} ~ {p['topic_pattern']}")
    if ev.kind != k:
        return TrigResult(False)
    if ev.target_rule and ev.target_rule != rule.id:
        return TrigResult(False)
    nodes = p.get("nodes")
    if nodes and ev.node_id and ev.node_id.lower() not in [str(n).lower() for n in nodes]:
        return TrigResult(False, "нод извън списъка")
    if k == "mesh.telemetry":
        return match_telemetry(p, ev, ns)
    if k == "mesh.position":
        return match_position(p, ev, ns)
    if k in ("critical.opened", "critical.resolved"):
        ck = p.get("critical_kind")
        if ck and ev.vars.get("critical_kind") != ck:
            return TrigResult(False, "друг вид критично събитие")
    if k == "hook" and ev.vars.get("hook_id") != p.get("hook_id"):
        return TrigResult(False)
    if k.startswith("anomaly."):
        if k == "anomaly.resolved":
            ak = p.get("anomaly_kind")
            if ak and ev.vars.get("anomaly_kind") != ak:
                return TrigResult(False, "друг вид аномалия")
        else:
            ms = p.get("min_score")
            sc = ev.vars.get("score")
            if ms is not None and isinstance(sc, (int, float)) and sc < float(ms):
                return TrigResult(False, f"сила {sc} < {ms}")
        return TrigResult(True, k, {"value": ev.vars.get("score")})
    if k == "nm.event":
        return match_nm_event(p, ev)
    return TrigResult(True, k, {})


def match_nm_event(p: dict, ev: AutoEvent) -> TrigResult:
    """Филтри product/instance/type (glob) и тежест (минимална или списък)."""
    import fnmatch
    v = ev.vars
    for key in ("product", "instance", "type"):
        pat = p.get(key)
        if pat and not fnmatch.fnmatchcase(str(v.get(key) or ""), str(pat)):
            return TrigResult(False, f"{key} {v.get(key)!r} ≠ {pat!r}")
    sev = str(v.get("severity") or "info")
    if p.get("severities") and sev not in p["severities"]:
        return TrigResult(False, f"тежест {sev} извън {p['severities']}")
    if p.get("severity") and NM_SEV_RANK.get(sev, 0) < NM_SEV_RANK.get(p["severity"], 0):
        return TrigResult(False, f"тежест {sev} < {p['severity']}")
    return TrigResult(True, f"nm.event {v.get('product')}/{v.get('instance')} {v.get('type')} ({sev})")


# ---------------------------------------------------------------------------------
# оценка
# ---------------------------------------------------------------------------------

def _default_template(kind: str) -> str:
    if kind not in DEFAULT_TEMPLATES and kind.startswith("anomaly."):
        return DEFAULT_TEMPLATES["anomaly"]
    return DEFAULT_TEMPLATES.get(kind, "{rule_name}: {text}")


def gate_notify(ch: dict, severity: str, message: str, topic: str, gate: dict, now_mono: float,
                local_time=None) -> str | None:
    """Старото „гейтване“ на известията (паритет): праг на канала, тихи часове,
    дедуп 60 s, мин. интервал. → None (праща се) или причина за пропускане.
    `gate` = {"last_sent": {ch:t}, "seen": {key:exp}} — мутира се при „пращане“."""
    if SEVERITY_RANK.get(severity, 0) < SEVERITY_RANK.get(ch.get("severity") or "info", 0):
        return f"под нивото на канала ({severity} < {ch.get('severity')})"
    if severity != "critical" and in_quiet_hours(ch.get("config") or {}, local_time):
        return "тихи часове"
    if gate is None:
        return None
    key = f"{ch['id']}|{topic}|{message}"
    seen = gate.setdefault("seen", {})
    if len(seen) > 4096:
        for k in [k for k, exp in seen.items() if exp <= now_mono]:
            del seen[k]
    if seen.get(key, 0) > now_mono:
        return "дубликат в рамките на минута"
    last = gate.setdefault("last_sent", {}).get(str(ch["id"]), 0)
    if now_mono - last < ch.get("min_interval_s", 0):
        return f"анти-спам: мин. интервал {ch.get('min_interval_s')}s"
    seen[key] = now_mono + 60.0
    gate["last_sent"][str(ch["id"])] = now_mono
    return None


def plan_actions(rule: CompiledRule, ev: AutoEvent, v: dict, channels: dict[str, dict],
                 gate: dict | None, now_mono: float, local_time=None) -> tuple[list[dict], list[dict]]:
    """→ (планирани действия, стъпки за trace). Нищо не се изпълнява тук."""
    plans: list[dict] = []
    steps: list[dict] = []
    for i, a in enumerate(rule.actions):
        t, p = a["type"], a["params"]
        tag = f"действие {i + 1} {t}"
        if t == "notify":
            ch = channels.get(str(p.get("channel_id")))
            if ch is None:
                steps.append({"step": tag, "ok": False, "detail": "каналът не е намерен/изключен"})
                continue
            sev = p.get("severity", "info")
            if p.get("legacy"):
                sev = str((ev.decoded or {}).get("severity") or "info")
                text = render_message(ev.topic or "", ev.decoded, ev.origin, ch.get("template"), ev.names_info)
                r = Rendered(text, len(text.encode("utf-8")), 1)
            else:
                r = render(p.get("template") or _default_template(rule.kind), v)
            skip = gate_notify(ch, sev, r.text, ev.topic or f"automation/{rule.name}",
                               gate if p.get("gate") else None, now_mono, local_time)
            if skip:
                steps.append({"step": tag, "ok": False, "detail": f"пропуснато: {skip}", "channel": ch["name"]})
                continue
            plans.append({"type": "notify", "channel_id": str(ch["id"]), "channel": ch["name"],
                          "severity": sev, "text": r.text, "bytes": r.bytes,
                          "topic": ev.topic or f"automation/{rule.name}",
                          "title": p.get("title")})
            steps.append({"step": tag, "ok": True, "detail": f"→ {ch['name']} ({r.bytes} B)"})
        elif t == "webhook":
            r = render(p.get("template") or "{rule_name}: {text}", v)
            plans.append({"type": "webhook", "url": p.get("url"), "secret_channel_id": p.get("secret_channel_id"),
                          "allow_internal": bool(p.get("allow_internal")), "text": r.text, "bytes": r.bytes,
                          "kind": ev.kind, "event": ev.public()})
            steps.append({"step": tag, "ok": True, "detail": f"POST {str(p.get('url') or p.get('secret_channel_id'))[:60]}"})
        elif t == "mqtt.publish":
            r = render(p.get("template") or "{text}", v)
            topic = render(str(p.get("topic") or ""), v).text
            plans.append({"type": "mqtt.publish", "topic": topic, "text": r.text, "bytes": r.bytes,
                          "qos": int(p.get("qos", 0)), "retain": bool(p.get("retain", False))})
            steps.append({"step": tag, "ok": True, "detail": f"→ {topic}"})
        elif t == "tag_node":
            plans.append({"type": "tag_node", "node": ev.node_id, "tag": p.get("tag"), "remove": bool(p.get("remove"))})
            steps.append({"step": tag, "ok": bool(ev.node_id), "detail": f"{'−' if p.get('remove') else '+'}{p.get('tag')} {ev.node_id}"})
        elif t == "set_state":
            val = render(str(p.get("value", "")), v).text
            plans.append({"type": "set_state", "key": p.get("key"), "value": val})
            steps.append({"step": tag, "ok": True, "detail": f"{p.get('key')} = {val}"})
        elif t == "escalate":
            steps.append({"step": tag, "ok": True, "detail": "placeholder (P2/A6) — без ефект"})
        else:
            steps.append({"step": tag, "ok": False, "detail": "непознато действие"})
    return plans, steps


def evaluate(rule: CompiledRule, ev: AutoEvent, v: dict, st: RuleState, now: float, *,
             channels: dict[str, dict], gate: dict | None, shadow: bool = False,
             now_mono: float | None = None, local_time=None) -> Decision:
    """Едно правило срещу едно събитие. `v` = плоският речник на събитието
    (обогатен с имена). Мутира `st` (хистерезис, cooldown, прозорец)."""
    d = Decision(rule.id, "nomatch", vars=v)
    nkey = ev.node_id or "*"
    d.node_key = nkey
    ns = st.node(nkey)
    tr = match_trigger(rule, ev, ns)
    if tr.track:
        ns.update(tr.track)
        st.dirty.add(nkey)
    if not tr.matched:
        return d
    d.steps.append({"step": "тригер", "ok": True, "detail": tr.reason})
    v = {**v, **tr.extra, "rule_name": rule.name}
    d.vars = v
    # условия
    for c in rule.conditions:
        ok, why = eval_condition(c, v)
        d.steps.append({"step": f"условие {c.field} {c.op}", "ok": ok, "detail": why})
        if not ok:
            d.status, d.reason = "nomatch", f"условие {c.field}"
            return d
    # лимити
    if ev.depth > rule.limits.max_chain_depth:
        d.status, d.reason, d.log = "skipped", f"дълбочина на веригата {ev.depth} > {rule.limits.max_chain_depth}", True
        d.steps.append({"step": "лимит", "ok": False, "detail": d.reason})
        return d
    if tr.commit:  # прагът е „изразходван“ (edge) — дори cooldown да блокира
        ns.update(tr.commit)
        st.dirty.add(nkey)
    cd = rule.limits.cooldown_s
    last = ns.get("last_fire")
    if cd and last is not None and now - last < cd:
        d.status, d.reason, d.log = "skipped", f"cooldown {cd}s (остават {round(cd - (now - last))}s)", True
        d.steps.append({"step": "лимит", "ok": False, "detail": d.reason})
        return d
    fires = st.fires
    while fires and now - fires[0] > 60:
        fires.popleft()
    if len(fires) >= rule.limits.max_fires_per_min:
        d.status, d.reason, d.log = "skipped", f"max_fires_per_min={rule.limits.max_fires_per_min}", True
        d.steps.append({"step": "лимит", "ok": False, "detail": d.reason})
        return d
    d.steps.append({"step": "лимит", "ok": True, "detail": "cooldown/max_fires/дълбочина в норма"})
    fires.append(now)
    ns["last_fire"] = now
    st.dirty.add(nkey)
    plans, steps = plan_actions(rule, ev, v, channels, gate,
                                now_mono if now_mono is not None else now, local_time)
    d.actions, d.steps = plans, d.steps + steps
    d.status = "shadow" if shadow else ("dry_run" if rule.limits.dry_run else "fired")
    d.log = True
    return d


class RuleSet:
    """Активните правила, индексирани по вид на тригера."""

    def __init__(self, rules: list[CompiledRule] | None = None):
        self.rules: dict[str, CompiledRule] = {}
        self.by_kind: dict[str, list[CompiledRule]] = {}
        for r in rules or []:
            self.add(r)

    def add(self, r: CompiledRule) -> None:
        self.rules[r.id] = r
        self.by_kind.setdefault(r.kind, []).append(r)

    def for_kind(self, kind: str) -> list[CompiledRule]:
        return self.by_kind.get(kind, [])

    def kinds(self) -> set[str]:
        return {k for k, v in self.by_kind.items() if v}
