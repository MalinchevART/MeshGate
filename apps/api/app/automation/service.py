"""AutomationService (Ф11/3): работникът, който свързва шината с двигателя.

Поток: ingest/critical/регистър/планировчик/hook → AutomationBus (ограничена
опашка, drop-oldest) → worker: обогатяване с имена → правила по вид →
`engine.evaluate` → журнал + изпълнение на действията (фонови задачи, с
ограничение на паралелизма). Ingest вика само `on_*` методите (O(1), без I/O).

Режими на паритет (settings.automation.parity_mode):
  legacy (по подразбиране) — старият notify пътя е активен; правилата с
      origin=parity работят в сянка (shadow): записват какво БИ изпратили;
  new — старият път спира, парити правилата изпращат наистина."""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import logging
import time
import uuid
from collections import deque
from typing import Any

import httpx

from ..bridge.rules import mqtt_match
from ..endpoints.model import LIVE_WINDOW_S
from ..channels import adapters
from ..channels.secrets import SecretError, decrypt, mask_text
from .bus import AutomationBus
from .cron import due, to_local
from .engine import CompiledRule, Decision, RuleSet, RuleState, evaluate
from ..testnet.catalog import is_test_id, is_test_name
from .events import (AutoEvent, deep_link, events_from_decoded, kind_matches, meshgate_self_links,
                     nm_event_topic, nm_status_payload, nm_status_topic, safe_instance)
from .model import check_topic, Condition, RuleDefinition
from .template import render, tokens

log = logging.getLogger("meshgate.automation")


def is_test_rule(r) -> bool:
    """Правило на тестовата мрежа: името е „TST-…“; паритетното правило следва името на канала си
    („parity: TST-…“). Само те получават събитията от msh/TEST/…"""
    name = str(getattr(r, "name", "") or "")
    for pre in ("parity: ", "parity-digest: "):
        if name.startswith(pre):
            name = name[len(pre):]
            break
    return is_test_name(name)

SETTINGS_KEY = "automation"
RELOAD_POLL_S = 1.0          # hot reload ≤ 1 s
FLUSH_S = 2.0
SCHED_TICK_S = 5.0
POLL_S = 30.0
MAX_PARALLEL_ACTIONS = 16
DEFAULT_EVENTS_OUT = ["node.*", "critical.*", "gateway.down", "bridge.guard", "anomaly.*", "schedule", "hook"]
CRITICAL_LABELS = {"battery": "Слаба батерия", "deadletter": "Мъртви букви",
                   "silence": "Мълчание", "geofence": "Геозона", "system": "Здраве на Гейта"}


def _jl(v, default):
    if isinstance(v, str):
        try:
            return json.loads(v)
        except ValueError:
            return default
    return v if v is not None else default


class EventPublisher:
    """Отделен MQTT клиент за `mg/events/*` (A16): не дели връзката с ingest и не блокира
    worker-а (на 200 събития/с публикуването през общия клиент удължаваше закъснението на
    ingest ~0.5 s). Ограничена опашка, drop-oldest с брояч."""

    def __init__(self, maxlen: int = 5000, instance: str | None = None):
        from ..config import settings as _s
        self.instance = safe_instance(instance or _s().meshgate_instance)
        self.q: deque = deque(maxlen=maxlen)
        self._ev = asyncio.Event()
        self.dropped = 0
        self.sent = 0
        self.connected = False
        self._stop = False
        # Център (ADR-012): ui_url/api_url/health в retained статуса
        self.public_url: str = _s().meshgate_public_url or ""
        self.status_extra: dict = meshgate_self_links(self.public_url)
        self.status_extra["health"] = "ok"

    def push(self, topic: str, payload: bytes, retain: bool = False) -> None:
        if len(self.q) == self.q.maxlen:
            self.dropped += 1
        self.q.append((topic, payload, retain))
        self._ev.set()

    def status_payload(self, state: str) -> bytes:
        return nm_status_payload(self.instance, state, extra=self.status_extra)

    def update_extra(self, fields: dict) -> bool:
        """№5: допълва retained статуса (capabilities/contracts/mode_outbound/backup_age_s);
        публикува отново само ако нещо се е променило."""
        if all(self.status_extra.get(k) == v for k, v in fields.items()):
            return False
        self.status_extra.update(fields)
        self.push(nm_status_topic(self.instance), self.status_payload("online"), retain=True)
        return True

    def set_health(self, health: str, reason: str | None = None) -> bool:
        """Обновява здравето в retained статуса; True, ако е сменено (и е изпратено)."""
        if self.status_extra.get("health") == health and self.status_extra.get("reason") == reason:
            return False
        self.status_extra["health"] = health
        self.status_extra["reason"] = reason
        self.push(nm_status_topic(self.instance), self.status_payload("online"), retain=True)
        return True

    async def run(self) -> None:
        import aiomqtt
        from paho.mqtt.packettypes import PacketTypes
        from paho.mqtt.properties import Properties as PahoProps
        from ..config import settings
        s = settings()
        backoff = 1.0
        while not self._stop:
            try:
                # ФZ/6: LWT — при смърт на връзката брокерът обявява „offline“ (retained)
                will = aiomqtt.Will(nm_status_topic(self.instance),
                                    self.status_payload("offline"), qos=1, retain=True)
                async with aiomqtt.Client(hostname=s.emqx_host, port=1883, username=s.emqx_ingest_user,
                                          password=s.emqx_ingest_password, identifier="meshgate-events",
                                          protocol=aiomqtt.ProtocolVersion.V5, will=will) as c:
                    self.connected = True
                    backoff = 1.0
                    props0 = PahoProps(PacketTypes.PUBLISH)
                    props0.UserProperty = [("mg_origin", "automation:events")]
                    await c.publish(nm_status_topic(self.instance),
                                    payload=self.status_payload("online"),
                                    qos=1, retain=True, properties=props0)
                    try:
                        while True:
                            while self.q:
                                topic, payload, retain = self.q.popleft()
                                props = PahoProps(PacketTypes.PUBLISH)
                                props.UserProperty = [("mg_origin", "automation:events")]
                                try:
                                    await c.publish(topic, payload=payload, qos=1 if retain else 0,
                                                    retain=retain, properties=props)
                                except BaseException:        # паднала връзка/отмяна: събитието остава първо
                                    self.q.appendleft((topic, payload, retain))
                                    raise
                                self.sent += 1
                            self._ev.clear()
                            await self._ev.wait()
                    except asyncio.CancelledError:
                        # чисто спиране: „offline“ (retained) без да чакаме LWT
                        try:
                            await asyncio.wait_for(c.publish(
                                nm_status_topic(self.instance),
                                payload=self.status_payload("offline"),
                                qos=1, retain=True, properties=props0), timeout=2)
                        except Exception:
                            pass
                        raise
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.connected = False
                log.warning("automation: events клиентът падна (%s)", exc)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 30.0)


KNOWN_NODES_MAX = 50_000


class AutomationService:
    def __init__(self, pool, names=None, notify=None):
        self.pool = pool
        self.names = names
        self.notify = notify          # NotificationEngine — канали + legacy флаг
        self.ingest = None            # IngestService — publish_local за mqtt.publish
        self.publisher: EventPublisher | None = None   # отделен клиент за mg/events/*
        self.bus = AutomationBus()
        self.rules = RuleSet()
        self.states: dict[str, RuleState] = {}
        self.mode = "legacy"
        self.events_out: dict = {"enabled": True, "kinds": list(DEFAULT_EVENTS_OUT)}
        self.known_nodes: set[str] = set()
        self.cap_dropped = 0   # „нови“ възли/гейтове над тавана KNOWN_NODES_MAX — не се обявяват (защита от подправени from)
        self.known_gateways: set[str] = set()
        self.want_gw_new = False
        self.gate: dict = {}          # паритет-гейт (дедуп/мин. интервал) в паметта
        self.has_work = False         # има ли каквото и да е за обработка (бърз изход в ingest)
        self.wanted: set[str] = set()
        self.topic_patterns: list[str] = []
        self.counters = {"events": 0, "fired": 0, "shadow": 0, "dry_run": 0, "skipped": 0,
                         "errors": 0, "events_out": 0}
        # заетост на event loop-а от автоматизацията (QA гейт „ingest не се бави“)
        self.cpu = {"on_ingest_s": 0.0, "process_s": 0.0, "max_process_ms": 0.0}
        self.started_at = time.monotonic()
        self._journal: list[tuple] = []
        self._tasks: list[asyncio.Task] = []
        self._actions: set[asyncio.Task] = set()
        self._busy = False                       # събитие в обработка
        self._sem = asyncio.Semaphore(MAX_PARALLEL_ACTIONS)
        self._stop = asyncio.Event()
        self._sig: tuple | None = None
        self._client = httpx.AsyncClient(timeout=adapters.SEND_TIMEOUT_S)
        self._online_cache: tuple[float, int] = (0.0, 0)
        self._state_tags: dict[str, list[str]] = {}
        self.last_error: str | None = None

    # ------------------------------------------------------------------ жизнен цикъл

    async def start(self) -> None:
        await self.reload()
        self._tasks = [asyncio.create_task(self._run(), name="automation"),
                       *([asyncio.create_task(self.publisher.run(), name="automation-events")] if self.publisher else []),
                       asyncio.create_task(self._reload_loop(), name="automation-reload"),
                       asyncio.create_task(self._flush_loop(), name="automation-flush"),
                       asyncio.create_task(self._sched_loop(), name="automation-sched"),
                       asyncio.create_task(self._poll_loop(), name="automation-poll")]

    async def stop(self) -> None:
        self._stop.set()
        for t in self._tasks:
            t.cancel()
        for t in self._tasks:
            try:
                await t
            except (asyncio.CancelledError, Exception):
                pass
        if self._actions:
            await asyncio.gather(*self._actions, return_exceptions=True)
        try:
            await self._flush()
        except Exception:
            log.exception("automation: последно изпразване")
        await self._client.aclose()

    # ------------------------------------------------------------------ зареждане

    async def _signature(self) -> tuple:
        r = await self.pool.fetchrow(
            "SELECT count(*) AS n, max(updated_at) AS u,"
            " (SELECT value::text FROM settings WHERE key = $1) AS s FROM automation_rules", SETTINGS_KEY)
        return (r["n"], r["u"], r["s"])

    async def reload(self) -> None:
        """Прочита правилата и настройките; запазва състоянието на непроменените."""
        self._sig = await self._signature()
        row = await self.pool.fetchrow("SELECT value FROM settings WHERE key=$1", SETTINGS_KEY)
        cfg = _jl(row["value"], {}) if row else {}
        mode = cfg.get("parity_mode") if cfg.get("parity_mode") in ("legacy", "new") else "legacy"
        eo = cfg.get("events_out")
        self.events_out = {"enabled": True, "kinds": list(DEFAULT_EVENTS_OUT)}
        if isinstance(eo, dict):
            self.events_out["enabled"] = bool(eo.get("enabled", True))
            if isinstance(eo.get("kinds"), list):
                self.events_out["kinds"] = [str(k) for k in eo["kinds"]][:64]
        self.mode = mode
        if self.notify is not None:
            self.notify.legacy_enabled = (mode == "legacy")
        rows = await self.pool.fetch("SELECT * FROM automation_rules WHERE enabled")
        rs = RuleSet()
        for r in rows:
            try:
                rs.add(CompiledRule.from_row(dict(r)))
            except Exception:
                log.exception("automation: правило %s се пропуска", r["name"])
        ids = list(rs.rules)
        new_states: dict[str, RuleState] = {}
        if ids:
            for r in await self.pool.fetch(
                    "SELECT scope, key, value FROM automation_state WHERE scope = ANY($1::text[])", ids):
                st = self.states.get(r["scope"]) or new_states.setdefault(r["scope"], RuleState())
                if r["key"] not in st.nodes:
                    st.nodes[r["key"]] = _jl(r["value"], {})
        for i in ids:
            new_states.setdefault(i, self.states.get(i) or RuleState())
        self.states = {i: self.states.get(i) or new_states[i] for i in ids}
        self.rules = rs
        # известни възли (за node.new) — само при първо зареждане
        if not self.known_nodes:
            for r in await self.pool.fetch(
                    "SELECT external_id FROM devices WHERE protocol='meshtastic'"):
                self.known_nodes.add(r["external_id"].lower())
        if not self.known_gateways:
            for r in await self.pool.fetch("SELECT gateway_id FROM gateways"):
                self.known_gateways.add(r["gateway_id"].lower())
        self._recompute_interest()
        log.info("automation: %d правила, режим=%s", len(rs.rules), self.mode)

    def _recompute_interest(self) -> None:
        w = set(self.rules.kinds())
        if self.events_out.get("enabled"):
            for pat in self.events_out["kinds"]:
                for k in ("mesh.text", "mesh.telemetry", "mesh.position", "node.new"):
                    if kind_matches(pat, k):
                        w.add(k)
        self.wanted = w & {"mqtt.topic", "mesh.text", "mesh.telemetry", "mesh.position"}
        self.topic_patterns = [r.params["topic_pattern"] for r in self.rules.for_kind("mqtt.topic")
                               if r.params.get("topic_pattern")]
        self.want_node_new = "node.new" in w or ("node.new" in self.rules.kinds())
        self.want_gw_new = bool(self.rules.for_kind("gateway.new"))
        self.has_work = bool(self.wanted or self.want_node_new or self.want_gw_new)

    async def _reload_loop(self) -> None:
        while not self._stop.is_set():
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=RELOAD_POLL_S)
            except asyncio.TimeoutError:
                pass
            try:
                sig = await self._signature()
                if sig != self._sig:
                    await self.reload()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("automation: hot reload")

    # ------------------------------------------------------------------ входове (синхронни, O(1))

    def on_ingest(self, topic: str, decoded: dict | None, origin: str, ptype: str | None,
                  test: bool = False) -> None:
        """Вика се от ingest СЛЕД записа; никога не чака и не хвърля.
        test=True: пакет от тестовата мрежа — събитията му стигат само до правилата „TST-…“."""
        if not self.has_work and not (decoded or {}).get("gateway"):
            return
        t0 = time.perf_counter()
        try:
            d = decoded or {}
            node = d.get("node")
            gw = d.get("gateway")
            if isinstance(gw, str) and gw.startswith("!") and gw.lower() not in self.known_gateways:
                g = gw.lower()
                if len(self.known_gateways) < KNOWN_NODES_MAX:
                    self.known_gateways.add(g)
                    publish_gw = True
                else:
                    publish_gw = False
                    self.cap_dropped += 1
                if self.want_gw_new and publish_gw:
                    self.bus.publish(AutoEvent("gateway.new", time.time(), None, {
                        "topic": topic, "gateway": gw, "name": gw, "text": f"гейт {gw}", "event_key": gw,
                        "channel": d.get("channel")}, topic, origin, d, test=test))
            if self.want_node_new and isinstance(node, str) and node.startswith("!"):
                nid = node.lower()
                if nid not in self.known_nodes:
                    if len(self.known_nodes) < KNOWN_NODES_MAX:      # №31: таван срещу подправени from
                        self.known_nodes.add(nid)
                        self.bus.publish(AutoEvent("node.new", time.time(), nid, {
                            "topic": topic, "gateway": d.get("gateway"), "channel": d.get("channel"),
                            "snr": d.get("snr"), "rssi": d.get("rssi")}, topic, origin, d, test=test))
                    else:   # над тавана възелът не се помни → всеки пакет щеше да е „нов възел“ (наводнение на шината)
                        self.cap_dropped += 1
            elif isinstance(node, str) and node.startswith("!") and len(self.known_nodes) < KNOWN_NODES_MAX:
                self.known_nodes.add(node.lower())
            wanted = self.wanted
            if "mqtt.topic" in wanted and not any(mqtt_match(p, topic) for p in self.topic_patterns):
                wanted = wanted - {"mqtt.topic"}
            if not wanted:
                return
            evs = events_from_decoded(topic, d, origin, ptype, wanted)
            if test:
                for e in evs:
                    e.test = True
            self.bus.publish_many(evs)
        except Exception:
            log.exception("automation: on_ingest")
        finally:
            self.cpu["on_ingest_s"] += time.perf_counter() - t0

    def on_name_change(self, node_id: str, info: dict | None) -> None:
        if not info or not (self.rules.for_kind("node.renamed") or self.rules.for_kind("node.identity_changed")
                            or self._out_wants("node.renamed") or self._out_wants("node.identity_changed")):
            return
        try:
            if info.get("renamed"):
                old = info.get("old") or (None, None)
                new = info.get("new") or (None, None)
                self.bus.publish(AutoEvent("node.renamed", time.time(), node_id, {
                    "old_name": old[0] or old[1], "old_short_name": old[1], "new_name": new[0] or new[1]},
                    source="registry", test=is_test_id(node_id)))
            if info.get("identity_changed"):
                self.bus.publish(AutoEvent("node.identity_changed", time.time(), node_id, {
                    "name": (info.get("new") or (None,))[0]}, source="registry", test=is_test_id(node_id)))
        except Exception:
            log.exception("automation: on_name_change")

    def on_critical(self, opened: list[dict], resolved: list[dict]) -> None:
        """От CriticalEngine.run_once: [{key, kind, severity, payload}]."""
        try:
            for items, kind in ((opened, "critical.opened"), (resolved, "critical.resolved")):
                for it in items:
                    key, ckind, pl = it["key"], it["kind"], it.get("payload") or {}
                    node = pl.get("node") or (key.split(":", 1)[1] if ":" in key and ckind in ("battery", "silence") else None)
                    value = {"battery": pl.get("battery"), "silence": pl.get("silent_hours"),
                             "deadletter": pl.get("deadletter_24h"), "geofence": pl.get("distance_m")}.get(ckind)
                    self.bus.publish(AutoEvent(kind, time.time(), node if isinstance(node, str) and node.startswith("!") else None, {
                        "critical_kind": ckind, "kind_label": CRITICAL_LABELS.get(ckind, ckind),
                        "severity": it.get("severity", "critical"), "event_key": key, "value": value,
                        "zone": pl.get("zone"), "text": key}, source="critical", test=is_test_id(node)))
        except Exception:
            log.exception("automation: on_critical")

    ANOMALY_LABELS = {"flood": "наводнение", "misconfig_gw": "зле настроен гейт", "spoof": "подправяне",
                      "gateway_silent": "мълчащ гейт", "bridge_degraded": "влошен мост", "unknown_port": "непознат порт",
                      "gateway_deaf": "оглушал гейт"}
    ANOMALY_SEVERITY = {"spoof": "critical", "flood": "warn", "misconfig_gw": "warn",
                        "gateway_silent": "warn", "bridge_degraded": "warn", "unknown_port": "info", "gateway_deaf": "warn"}
    ANOMALY_ALIAS = {"flood": "anomaly.spike", "gateway_silent": "anomaly.drop", "bridge_degraded": "anomaly.drop"}

    def on_anomaly(self, opened: list[dict], resolved: list[dict]) -> None:
        """Ф7: от AnalyticsEngine — [{id, kind, subject, score, explain, culprit{type,id,name}}].
        Отворена → anomaly.<kind> (+ псевдоним spike/drop, само за правила, които го искат);
        затворена → anomaly.resolved. Шината → правила; mg/events/anomaly.* и
        nm/meshgate/<inst>/events/anomaly (nm.event.v1) — през _publish_event."""
        try:
            for items, state in ((opened, "open"), (resolved, "resolved")):
                for it in items:
                    kind = it["kind"]
                    cul = it.get("culprit") or {}
                    ctype, cid = cul.get("type"), cul.get("id")
                    name = cul.get("name") or cid
                    sev = self.ANOMALY_SEVERITY.get(kind, "warn") if state == "open" else "info"
                    v = {"anomaly_id": it["id"], "anomaly_kind": kind, "kind_label": self.ANOMALY_LABELS.get(kind, kind),
                         "state": state, "score": it.get("score"), "explain": it.get("explain"),
                         "text": str(it.get("explain") or "")[:300], "value": it.get("score"),
                         "severity": sev, "subject": it.get("subject"),
                         "culprit_type": ctype, "culprit_id": cid, "culprit_name": name,
                         "name": name,
                         "_subject": {"type": ctype or "unknown", "id": str(cid or it.get("subject")), "name": name}}
                    node = cid if ctype in ("node", "gateway") and isinstance(cid, str) and cid.startswith("!") else None
                    ev_kind = f"anomaly.{kind}" if state == "open" else "anomaly.resolved"
                    self.bus.publish(AutoEvent(ev_kind, time.time(), node, dict(v), source="analytics", test=is_test_id(node)))
                    alias = self.ANOMALY_ALIAS.get(kind) if state == "open" else None
                    if alias and self.rules.for_kind(alias):
                        self.bus.publish(AutoEvent(alias, time.time(), node, {**v, "_alias": True}, source="analytics",
                                                   test=is_test_id(node)))
        except Exception:
            log.exception("automation: on_anomaly")

    def on_backup_failed(self, error: str) -> None:
        """От backup.py: бекъпът не мина → събитие backup.failed (прост превключвател в „Известия“)."""
        try:
            self.bus.publish(AutoEvent("backup.failed", time.time(), None, {
                "text": str(error)[:300], "severity": "critical", "name": "бекъп"}, source="backup"))
        except Exception:
            log.exception("automation: on_backup_failed")

    def fire_hook(self, hook_id: str, payload: dict) -> None:
        v: dict[str, Any] = {"hook_id": hook_id, "text": str(payload.get("text") or "")[:500]}
        params = payload.get("params") if isinstance(payload.get("params"), dict) else payload
        for k, val in list(params.items())[:32]:
            if isinstance(val, (str, int, float, bool)) and isinstance(k, str):
                v[f"param.{k}"[:48]] = val
        node = payload.get("node") if isinstance(payload.get("node"), str) else None
        self.bus.publish(AutoEvent("hook", time.time(), node, v, source="hook"))

    def on_nm_event(self, e: dict) -> None:
        """От CenterService: събитие nm.event.v1 (вече парснато, виж center/registry.py).
        O(1), без I/O; без правила nm.event — нищо."""
        if not self.rules.for_kind("nm.event"):
            return
        try:
            subj = e.get("subject") or {}
            v: dict[str, Any] = {
                "product": e["product"], "instance": e["instance"], "type": e["kind"],
                "severity": e["severity"], "title": e.get("title") or e["kind"],
                "text": e.get("title") or e["kind"], "event_id": e["id"], "topic": e.get("topic"),
                "subject_id": subj.get("id") if isinstance(subj, dict) else None,
                "subject_name": subj.get("name") if isinstance(subj, dict) else None,
            }
            for k, val in list((e.get("data") or {}).items())[:32]:
                if isinstance(val, (str, int, float, bool)) or val is None:
                    v[f"data.{k}"[:64]] = val
            ts = e["ts"].timestamp() if hasattr(e.get("ts"), "timestamp") else time.time()
            self.bus.publish(AutoEvent("nm.event", ts, None, v, e.get("topic"),
                                       f"suite:{e['product']}", source="center"))
        except Exception:
            log.exception("automation: on_nm_event")

    def _out_wants(self, kind: str) -> bool:
        if kind == "nm.event":
            return False   # вече е на шината на комплекта — повторно публикуване би било ехо
        eo = self.events_out
        return bool(eo.get("enabled")) and any(kind_matches(p, kind) for p in eo.get("kinds", []))

    # ------------------------------------------------------------------ worker

    def idle(self) -> bool:
        """Няма чакащо събитие, събитие в обработка или действие в ход (тестовата мрежа го чака)."""
        return not self._busy and not self._actions and len(self.bus) == 0

    async def _run(self) -> None:
        while not self._stop.is_set():
            ev = await self.bus.get()
            self._busy = True
            t0 = time.perf_counter()
            try:
                await self.process(ev)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.counters["errors"] += 1
                self.last_error = f"{type(exc).__name__}: {exc}"
                log.exception("automation: грешка при събитие %s", ev.kind)
            finally:
                self._busy = False
                dt_ = time.perf_counter() - t0
                self.cpu["process_s"] += dt_
                if dt_ * 1000 > self.cpu["max_process_ms"]:
                    self.cpu["max_process_ms"] = dt_ * 1000

    async def enrich(self, ev: AutoEvent) -> dict:
        """Плосък речник на променливите (08 §2) с имена през NameResolver."""
        v = dict(ev.vars)
        v.setdefault("kind", ev.kind)
        nid = ev.node_id
        v["node_id"] = nid
        v["node"] = nid
        if nid and self.names is not None:
            try:
                ni = await self.names.info(nid)
                ev.names_info = ni
                v.update(name=ni["title"], long_name=ni["long_name"], short_name=ni["short_name"],
                         name_quality=ni["quality"])
                v["hw_model"], v["role"] = await self.names.hw_role(nid)
                if v.get("gateway"):
                    v["gateway_name"] = (await self.names.info(v["gateway"]))["title"]
            except Exception:
                log.exception("automation: имена")
        v.setdefault("name", nid)
        v.setdefault("gateway_name", v.get("gateway"))
        if v.get("lat") is not None and v.get("lng") is not None:
            v["maps_url"] = (f"https://www.openstreetmap.org/?mlat={v['lat']}&mlon={v['lng']}"
                             f"#map=16/{v['lat']}/{v['lng']}")
        now = dt.datetime.fromtimestamp(ev.ts, dt.timezone.utc)
        loc = to_local(now)
        v["time"], v["date"] = loc.strftime("%H:%M"), loc.strftime("%d.%m.%Y")
        v["chat_user"] = v.get("chat_user") or ""
        v["link"] = deep_link(v, getattr(self, "public_url", ""))
        v["tags"] = self._state_tags.get(nid or "", [])
        mono = time.monotonic()
        if mono - self._online_cache[0] > 60:
            try:
                n = await self.pool.fetchval(
                    "SELECT count(*) FROM devices WHERE protocol='meshtastic' AND external_id LIKE '!%'"
                    f" AND last_seen_at > now() - interval '{LIVE_WINDOW_S} seconds'")
            except Exception:
                n = self._online_cache[1]
            self._online_cache = (mono, int(n or 0))
        v["nodes_online"] = self._online_cache[1]
        return v

    async def process(self, ev: AutoEvent) -> list[Decision]:
        self.counters["events"] += 1
        # тестовата мрежа ↔ само правилата „TST-…“ (и обратно: живите събития не стигат до тях); навън не излиза
        rules = [r for r in self.rules.for_kind(ev.kind) if is_test_rule(r) == ev.test]
        out_wanted = (self._out_wants(ev.kind) and not ev.vars.get("_alias")   # псевдонимът не се публикува втори път
                      and not ev.test)
        if not rules and not out_wanted:
            return []
        v = await self.enrich(ev)
        if ev.kind == "schedule":
            v = await self._schedule_vars(ev, v)
        if out_wanted:
            await self._publish_event(ev)
        decisions: list[Decision] = []
        now = time.time()
        local = time.localtime()
        for rule in rules:
            if ev.origin == f"automation:{rule.name}"[:80]:     # №12: правилото не се задейства от собствения си mqtt.publish
                continue
            st = self.states.get(rule.id)
            if st is None:
                st = self.states[rule.id] = RuleState()
            shadow = rule.origin == "parity" and self.mode == "legacy"
            dec = evaluate(rule, ev, v, st, now, channels=self.notify.channels if self.notify else {},
                           gate=self.gate if rule.origin == "parity" else None,
                           shadow=shadow, now_mono=time.monotonic(), local_time=local)
            if dec.status == "nomatch":
                continue
            decisions.append(dec)
            await self._record(rule, ev, dec, st, now)
        return decisions

    # ------------------------------------------------------------------ журнал + изпълнение

    async def _record(self, rule: CompiledRule, ev: AutoEvent, dec: Decision, st: RuleState, now: float) -> None:
        trace = {"steps": dec.steps, "sends": []}
        if dec.status in ("shadow", "dry_run"):
            trace["sends"] = [{"type": a["type"], "channel_id": a.get("channel_id"), "channel": a.get("channel"),
                               "would": True, "text": a.get("text"), "bytes": a.get("bytes")}
                              for a in dec.actions]
            self.counters[dec.status] += 1
            self._enqueue_journal(rule, ev, dec.status, dec.reason, dec.status == "shadow", trace)
        elif dec.status == "skipped":
            self.counters["skipped"] += 1
            key = (dec.reason.split()[0] if dec.reason else "skip") + ":" + dec.node_key
            if now - st.last_skip_log.get(key, 0) >= 60:     # ≤1 запис/мин на (причина, нод) — без наводнение
                st.last_skip_log[key] = now
                self._enqueue_journal(rule, ev, "skipped", dec.reason, False, trace)
        elif dec.status == "fired":
            self.counters["fired"] += 1
            t = asyncio.create_task(self._execute(rule, ev, dec, trace))
            self._actions.add(t)
            t.add_done_callback(self._actions.discard)

    def _enqueue_journal(self, rule, ev, status, reason, shadow, trace) -> None:
        self._journal.append((uuid.UUID(rule.id), ev.kind, ev.node_id, status, (reason or "")[:300],
                              shadow, json.dumps(trace, ensure_ascii=False, default=str)))
        if len(self._journal) > 5000:       # предпазител (БД недостъпна)
            del self._journal[:1000]

    async def _execute(self, rule: CompiledRule, ev: AutoEvent, dec: Decision, trace: dict) -> None:
        status, reason = "fired", ""
        async with self._sem:
            for plan in dec.actions:
                try:
                    res = await self._do(rule, ev, plan)
                    trace["sends"].append({"type": plan["type"], "channel_id": plan.get("channel_id"),
                                           "channel": plan.get("channel"), "would": False, "ok": True,
                                           "text": plan.get("text"), "bytes": plan.get("bytes"), **(res or {})})
                except Exception as exc:
                    status = "error"
                    reason = mask_text(f"{plan['type']}: {str(exc)[:200] or type(exc).__name__}")
                    self.counters["errors"] += 1
                    trace["sends"].append({"type": plan["type"], "channel_id": plan.get("channel_id"),
                                           "channel": plan.get("channel"), "would": False, "ok": False,
                                           "error": reason})
        self._enqueue_journal(rule, ev, status, reason, False, trace)

    def _test_guard(self, ev: AutoEvent, plan: dict) -> None:
        """Събитие от тестовата мрежа не излиза от нея: известие — само към канал „TST-…“, MQTT — само в
        mg/testnet/…, без webhook навън и без ефир. Иначе правило „TST-…“ би стигнало до живите канали."""
        if not ev.test:
            return
        t = plan["type"]
        if t == "notify":
            ch = (self.notify.channels if self.notify else {}).get(plan.get("channel_id")) or {}
            if not is_test_name(ch.get("name")):
                raise RuntimeError("тестово събитие: известие само към канал „TST-…“")
        elif t == "mqtt.publish":
            if not str(plan.get("topic") or "").startswith("mg/testnet/"):
                raise RuntimeError("тестово събитие: MQTT само в mg/testnet/…")
        elif t in ("webhook", "escalate"):
            raise RuntimeError(f"тестово събитие: „{t}“ не е позволено (не излиза от тестовата мрежа)")

    async def _do(self, rule: CompiledRule, ev: AutoEvent, plan: dict) -> dict | None:
        t = plan["type"]
        self._test_guard(ev, plan)
        if t == "notify":
            ch = (self.notify.channels if self.notify else {}).get(plan["channel_id"])
            if ch is None:
                raise RuntimeError("каналът е изключен/изтрит")
            if ch.get("config_error"):
                raise RuntimeError(ch["config_error"])
            if plan["severity"] != "critical" and self.notify is not None and self.notify.is_muted(ch):
                await self._log_notif(ch, plan, "skipped", "заглушен (/mute)", rule, ev=ev)
                return None
            extra: dict = {}
            key = (ev.vars or {}).get("event_key")
            if ch["kind"] == "telegram" and ev.kind == "critical.opened" and key:
                a, m = f"ack:{key}", f"mute:{key}:1"
                if len(a.encode()) <= 64 and len(m.encode()) <= 64:     # лимит на callback_data на Telegram
                    extra["buttons"] = [[{"text": "✅ Потвърди", "callback_data": a},
                                         {"text": "🔕 Тишина 1 ч", "callback_data": m}]]
            if ch["kind"] == "email" and (ev.vars or {}).get("_weekly_html"):
                extra["html"] = ev.vars["_weekly_html"]
            t0 = time.monotonic()
            try:
                await adapters.deliver(self._client, ch["kind"], ch["config"] or {}, adapters.Outgoing(
                    message=plan["text"], topic=plan["topic"], severity=plan["severity"], title=plan.get("title"),
                    extra=extra))
            except Exception as exc:
                await self._log_notif(ch, plan, "failed", mask_text(str(exc)[:300] or type(exc).__name__), rule,
                                      ev=ev, ms=int((time.monotonic() - t0) * 1000))
                raise
            await self._log_notif(ch, plan, "sent", None, rule, ev=ev, ms=int((time.monotonic() - t0) * 1000))
            return None
        if t == "webhook":
            return await self._do_webhook(plan)
        if t == "mqtt.publish":
            bad = check_topic(plan["topic"])
            if bad:
                raise RuntimeError(bad)
            if self.ingest is None:
                raise RuntimeError("няма връзка с брокера")
            await self.ingest.publish_local(plan["topic"], plan["text"].encode("utf-8"),
                                            f"automation:{rule.name}"[:80], plan["qos"], plan["retain"])
            return None
        if t == "tag_node":
            await self._tag(plan)
            return None
        if t == "set_state":
            await self.pool.execute(
                "INSERT INTO automation_state (scope, key, value) VALUES ('user', $1, $2::jsonb)"
                " ON CONFLICT (scope, key) DO UPDATE SET value = $2::jsonb, updated_at = now()",
                plan["key"], json.dumps({"v": plan["value"]}))
            return None
        raise RuntimeError(f"непознато действие {t}")

    async def _do_webhook(self, plan: dict) -> dict:
        cfg: dict = {"url": plan.get("url")}
        if plan.get("secret_channel_id"):
            row = await self.pool.fetchrow(
                "SELECT kind, config, secret_enc FROM notification_channels WHERE id=$1::uuid",
                plan["secret_channel_id"])
            if row is None or row["kind"] != "webhook":
                raise RuntimeError("secret_channel_id не е webhook канал")
            from ..channels.secrets import merge_config
            cfg = {**merge_config("webhook", row["config"], row["secret_enc"]), **({"url": plan["url"]} if plan.get("url") else {})}
        else:
            from ..routes.bridges import validate_remote_host
            from urllib.parse import urlparse
            await asyncio.to_thread(validate_remote_host, urlparse(str(cfg["url"])).hostname or "",
                                    bool(plan.get("allow_internal")))
        await adapters.deliver(self._client, "webhook", cfg, adapters.Outgoing(
            message=plan["text"], topic=f"automation/{plan['kind']}", extra={"event": plan["event"]}))
        return {}

    async def _tag(self, plan: dict) -> None:
        node, tag = plan.get("node"), plan.get("tag")
        if not node:
            return
        row = await self.pool.fetchval("SELECT value FROM automation_state WHERE scope='tag' AND key=$1", node)
        tags = list(_jl(row, {}).get("tags", [])) if row else []
        if plan.get("remove"):
            tags = [x for x in tags if x != tag]
        elif tag not in tags:
            tags.append(tag)
        await self.pool.execute(
            "INSERT INTO automation_state (scope, key, value) VALUES ('tag', $1, $2::jsonb)"
            " ON CONFLICT (scope, key) DO UPDATE SET value = $2::jsonb, updated_at = now()",
            node, json.dumps({"tags": tags}))
        self._state_tags[node] = tags

    async def _log_notif(self, ch, plan, status, error, rule, ev=None, ms=None) -> None:
        if self.notify is not None:
            v = (ev.vars if ev is not None else None) or {}
            ref = None
            if ev is not None:
                ref = ev.kind + (":" + str(v.get("event_key") or v.get("anomaly_id") or ev.node_id or "")
                                 if (v.get("event_key") or v.get("anomaly_id") or ev.node_id) else "")
            await self.notify._log(ch, plan["topic"], plan["text"], status, error,
                                   source="parity" if rule.origin == "parity" else
                                   ("simple" if rule.origin == "simple" else "automation"),
                                   rule_id=uuid.UUID(rule.id), latency_ms=ms, event_ref=ref,
                                   reason=f"правило „{rule.name}“")

    async def _publish_event(self, ev: AutoEvent) -> None:
        topic = f"mg/events/{ev.kind}"
        payload = json.dumps(ev.public(), ensure_ascii=False).encode("utf-8")
        if self.publisher is not None:
            self.publisher.push(topic, payload)       # неблокиращо (съвместимост)
            # ФZ/6: същото събитие в nm.event.v1 на nm/meshgate/<instance>/events/<kind>
            self.publisher.push(
                nm_event_topic(self.publisher.instance, ev.kind),
                json.dumps(ev.nm(self.publisher.instance), ensure_ascii=False).encode("utf-8"))
            self.counters["events_out"] += 1
            return
        if self.ingest is None:
            return
        try:
            await self.ingest.publish_local(topic, payload, "automation:events", 0, False)
            self.counters["events_out"] += 1
        except Exception as exc:
            log.debug("automation: events_out: %s", exc)

    # ------------------------------------------------------------------ flush

    async def _flush(self) -> None:
        rows, self._journal = self._journal, []
        if rows:
            try:
                await self.pool.executemany(
                    "INSERT INTO automation_runs (rule_id, kind, node_id, status, reason, shadow, trace)"
                    " VALUES ($1,$2,$3,$4,$5,$6,$7::jsonb)", rows)
            except asyncio.CancelledError:           # отмяна (спиране): последният запис в stop() ги взема
                self._journal = rows + self._journal
                raise
            except Exception:
                log.exception("automation: журнал (пакетно) — опит ред по ред")
                for i, row in enumerate(rows):      # един лош ред не бива да блокира останалите
                    try:
                        await self.pool.execute(
                            "INSERT INTO automation_runs (rule_id, kind, node_id, status, reason, shadow, trace)"
                            " VALUES ($1,$2,$3,$4,$5,$6,$7::jsonb)", *row)
                    except asyncio.CancelledError:
                        self._journal = rows[i:] + self._journal
                        raise
                    except Exception:
                        log.warning("automation: ред на журнала се изхвърля (%s)", row[3])
        upserts = []
        taken: list[tuple] = []
        for rid, st in self.states.items():
            if st.dirty:
                for k in list(st.dirty):
                    upserts.append((rid, k, json.dumps(st.nodes.get(k, {}))))
                    taken.append((rid, k))
                st.dirty.clear()
        if upserts:
            try:
                await self.pool.executemany(
                    "INSERT INTO automation_state (scope, key, value) VALUES ($1,$2,$3::jsonb)"
                    " ON CONFLICT (scope, key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()", upserts)
            except BaseException as exc:
                for rid, k in taken:                 # №30: незаписаното остава dirty за следващия flush (и при отмяна)
                    st = self.states.get(rid)
                    if st is not None:
                        st.dirty.add(k)
                if not isinstance(exc, Exception):
                    raise
                log.exception("automation: състояние")

    async def _flush_loop(self) -> None:
        while not self._stop.is_set():
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=FLUSH_S)
            except asyncio.TimeoutError:
                pass
            try:
                await self._flush()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("automation: flush")

    # ------------------------------------------------------------------ планировчик

    async def _schedule_vars(self, ev: AutoEvent, v: dict) -> dict:
        """{digest_daily}/{digest_weekly} — изчисляват се само ако шаблонът ги ползва."""
        rule = self.rules.rules.get(ev.target_rule or "")
        if not rule:
            return v
        text = " ".join(str(a["params"].get("template") or "") for a in rule.actions)
        need = {t.strip("{}").split("|")[0] for t in tokens(text)}
        from ..notify.engine import build_digest
        for period in ("daily", "weekly"):
            if f"digest_{period}" in need:
                v[f"digest_{period}"] = await build_digest(self.pool, self.names, period)
        if "weekly_report" in need:
            from ..notify.report import build as build_report
            text, html = await build_report(self.pool, self.names)
            v["weekly_report"] = text
            ev.vars["_weekly_html"] = html          # имейлът получава HTML версията (виж _do)
        v["rule_name"] = rule.name
        return v

    async def _sched_loop(self) -> None:
        while not self._stop.is_set():
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=SCHED_TICK_S)
            except asyncio.TimeoutError:
                pass
            try:
                self.schedule_tick(dt.datetime.now(dt.timezone.utc))
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("automation: планировчик")

    def schedule_tick(self, utc: dt.datetime) -> int:
        """Една проверка на разписанията (тестваема). → брой емитирани събития."""
        n = 0
        for rule in self.rules.for_kind("schedule"):
            st = self.states.setdefault(rule.id, RuleState())
            ns = st.node("__sched")
            p = rule.params
            fire = False
            if p.get("cron"):
                ok, key = due(str(p["cron"]), utc, ns.get("minute"))
                if ok:
                    ns["minute"], fire = key, True
            elif p.get("every_s"):
                last = ns.get("last")
                if last is None or utc.timestamp() - last >= float(p["every_s"]):
                    ns["last"], fire = utc.timestamp(), True
            if fire:
                st.dirty.add("__sched")
                self.bus.publish(AutoEvent("schedule", utc.timestamp(), None, {"text": rule.name},
                                           source="schedule", target_rule=rule.id))
                n += 1
        return n

    # ------------------------------------------------------------------ pollers

    async def _poll_loop(self) -> None:
        while not self._stop.is_set():
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=POLL_S)
            except asyncio.TimeoutError:
                pass
            try:
                await self.poll_once()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("automation: poll")

    async def poll_once(self) -> int:
        n = 0
        for rule in self.rules.for_kind("node.silent"):
            hours = float(rule.params.get("hours", 12))
            st = self.states.setdefault(rule.id, RuleState())
            rows = await self.pool.fetch(
                "SELECT external_id, last_seen_at FROM devices WHERE protocol='meshtastic'"
                " AND external_id LIKE '!%' AND NOT muted AND NOT blocked"
                " AND last_seen_at < now() - make_interval(secs => $1)"
                " AND first_seen_at < now() - make_interval(secs => $1) LIMIT 500", hours * 3600)
            silent = {r["external_id"].lower(): r["last_seen_at"] for r in rows}
            for node, ls in silent.items():
                ns = st.node(node)
                if ns.get("silent"):
                    continue
                ns["silent"] = True
                st.dirty.add(node)
                self.bus.publish(AutoEvent("node.silent", time.time(), node, {
                    "value": round((dt.datetime.now(dt.timezone.utc) - ls).total_seconds() / 3600, 1),
                    "threshold": hours}, source="poll", target_rule=rule.id, test=is_test_id(node)))
                n += 1
            for node, ns in st.nodes.items():
                if ns.get("silent") and node not in silent:
                    ns["silent"] = False
                    st.dirty.add(node)
        for rule in self.rules.for_kind("gateway.down"):
            minutes = float(rule.params.get("minutes", 10))
            st = self.states.setdefault(rule.id, RuleState())
            rows = await self.pool.fetch(
                "SELECT gateway_id, last_heard FROM gateways WHERE kind='mqtt'"
                " AND last_heard < now() - make_interval(mins => $1) AND last_heard > now() - interval '30 days'",
                minutes)
            down = {r["gateway_id"].lower(): r["last_heard"] for r in rows}
            for gw, lh in down.items():
                ns = st.node(gw)
                if ns.get("down"):
                    continue
                ns["down"] = True
                st.dirty.add(gw)
                self.bus.publish(AutoEvent("gateway.down", time.time(), gw if gw.startswith("!") else None, {
                    "gateway": gw, "value": round((dt.datetime.now(dt.timezone.utc) - lh).total_seconds() / 60),
                    "threshold": minutes, "name": gw}, source="poll", target_rule=rule.id, test=is_test_id(gw)))
                n += 1
            for gw, ns in st.nodes.items():
                if ns.get("down") and gw not in down:
                    ns["down"] = False
                    st.dirty.add(gw)
        for rule in self.rules.for_kind("bridge.guard"):
            p = rule.params
            st = self.states.setdefault(rule.id, RuleState())
            ns = st.node("__guard")
            cnt = await self.pool.fetchval(
                "SELECT coalesce(sum(n),0) FROM bridge_counters_1m WHERE guard=$1 AND verdict=$2"
                " AND minute > now() - make_interval(mins => $3)"
                " AND ($4::uuid IS NULL OR bridge_id = $4::uuid)",
                p["guard"], p.get("verdict", "block"), int(p.get("window_min", 5)), p.get("bridge_id"))
            cnt = int(cnt or 0)
            if cnt > float(p["gt"]):
                if not ns.get("over"):
                    ns["over"] = True
                    st.dirty.add("__guard")
                    self.bus.publish(AutoEvent("bridge.guard", time.time(), None, {
                        "metric": p["guard"], "value": cnt, "threshold": p["gt"], "name": p["guard"],
                        "bridge": p.get("bridge_id") or "всички"}, source="poll", target_rule=rule.id))
                    n += 1
            elif ns.get("over"):
                ns["over"] = False
                st.dirty.add("__guard")
        return n

    # ------------------------------------------------------------------ паритет

    async def sync_parity(self) -> None:
        """Една парити правила (origin=parity) на канал: мач на темата (+ бриф при
        digest_hour). Вика се при старт и при всяка промяна на канал."""
        chans = await self.pool.fetch("SELECT id, name, topic_pattern, config, enabled FROM notification_channels")
        have = {(str(r["channel_ref"]), r["name"]): r for r in await self.pool.fetch(
            "SELECT id, name, channel_ref, enabled, trigger, actions FROM automation_rules WHERE origin='parity'")}
        want_keys = set()
        for c in chans:
            cid = str(c["id"])
            cfg = _jl(c["config"], {})
            specs = [(f"parity: {c['name']}",
                      {"kind": "mqtt.topic", "params": {"topic_pattern": c["topic_pattern"]}},
                      [{"type": "notify", "params": {"channel_id": cid, "legacy": True, "gate": True}}])]
            dh = cfg.get("digest_hour")
            if isinstance(dh, int) and not isinstance(dh, bool) and 0 <= dh <= 23:
                specs.append((f"parity-digest: {c['name']}",
                              {"kind": "schedule", "params": {"cron": f"0 {dh} * * *"}},
                              [{"type": "notify", "params": {"channel_id": cid, "template": "{digest_daily}",
                                                              "severity": "info"}}]))
            for name, trig, acts in specs:
                want_keys.add((cid, name))
                cur = have.get((cid, name))
                if cur is None:
                    await self.pool.execute(
                        "INSERT INTO automation_rules (name, description, enabled, origin, trigger, conditions,"
                        " actions, limits, channel_ref, created_by) SELECT $1::text,$2::text,$3::boolean,'parity',"
                        "$4::jsonb,'[]'::jsonb,$5::jsonb,'{\"max_fires_per_min\":600}'::jsonb,c.id,'parity'"
                        " FROM notification_channels c WHERE c.id = $6::uuid FOR KEY SHARE OF c"   # изтрит → нищо
                        " ON CONFLICT (name) DO NOTHING",
                        name, "Автоматично: повтаря днешното известяване по тема (паритет, Ф11/6)",
                        bool(c["enabled"]), json.dumps(trig), json.dumps(acts), cid)
                elif (bool(cur["enabled"]) != bool(c["enabled"]) or _jl(cur["trigger"], {}) != trig
                      or _jl(cur["actions"], []) != acts):
                    await self.pool.execute(
                        "UPDATE automation_rules SET enabled=$2, trigger=$3::jsonb, actions=$4::jsonb,"
                        " updated_at=now() WHERE id=$1", cur["id"], bool(c["enabled"]),
                        json.dumps(trig), json.dumps(acts))
        for key, cur in have.items():
            if key not in want_keys:       # премахнат бриф час
                await self.pool.execute("DELETE FROM automation_rules WHERE id=$1", cur["id"])
        await self.reload()

    async def parity_stats(self, hours: int = 24) -> dict:
        legacy = {str(r["channel_id"]): dict(r) for r in await self.pool.fetch(
            "SELECT channel_id, count(*) FILTER (WHERE status='sent') AS sent,"
            " count(*) FILTER (WHERE status='failed') AS failed,"
            " count(*) FILTER (WHERE status='skipped') AS skipped"
            " FROM notification_log WHERE source='legacy' AND ts > now() - make_interval(hours => $1)"
            " AND topic <> 'meshgate/test' GROUP BY channel_id", hours)}
        shadow = {r["ch"]: r["n"] for r in await self.pool.fetch(
            "SELECT elem->>'channel_id' AS ch, count(*) AS n FROM automation_runs r"
            " CROSS JOIN LATERAL jsonb_array_elements(coalesce(r.trace->'sends','[]'::jsonb)) elem"
            " WHERE r.shadow AND r.ts > now() - make_interval(hours => $1) AND elem->>'type'='notify'"
            " GROUP BY 1", hours)}
        live = {str(r["channel_id"]): dict(r) for r in await self.pool.fetch(
            "SELECT channel_id, count(*) FILTER (WHERE status='sent') AS sent,"
            " count(*) FILTER (WHERE status='failed') AS failed FROM notification_log"
            " WHERE source='parity' AND ts > now() - make_interval(hours => $1) GROUP BY channel_id", hours)}
        names = {str(r["id"]): r["name"] for r in await self.pool.fetch("SELECT id, name FROM notification_channels")}
        per = []
        for cid, nm in names.items():
            ls = int((legacy.get(cid) or {}).get("sent", 0))
            sh = int(shadow.get(cid, 0))
            lv = int((live.get(cid) or {}).get("sent", 0))
            ref = ls if self.mode == "legacy" else max(ls, lv)
            per.append({"channel_id": cid, "channel": nm, "legacy_sent": ls, "shadow_would_send": sh,
                        "new_sent": lv, "delta": sh - ls if self.mode == "legacy" else lv - ls,
                        "ok": abs(sh - ls) <= max(2, round(0.05 * ls)) if self.mode == "legacy" else True,
                        "legacy_failed": int((legacy.get(cid) or {}).get("failed", 0)),
                        "new_failed": int((live.get(cid) or {}).get("failed", 0))})
        tot_l = sum(p["legacy_sent"] for p in per)
        tot_s = sum(p["shadow_would_send"] for p in per)
        tot_n = sum(p["new_sent"] for p in per)
        ready = self.mode == "legacy" and all(p["ok"] for p in per) and (tot_l + tot_s) > 0
        return {"mode": self.mode, "window_h": hours,
                "legacy": {"sent": tot_l, "failed": sum(p["legacy_failed"] for p in per)},
                "shadow": {"would_send": tot_s}, "new": {"sent": tot_n, "failed": sum(p["new_failed"] for p in per)},
                "per_channel": per, "ready_to_switch": ready,
                "note": ("Готово за превключване: сенчестите изпращания съвпадат със старите (±5%)." if ready else
                         "Още не се препоръчва превключване — изчакай 24 ч данни и съвпадение по канали."
                         if self.mode == "legacy" else "Работи новият двигател.")}

    # ------------------------------------------------------------------ dry-run

    async def dry_run(self, defn: RuleDefinition, hours: int = 24, limit: int = 500) -> dict:
        """Върху последните подходящи събития — БЕЗ странични ефекти: нищо не се
        праща, нищо не се записва (нито състояние, нито журнал)."""
        from .engine import CompiledRule as CR
        rule = CR(id="dry", name=defn.name, enabled=True, origin="user", kind=defn.trigger.kind,
                  params=defn.trigger.params, conditions=list(defn.conditions),
                  actions=[{"type": a.type, "params": a.params} for a in defn.actions],
                  limits=defn.limits.model_copy(update={"dry_run": True}))
        st = RuleState()
        res: dict[str, Any] = {"events_scanned": 0, "would_fire": 0, "skipped": 0, "samples": []}
        events: list[AutoEvent] = []
        kind = rule.kind
        if kind in ("mqtt.topic", "mesh.text", "mesh.telemetry", "mesh.position"):
            rows = await self.pool.fetch(
                "SELECT * FROM (SELECT extract(epoch FROM e.ts) AS ts, p.topic, p.origin, e.event_type,"
                " e.payload->'decoded' AS dec FROM events e JOIN packets p ON p.id = e.packet_id"
                " WHERE e.ts > now() - make_interval(hours => $1) ORDER BY e.ts DESC LIMIT $2) t"
                " ORDER BY ts ASC", hours, limit)
            for r in rows:
                dec = _jl(r["dec"], {})
                if not isinstance(dec, dict):
                    continue
                if kind == "mqtt.topic" and not mqtt_match(rule.params.get("topic_pattern", "#"), r["topic"]):
                    continue
                events.extend(events_from_decoded(r["topic"], dec, r["origin"] or "local", r["event_type"],
                                                  {kind}, float(r["ts"])))
        elif kind == "schedule":
            events = [AutoEvent("schedule", time.time(), None, {"text": defn.name}, target_rule="dry")]
        else:
            res["note"] = f"За {kind} няма исторически събития — използвай валидиране; правилото ще се задейства на живо."
        channels = self.notify.channels if self.notify else {}
        for ev in events:
            res["events_scanned"] += 1
            v = await self.enrich(ev)
            if ev.kind == "schedule":
                v = await self._schedule_vars(ev, v) if False else v
            d = evaluate(rule, ev, v, st, ev.ts, channels=channels, gate=None, now_mono=ev.ts)
            if d.status == "nomatch":
                continue
            if d.status == "skipped":
                res["skipped"] += 1
                continue
            res["would_fire"] += 1
            if len(res["samples"]) < 20:
                res["samples"].append({"ts": dt.datetime.fromtimestamp(ev.ts, dt.timezone.utc).isoformat(),
                                       "node_id": ev.node_id, "steps": d.steps,
                                       "would_do": [{k: a[k] for k in a if k in ("type", "channel", "text", "bytes", "topic", "url", "key", "tag", "value")} for a in d.actions]})
        return res

    def stats(self) -> dict:
        return {"mode": self.mode, "rules": len(self.rules.rules), "bus": self.bus.stats(),
                "counters": dict(self.counters), "events_out": self.events_out,
                "journal_pending": len(self._journal), "last_error": self.last_error,
                "cpu": {**{k: round(v, 4) for k, v in self.cpu.items()},
                        "uptime_s": round(time.monotonic() - self.started_at, 1)},
                "events_publisher": ({"connected": self.publisher.connected, "sent": self.publisher.sent,
                                      "dropped": self.publisher.dropped, "queued": len(self.publisher.q)}
                                     if self.publisher else None)}
