"""№22: галерия n8n шаблони — готови потоци, вързани за mg/events/<вид>, с примерно събитие
от собствените данни. Потокът е обикновен n8n JSON (импорт: Workflows → Import from file);
тайните (MQTT/Telegram/SMTP креденшъли) остават за замяна — в шаблона няма нито една."""
from __future__ import annotations

import copy
import time

# видове, за които има смисъл (mg/events/<вид>; DEFAULT_EVENTS_OUT в automation/service.py)
ANOMALY_KINDS = ["anomaly.flood", "anomaly.spoof", "anomaly.gateway_silent", "anomaly.misconfig_gw",
                 "anomaly.bridge_degraded", "anomaly.resolved"]
CRITICAL_KINDS = ["critical.battery", "critical.silence", "critical.deadletter", "critical.geofence", "critical.system"]

TEMPLATES: list[dict] = [
    {"id": "anomaly-telegram", "title": "Аномалия → Telegram", "kinds": ANOMALY_KINDS, "default_kind": "anomaly.flood",
     "action": "telegram", "desc": "Съобщение в Telegram при всяка аномалия от избрания вид."},
    {"id": "critical-email", "title": "Критично събитие → имейл", "kinds": CRITICAL_KINDS, "default_kind": "critical.battery",
     "action": "email", "desc": "Имейл при критично събитие (батерия, мълчание, мъртви букви, геозона, здраве на Гейта)."},
    {"id": "node-new-telegram", "title": "Нов възел → Telegram", "kinds": ["node.new"], "default_kind": "node.new",
     "action": "telegram", "desc": "Известие, когато Гейтът види възел за първи път."},
    {"id": "event-http", "title": "Събитие → външен HTTP адрес", "kinds": ANOMALY_KINDS + CRITICAL_KINDS + ["node.new"],
     "default_kind": "anomaly.flood", "action": "http", "desc": "Препраща събитието като JSON към ваш уебхук (Slack, Discord, ntfy, свой сървър)."},
]

TEXT_EXPR = ("={{ ($json.severity === 'critical' ? '🔴 ' : '⚠️ ') + $json.kind + ': ' + "
             "($json.data.text || $json.data.explain || $json.data.message || '') + "
             "($json.node ? ' (' + $json.node.id + ($json.node.name && $json.node.name !== $json.node.id ? ' · ' + $json.node.name : '') + ')' : '') }}")


def _node(i: str, name: str, typ: str, ver: float, pos: list[int], params: dict, creds: dict | None = None) -> dict:
    n = {"parameters": params, "id": i, "name": name, "type": typ, "typeVersion": ver, "position": pos}
    if creds:
        n["credentials"] = creds
    return n


def build_workflow(tpl: dict, kind: str) -> dict:
    """n8n workflow JSON за шаблон + вид. Темата е ТОЧНАТА mg/events/<вид>."""
    if kind not in tpl["kinds"]:
        raise ValueError("видът не е в този шаблон")
    topic = f"mg/events/{kind}"
    trig = _node("t1", f"MeshGate: {kind}", "n8n-nodes-base.mqttTrigger", 1, [0, 0],
                 {"topics": topic, "options": {"jsonParseBody": True, "onlyMessage": True}},
                 {"mqtt": {"id": "REPLACE_ME", "name": "MQTT MeshGate (замени)"}})
    act = tpl["action"]
    if act == "telegram":
        a = _node("a1", "Telegram", "n8n-nodes-base.telegram", 1.2, [300, 0],
                  {"chatId": "REPLACE_ME", "text": TEXT_EXPR, "additionalFields": {}},
                  {"telegramApi": {"id": "REPLACE_ME", "name": "Telegram (замени)"}})
    elif act == "email":
        a = _node("a1", "Имейл", "n8n-nodes-base.emailSend", 2.1, [300, 0],
                  {"fromEmail": "meshgate@example.local", "toEmail": "REPLACE_ME@example.com",
                   "subject": "=MeshGate: {{ $json.kind }}", "emailFormat": "text", "text": TEXT_EXPR, "options": {}},
                  {"smtp": {"id": "REPLACE_ME", "name": "SMTP (замени)"}})
    else:
        a = _node("a1", "HTTP заявка", "n8n-nodes-base.httpRequest", 4.2, [300, 0],
                  {"method": "POST", "url": "REPLACE_ME", "sendBody": True, "specifyBody": "json",
                   "jsonBody": "={{ JSON.stringify($json) }}", "options": {}})
    return {"name": f"MeshGate - {tpl['title']} ({kind})", "nodes": [trig, a],
            "connections": {trig["name"]: {"main": [[{"node": a["name"], "type": "main", "index": 0}]]}},
            "active": False, "settings": {"executionOrder": "v1"}, "pinData": {}, "tags": [],
            "meta": {"templateCredsSetupCompleted": False}}


def get_template(tid: str) -> dict | None:
    return next((t for t in TEMPLATES if t["id"] == tid), None)


def public_list() -> list[dict]:
    return [{"id": t["id"], "title": t["title"], "desc": t["desc"], "kinds": t["kinds"], "default_kind": t["default_kind"],
             "action": t["action"]} for t in TEMPLATES]


async def sample_event(pool, names, kind: str, anomaly_id: int | None = None) -> dict:
    """Примерно събитие (форма като на mg/events/<вид>) от СОБСТВЕНИТЕ данни; без такива — синтетично, с флаг."""
    from ..automation.events import AutoEvent
    vars_: dict = {}
    node_id = None
    real = False
    try:
        if kind.startswith("anomaly."):
            k = kind.split(".", 1)[1]
            if anomaly_id is not None:
                r = await pool.fetchrow("SELECT id, kind, subject, score, explain, status FROM net_anomalies WHERE id = $1", anomaly_id)
            elif k == "resolved":
                r = await pool.fetchrow("SELECT id, kind, subject, score, explain, status FROM net_anomalies WHERE status='resolved' ORDER BY resolved_at DESC NULLS LAST LIMIT 1")
            else:
                r = await pool.fetchrow("SELECT id, kind, subject, score, explain, status FROM net_anomalies WHERE kind = $1 ORDER BY last_ts DESC LIMIT 1", k)
            if r:
                real = True
                vars_ = {"severity": "warn", "text": r["explain"], "explain": r["explain"], "subject": r["subject"],
                         "score": float(r["score"]), "anomaly_id": r["id"], "status": r["status"]}
                node_id = r["subject"] if str(r["subject"]).startswith("!") else None
        elif kind.startswith("critical."):
            r = await pool.fetchrow("SELECT event_key, severity, payload FROM critical_events WHERE kind = $1 ORDER BY last_seen_at DESC LIMIT 1", kind.split(".", 1)[1])
            if r:
                real = True
                vars_ = {"severity": r["severity"], "text": r["event_key"], "event_key": r["event_key"]}
                if str(r["event_key"]).split(":")[-1].startswith("!"):
                    node_id = str(r["event_key"]).split(":")[-1]
        elif kind == "node.new":
            r = await pool.fetchrow("SELECT node_id FROM node_registry ORDER BY first_seen DESC NULLS LAST LIMIT 1")
            if r:
                real = True
                node_id = r["node_id"]
                vars_ = {"severity": "info", "text": "нов възел"}
    except Exception:
        real = False
    if not vars_:
        vars_ = {"severity": "critical" if kind.startswith("critical") else "warn", "text": f"примерно събитие {kind}"}
    ni = None
    if node_id and names is not None:
        try:
            ni = await names.info(node_id)       # безименен възел → ID-то му (резолверът не измисля имена)
        except Exception:
            ni = None
    ev = AutoEvent(kind=kind, ts=time.time(), node_id=node_id, vars=copy.deepcopy(vars_), names_info=ni)
    return {"topic": f"mg/events/{kind}", "payload": ev.public(), "from_own_data": real}
