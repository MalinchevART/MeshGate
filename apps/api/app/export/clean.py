"""№7: „Чист поток“ — дедупликиран mg.packet.v1 по MQTT на ЛОКАЛНИЯ брокер: `mg/clean/<зона>/<порт>`.
Telegraf, Node-RED, HA и Grafana четат него, не `msh/#`. Един пакет (подател, id), чут от много
гейтове, излиза ВЕДНЪЖ. Избор по зона и порт. Само четене: ACL на потребителя `clean` е
subscribe mg/clean/#, publish — забранен. Чиста логика + малък клас; публикува през EventPublisher
(отделен клиент, без I/O в пътя на приема)."""
from __future__ import annotations

import json
import time
from collections import OrderedDict

PREFIX = "mg/clean/"
MQTT_USER = "clean"
DEDUP_MAX = 50000
DEFAULTS = {"enabled": False, "zones": [], "ports": []}   # празен списък = всички


def port_name(portnum) -> str:
    """Име на порт за темата (TEXT_MESSAGE_APP → text_message); непознат → p<номер>."""
    from ..ingest.mesh_decode import PORTNUM_ENUM
    if portnum is None:
        return "unknown"
    n = PORTNUM_ENUM.get(int(portnum))
    if not n:
        return f"p{int(portnum)}"
    n = n.lower()
    return n[:-4] if n.endswith("_app") else n


def clean_topic(zone, portnum) -> str:
    z = (zone or "none").replace("/", "_").replace("+", "_").replace("#", "_").replace(":", "_")
    return f"{PREFIX}{z}/{port_name(portnum)}"


def sanitize(raw: dict) -> dict:
    """Валидира настройките; ValueError при лоша стойност."""
    out = dict(DEFAULTS)
    if "enabled" in raw:
        out["enabled"] = bool(raw["enabled"])
    for k in ("zones", "ports"):
        if k in raw:
            v = raw[k]
            if not isinstance(v, list) or len(v) > 64 or not all(isinstance(x, str) and 0 < len(x) <= 64 for x in v):
                raise ValueError(k)
            out[k] = sorted(set(x.strip().lower() if k == "ports" else x.strip() for x in v))
    return out


def acl_rules() -> list[dict]:
    return [{"permission": "deny", "action": "publish", "topic": "#"},
            {"permission": "allow", "action": "subscribe", "topic": PREFIX + "#"}]


def is_clean_sub(topic: str) -> bool:
    """Абонамент, който чете чистия поток (mg/clean/…, mg/#, #)."""
    return topic.startswith(PREFIX) or topic in ("mg/#", "#")


class CleanStream:
    def __init__(self, publisher=None, dedup_max: int = DEDUP_MAX):
        self.publisher = publisher
        self.cfg = dict(DEFAULTS)
        self._seen: OrderedDict[tuple, None] = OrderedDict()
        self._max = dedup_max
        self.published = 0
        self.duplicates = 0
        self.filtered = 0
        self.by_zone: dict[str, int] = {}
        self.last_at: float | None = None

    @property
    def enabled(self) -> bool:
        return bool(self.cfg.get("enabled"))

    def configure(self, cfg: dict) -> None:
        self.cfg = sanitize(cfg)

    def _pass(self, zone, portnum) -> bool:
        zs, ps = self.cfg.get("zones") or [], self.cfg.get("ports") or []
        if zs and (zone or "none") not in zs:
            return False
        return not ps or port_name(portnum) in ps

    def offer(self, ev: dict) -> bool:
        """ev = mg.packet.v1. True, ако е публикуван."""
        if not self.enabled or self.publisher is None:
            return False
        key = (ev["key"]["from"], ev["key"]["packet_id"])
        if key in self._seen:
            self._seen.move_to_end(key)
            self.duplicates += 1
            return False
        self._seen[key] = None
        if len(self._seen) > self._max:
            self._seen.popitem(last=False)
        zone = (ev.get("attribution") or {}).get("zone")
        if not self._pass(zone, ev.get("portnum")):
            self.filtered += 1
            return False
        self.publisher.push(clean_topic(zone, ev.get("portnum")), json.dumps(ev, ensure_ascii=False).encode())
        self.published += 1
        self.last_at = time.time()
        z = zone or "none"
        self.by_zone[z] = self.by_zone.get(z, 0) + 1
        return True

    def stats(self) -> dict:
        return {"enabled": self.enabled, "config": self.cfg, "published": self.published,
                "duplicates": self.duplicates, "filtered": self.filtered, "by_zone": self.by_zone,
                "last_at": self.last_at, "topic": PREFIX + "#", "schema": "mg.packet.v1"}
