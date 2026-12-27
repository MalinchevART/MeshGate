"""AutoEvent — нормализираното събитие на шината (08 §2): вид + атрибуция + плосък
речник с променливи. Един пакет може да даде няколко събития (mqtt.topic за
паритета с известията + mesh.text/telemetry/position)."""

from __future__ import annotations

import fnmatch
import re
import time
import uuid
from datetime import datetime, timezone
from dataclasses import dataclass, field
from typing import Any

from ..version import VERSION

# kinds, които шината познава (повече от тригерите: node.new е производно)
INGEST_KINDS = ("mqtt.topic", "mesh.text", "mesh.telemetry", "mesh.position")


@dataclass
class AutoEvent:
    kind: str
    ts: float = field(default_factory=time.time)
    node_id: str | None = None
    vars: dict[str, Any] = field(default_factory=dict)
    topic: str | None = None
    origin: str = "local"
    decoded: dict | None = None        # суровият decoded блок (legacy рендер на известията)
    depth: int = 0                     # дълбочина на веригата (събитие от действие на правило)
    source: str = "ingest"
    target_rule: str | None = None     # за schedule/polled/hook: само това правило
    names_info: dict | None = None     # NameResolver.info (попълва се от worker-а)
    test: bool = False                 # от тестовата мрежа (msh/TEST/…): само правилата „TST-…“, не излиза навън

    def public(self) -> dict:
        """JSON v1 за mg/events/<kind> (A16)."""
        v = self.vars
        ni = self.names_info or {}
        return {
            "v": 1, "kind": self.kind, "ts": round(self.ts, 3),
            "node": ({"id": self.node_id, "name": ni.get("title") or v.get("name"),
                      "long_name": ni.get("long_name"), "short_name": ni.get("short_name")}
                     if self.node_id else None),
            "gateway": v.get("gateway"), "channel": v.get("channel"),
            "data": {k: val for k, val in v.items()
                     if not k.startswith("_") and isinstance(val, (str, int, float, bool, type(None)))},
        }

    def nm(self, instance: str, version: str = VERSION) -> dict:
        """nm.event.v1 (docs/18-nm-event-v1.md): общият плик на събитията на комплекта.
        Данните са същите като в `public()`; добавени са стабилен id, RFC3339 време,
        източник (продукт/инстанция), тежест, предмет и зона на трафика."""
        from ..zones.classify import classify
        v = self.vars
        ni = self.names_info or {}
        sev = str(v.get("severity") or "info")
        return {
            "schema": NM_SCHEMA, "id": str(uuid.uuid4()), "ts": _rfc3339(self.ts),
            "source": {"product": "meshgate", "instance": safe_instance(instance), "version": version},
            "kind": self.kind,
            "severity": sev if sev in ("info", "warn", "critical") else "info",
            "subject": (v["_subject"] if isinstance(v.get("_subject"), dict) else
                        {"type": "node", "id": self.node_id,
                         "name": ni.get("title") or v.get("name"),
                         "long_name": ni.get("long_name"), "short_name": ni.get("short_name")}
                        if self.node_id else None),
            "gateway": v.get("gateway"), "channel": v.get("channel"),
            "zone": classify(self.topic or "", origin=self.origin).zone if self.topic else None,
            "data": {k: val for k, val in v.items()
                     if not k.startswith("_") and isinstance(val, (str, int, float, bool, type(None)))},
        }


NM_SCHEMA = "nm.event.v1"
NM_STATUS_SCHEMA = "nm.status.v1"
_INSTANCE_RE = re.compile(r"[^A-Za-z0-9_-]")


def safe_instance(instance: str | None) -> str:
    """Името на инстанцията е едно ниво на MQTT тема: без / + # и интервали."""
    return _INSTANCE_RE.sub("-", (instance or "main").strip())[:48] or "main"


def nm_event_topic(instance: str, kind: str) -> str:
    """Ф7: всички anomaly.* видове (вкл. anomaly.resolved) са на ЕДНА тема …/events/anomaly —
    видът е в плика (kind), така абонатът слуша едно място."""
    if kind.startswith("anomaly."):
        kind = "anomaly"
    return f"nm/meshgate/{safe_instance(instance)}/events/{kind}"


def nm_status_topic(instance: str) -> str:
    return f"nm/meshgate/{safe_instance(instance)}/status"


def nm_status_payload(instance: str, state: str, version: str = VERSION,
                      extra: dict | None = None) -> bytes:
    """nm.status.v1. Центърът (ADR-012) добавя плоските полета product, instance,
    version, ui_url, api_url, health — `source`/`state` остават за съвместимост."""
    import json
    inst = safe_instance(instance)
    d = {
        "schema": NM_STATUS_SCHEMA, "state": state,
        "source": {"product": "meshgate", "instance": inst, "version": version},
        "ts": _rfc3339(time.time()),
    }
    if extra:
        d.update({"product": "meshgate", "instance": inst, "version": version})
        for k in ("ui_url", "api_url", "health", "reason", "capabilities", "contracts",
                  "mode_outbound", "backup_age_s"):
            if extra.get(k) is not None:
                d[k] = extra[k]
        if state == "offline":
            d["health"] = "down"
    return json.dumps(d, ensure_ascii=False).encode("utf-8")


def meshgate_self_links(public_url: str | None) -> dict:
    """ui_url/api_url на MeshGate за статуса: абсолютни, ако е зададен
    MESHGATE_PUBLIC_URL, иначе относителни пътища зад Traefik."""
    base = (public_url or "").rstrip("/")
    return {"ui_url": f"{base}/" if base else "/", "api_url": f"{base}/api" if base else "/api"}


def deep_link(v: dict, public_url: str | None) -> str:
    """№31: постоянен адрес „отвори в Гейта“ за шаблоните ({link}): аномалия → /anomalies/<id>,
    иначе възел → /nodes/!id, иначе гейт → /gateways/!id; без нищо от тях → началото."""
    from urllib.parse import quote
    base = (public_url or "").rstrip("/")
    aid = v.get("anomaly_id")
    nid, gw = v.get("node_id"), v.get("gateway")
    if aid not in (None, ""):
        path = f"/anomalies/{quote(str(aid), safe='')}"
    elif isinstance(nid, str) and nid.startswith("!"):
        path = f"/nodes/{quote(nid, safe='!')}"
    elif isinstance(gw, str) and gw.startswith("!"):
        path = f"/gateways/{quote(gw, safe='!')}"
    else:
        path = "/"
    return f"{base}{path}"


def _rfc3339(t: float) -> str:
    return datetime.fromtimestamp(t, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _num(v: Any) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def hops_from(d: dict) -> int | None:
    hs, hl = d.get("hop_start"), d.get("hop_limit")
    if isinstance(hs, int) and isinstance(hl, int) and hs > 0 and hl <= hs:
        return hs - hl
    return d.get("hops") if isinstance(d.get("hops"), int) else None


def events_from_decoded(topic: str, decoded: dict | None, origin: str, ptype: str | None,
                        wanted: set[str] | None = None, ts: float | None = None) -> list[AutoEvent]:
    """Единственият нормализатор: от `decoded` блока на ingest (или от events.payload
    при dry-run) → AutoEvent-и. `wanted` ограничава видовете (спестява работа)."""
    d = decoded or {}
    t = time.time() if ts is None else ts
    bridge = origin[7:] if origin.startswith("bridge:") else None
    base = {
        "topic": topic, "origin": origin, "severity": str(d.get("severity") or "info"),
        "channel": d.get("channel"), "gateway": d.get("gateway"),
        "hops": hops_from(d), "snr": _num(d.get("snr")), "rssi": _num(d.get("rssi")),
        "via_mqtt": d.get("via_mqtt") if isinstance(d.get("via_mqtt"), bool) else None,
        "bridge": bridge or "direct", "portnum": d.get("portnum"),
        "text": d.get("text") if isinstance(d.get("text"), str) else None,
        "battery": _num(d.get("battery")), "voltage": _num(d.get("voltage")),
        "temperature": _num(d.get("temperature")), "channel_util": _num(d.get("channel_util")),
        "lat": _num(d.get("lat")), "lng": _num(d.get("lng")),
    }
    node = d.get("node") if isinstance(d.get("node"), str) else None
    out: list[AutoEvent] = []

    def add(kind: str) -> None:
        if wanted is None or kind in wanted:
            out.append(AutoEvent(kind, t, node, dict(base), topic, origin, d))

    add("mqtt.topic")
    pt = ptype or ""
    if pt == "meshtastic-text" and base["text"] is not None:
        add("mesh.text")
    if pt == "meshtastic-telemetry" or any(
            base[k] is not None for k in ("voltage", "temperature", "channel_util")):
        if node:
            add("mesh.telemetry")
    if base["lat"] is not None and base["lng"] is not None and pt in ("meshtastic-position", "") and node:
        add("mesh.position")
    return out


def kind_matches(pattern: str, kind: str) -> bool:
    return fnmatch.fnmatchcase(kind, pattern)
