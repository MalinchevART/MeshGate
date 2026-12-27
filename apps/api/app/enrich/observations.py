"""Ф6: чиста логика на обогатяването (без I/O) — извличане на наблюдения от
декодиран mesh пакет, сливане по доверие, статус и изведена позиция.

Всяко наблюдение е (възел, атрибут, стойност, източник, доверие, гейт, мост,
зона). Доверие по източник (06 §3 Т.9): nodeinfo 1.0, mapreport 0.9,
position 0.9, traceroute 0.7, neighbor 0.6, telemetry 0.8, probe 0.8,
inferred ≤ 0.5 (позицията по центроид — 0.3)."""

import hashlib
import json
import math
from dataclasses import dataclass, field

from ..names import normalize_name

CONF = {
    "nodeinfo": 1.0, "mapreport": 0.9, "position": 0.9, "telemetry": 0.8,
    "probe": 0.8, "traceroute": 0.7, "neighbor": 0.6, "inferred": 0.3,
}
SOURCES = tuple(CONF)
IDENTITY_TYPES = ("meshtastic-nodeinfo", "meshtastic-map")   # пакети, носещи име
STOPPED_CONF_CAP = 0.8   # име от недоверен гейт / спрян пакет (П2) — не бие собствените източници
# „Летливи" атрибути: един ред на (възел, атрибут, източник, гейт, мост), стойността
# се замества с последната. Останалите са „състояние": един ред на различна
# стойност (история на промените, seen_count брои повторенията).
VOLATILE = {"position", "device_metrics", "neighbors", "route", "route_back",
            "num_online", "neighbor_of"}
NAME_ATTRS = ("long_name", "short_name")
MAX_NEIGHBORS = 16
MAX_ROUTE = 16


@dataclass
class Observation:
    node_id: str
    attr: str
    value: object
    source: str
    gateway_id: str | None = None
    bridge_id: str | None = None
    zone: str | None = None
    ts: float = 0.0
    confidence: float | None = None
    vkey: str | None = None      # None → по стойността (състояние) / '' (летливо)

    def __post_init__(self):
        if self.confidence is None:
            self.confidence = CONF.get(self.source, 0.5)
        if self.vkey is None:
            self.vkey = "" if self.attr in VOLATILE else value_key(self.value)

    def key(self) -> tuple:
        return (self.node_id, self.attr, self.source, self.gateway_id or "",
                self.bridge_id or "", self.vkey)


def value_key(value) -> str:
    return hashlib.md5(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                  default=str).encode()).hexdigest()


def valid_position(lat, lng) -> bool:
    if not isinstance(lat, (int, float)) or not isinstance(lng, (int, float)):
        return False
    if isinstance(lat, bool) or isinstance(lng, bool):
        return False
    return -90 <= lat <= 90 and -180 <= lng <= 180 and not (lat == 0 and lng == 0)


def _pos_value(lat, lng, alt=None) -> dict:
    v = {"lat": round(float(lat), 5), "lng": round(float(lng), 5)}
    if isinstance(alt, int) and not isinstance(alt, bool):
        v["alt"] = alt
    return v


def _valid_id(x) -> bool:
    return isinstance(x, str) and len(x) == 9 and x.startswith("!")


def extract(mesh: dict | None, sender: str | None, gateway: str | None,
            bridge_id: str | None = None, zone: str | None = None,
            ts: float = 0.0) -> tuple[list[Observation], set[str]]:
    """mesh (envelope_info/decode_envelope_protobuf) → (наблюдения, видени ID-та).
    Видените ID-та (подател, гейт, съседи, хопове на маршрут) попадат в регистъра
    като „непознати", ако още ги няма."""
    seen: set[str] = set()
    obs: list[Observation] = []
    if not mesh:
        return obs, seen
    sender = sender if _valid_id(sender) else None
    gateway = gateway if _valid_id(gateway) else None
    if sender:
        seen.add(sender)
    if gateway:
        seen.add(gateway)
    ptype = mesh.get("packet_type")
    base = dict(gateway_id=gateway, bridge_id=bridge_id, zone=zone, ts=ts)

    def add(node, attr, value, source, **kw):
        if node and value is not None and value != "":
            obs.append(Observation(node, attr, value, source, **{**base, **kw}))

    if ptype == "meshtastic-nodeinfo" and sender:
        u = mesh.get("user") or {}
        if not u.get("id_mismatch"):
            for attr in ("long_name", "short_name"):
                add(sender, attr, normalize_name(u.get(attr))[0], "nodeinfo")
            add(sender, "hw_model", u.get("hw_model"), "nodeinfo")
            add(sender, "role", u.get("role"), "nodeinfo")
            add(sender, "pubkey_fp", u.get("pubkey_fp"), "nodeinfo")
    elif ptype == "meshtastic-map":
        # MAP_REPORT описва възела, който го публикува (в MQTT това е гейтът) — като в ingest
        target = gateway or sender
        mr = mesh.get("map_report") or {}
        u = mesh.get("user") or {}
        if target:
            seen.add(target)
            for attr in ("long_name", "short_name"):
                add(target, attr, normalize_name(mr.get(attr) or u.get(attr))[0], "mapreport")
            add(target, "hw_model", mr.get("hw_model", u.get("hw_model")), "mapreport")
            add(target, "role", mr.get("role", u.get("role")), "mapreport")
            add(target, "firmware", mr.get("firmware"), "mapreport")
            add(target, "region", mr.get("region"), "mapreport")
            add(target, "modem_preset", mr.get("modem_preset"), "mapreport")
            add(target, "num_online", mr.get("num_online"), "mapreport")
            lat, lng = mr.get("lat", mesh.get("lat")), mr.get("lng", mesh.get("lng"))
            if valid_position(lat, lng):
                add(target, "position", _pos_value(lat, lng, mr.get("alt")), "mapreport")
    elif ptype == "meshtastic-position" and sender:
        if valid_position(mesh.get("lat"), mesh.get("lng")):
            add(sender, "position", _pos_value(mesh["lat"], mesh["lng"], mesh.get("alt")), "position")
    elif ptype == "meshtastic-neighbor" and sender:
        nbs = [n for n in (mesh.get("neighbors") or []) if isinstance(n, dict) and _valid_id(n.get("node"))]
        nbs = nbs[:MAX_NEIGHBORS]
        if nbs:
            add(sender, "neighbors", [{"node": n["node"], "snr": n.get("snr")} for n in nbs], "neighbor")
            for n in nbs:
                seen.add(n["node"])
                add(n["node"], "neighbor_of", {"node": sender, "snr": n.get("snr")}, "neighbor",
                    vkey=sender)
    elif ptype == "meshtastic-traceroute" and sender:
        for attr in ("route", "route_back"):
            hops = [h for h in (mesh.get(attr) or []) if _valid_id(h)][:MAX_ROUTE]
            if hops:
                add(sender, attr, hops, "traceroute")
                seen.update(hops)
    elif ptype == "meshtastic-telemetry" and sender:
        dm = {k: mesh.get(src) for k, src in (
            ("battery", "battery"), ("voltage", "voltage"), ("channel_util", "channel_util"),
            ("air_util_tx", "air_util_tx"), ("uptime", "uptime")) if isinstance(mesh.get(src), (int, float))
            and not isinstance(mesh.get(src), bool)}
        if dm:
            add(sender, "device_metrics", dm, "telemetry")
    return obs, seen


# ---- сливане по доверие --------------------------------------------------------

def merge_current(rows: list[dict]) -> dict[str, dict]:
    """Текуща стойност на атрибут: най-високо доверие, при равенство — най-новото.
    rows: {attr, value, source, confidence, ts(float|datetime)}."""
    best: dict[str, dict] = {}
    for r in rows:
        cur = best.get(r["attr"])
        k = (r["confidence"], _tsnum(r["ts"]))
        if cur is None or k > (cur["confidence"], _tsnum(cur["ts"])):
            best[r["attr"]] = r
    return best


def _tsnum(t) -> float:
    return t.timestamp() if hasattr(t, "timestamp") else float(t or 0)


# ---- статус ------------------------------------------------------------------

def derive_status(has_nodeinfo_name: bool, has_any_name: bool, has_hw_or_role: bool,
                  has_real_position: bool, has_firmware: bool = False) -> str:
    """known: името е дошло от самия възел (NODEINFO). partial: има някакви
    собствени данни (име от MAP_REPORT, hw/роля/firmware, реална позиция).
    unknown: само ID. Телеметрия/съседи/изведена позиция не правят възела „известен"."""
    if has_nodeinfo_name:
        return "known"
    if has_any_name or has_hw_or_role or has_real_position or has_firmware:
        return "partial"
    return "unknown"


STATUS_RANK = {"unknown": 0, "partial": 1, "known": 2}


def missing_attrs(reg: dict) -> list[str]:
    """Какво още липсва за „известен" (за /nodes/unknown)."""
    out = []
    if not (reg.get("long_name") or reg.get("short_name")):
        out.append("name")
    if reg.get("hw_model") is None:
        out.append("hw_model")
    if reg.get("role") is None:
        out.append("role")
    if not reg.get("pubkey_fp"):
        out.append("pubkey")
    pos = reg.get("last_position")
    if not pos:
        out.append("position")
    return out


# ---- изведена позиция --------------------------------------------------------

def snr_weight(snr: float) -> float:
    """Тежест на гейт по SNR: линейна в dB, изместена, ограничена отдолу —
    SNR −20 → 0.5; 0 → 20; +10 → 30. По-силен сигнал = по-близо."""
    return max(float(snr) + 20.0, 0.5)


def snr_weighted_centroid(points: list[tuple[float, float, float]]) -> tuple[float, float] | None:
    """points: (lat, lng, snr) на гейтовете, чули възела на хоп 0. Средно на
    единичните 3D вектори с тегло snr_weight → (lat, lng) или None."""
    x = y = z = wsum = 0.0
    for lat, lng, snr in points:
        if not valid_position(lat, lng) or snr is None:
            continue
        w = snr_weight(snr)
        la, lo = math.radians(lat), math.radians(lng)
        x += w * math.cos(la) * math.cos(lo)
        y += w * math.cos(la) * math.sin(lo)
        z += w * math.sin(la)
        wsum += w
    if wsum <= 0:
        return None
    x, y, z = x / wsum, y / wsum, z / wsum
    hyp = math.hypot(x, y)
    return round(math.degrees(math.atan2(z, hyp)), 6), round(math.degrees(math.atan2(y, x)), 6)
