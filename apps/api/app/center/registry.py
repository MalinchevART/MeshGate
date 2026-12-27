"""Регистър на услугите на комплекта — чисти функции.

Източници на знание за една услуга (продукт + инстанция):
  • MQTT retained `nm/<product>/<instance>/status` (самообявяване, LWT = offline);
  • проба по HTTP (n8n, свързани външни инстанции на MeshControl/NetSight);
  • статичният каталог (MeshGate — самият той; NVR — „по-нататък“).

`aggregate()` свежда инстанциите на продукт до up | degraded | down | absent | planned
с човешки причини (на български)."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from ..cleanjson import clean_json

PRODUCT_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,30}$")
INSTANCE_RE = re.compile(r"^[A-Za-z0-9_-]{1,48}$")
STATUS_TOPIC_RE = re.compile(r"^nm/([^/]+)/([^/]+)/status$")
EVENT_TOPIC_RE = re.compile(r"^nm/([^/]+)/([^/]+)/events/(.+)$")


@dataclass(frozen=True)
class Product:
    key: str
    name: str
    role: str
    # self | managed (може да се разгърне в този стек) | external (само „свържи“) | planned
    kind: str
    ui_path: str | None = None          # дълбока връзка за managed/self
    health_path: str = "/api/health"     # проба за свързани инстанции
    deployable: bool = False
    note: str | None = None


CATALOG: tuple[Product, ...] = (
    Product("meshgate", "MeshGate", "MQTT гръбнак, firewall, разузнаване, автоматизация",
            "self", ui_path="/"),
    Product("n8n", "n8n", "Работилница за автоматизации (вграден)", "managed",
            ui_path="/n8n/", health_path="/healthz", deployable=True),
    Product("meshcontrol", "MeshControl", "Конзолата на оператора (Meshtastic + MeshCore)",
            "external", health_path="/api/health",
            note="Docker образ за авто-разгръщане — по-нататък; днес: Свържи по URL"),
    Product("netsight", "NetSight", "Мрежов мониторинг (хостове, линкове, SNMP)", "external",
            health_path="/api/health", note="адаптерът към шината — по-нататък"),
    Product("nvr", "NVR", "Видеонаблюдение + анализ", "planned", note="по-нататък"),
)
CATALOG_BY_KEY = {p.key: p for p in CATALOG}


def _rfc3339_to_dt(v: Any) -> datetime | None:
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        try:
            return datetime.fromtimestamp(float(v), timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    if isinstance(v, str) and v:
        try:
            return datetime.fromisoformat(v.replace("Z", "+00:00"))
        except ValueError:
            return None
    return None


def _str(v: Any, n: int = 512) -> str | None:
    return v[:n] if isinstance(v, str) and v else None


def _url(v: Any) -> str | None:
    s = _str(v, 512)
    if s and (s.startswith("/") or s.startswith(("http://", "https://"))):
        return s
    return None


def parse_status(topic: str, payload: bytes | str) -> dict | None:
    """`nm/<product>/<instance>/status` → нормализиран запис или None (невалидно).

    Приема и плоския формат на заданието (product, instance, version, ui_url,
    api_url, health, ts) и `nm.status.v1` от ФZ (state + source{product,instance,
    version}). Празен payload (изчистен retained) → state=removed."""
    m = STATUS_TOPIC_RE.match(topic or "")
    if not m:
        return None
    t_product, t_instance = m.group(1), m.group(2)
    if not PRODUCT_RE.match(t_product) or not INSTANCE_RE.match(t_instance):
        return None
    raw = payload.decode("utf-8", "replace") if isinstance(payload, (bytes, bytearray)) else (payload or "")
    if not raw.strip():
        return {"product": t_product, "instance": t_instance, "state": "removed"}
    try:
        d = json.loads(raw)
    except ValueError:
        # просто "online"/"offline" като текст — също е допустимо
        word = raw.strip().lower()
        if word in ("online", "offline"):
            d = {"state": word}
        else:
            return None
    if not isinstance(d, dict):
        return None
    src = d.get("source") if isinstance(d.get("source"), dict) else {}
    # темата е авторитетна (ACL на suite креденшъла пази nm/<product>/#)
    product = t_product
    instance = t_instance
    state = str(d.get("state") or d.get("status") or "").lower()
    health = str(d.get("health") or "").lower() or None
    if state not in ("online", "offline"):
        # плосък формат без state: health решава
        state = "offline" if health in ("down", "offline") else "online"
    if health not in (None, "ok", "degraded", "down"):
        health = "degraded" if health in ("warn", "warning") else None
    ts = _rfc3339_to_dt(d.get("ts"))
    return {
        "product": product, "instance": instance, "state": state,
        "version": _str(d.get("version"), 64) or _str(src.get("version"), 64),
        "ui_url": _url(d.get("ui_url")), "api_url": _url(d.get("api_url")),
        "health": health, "ts": ts,
        "reason": _str(d.get("reason"), 200),
    }


SEVERITIES = ("info", "warn", "critical")


def parse_event(topic: str, payload: bytes | str) -> dict | None:
    """`nm/<product>/<instance>/events/<kind>` + nm.event.v1 → ред за center_events.
    Темата е авторитетна за продукт/инстанция; `kind` е от плика или от темата."""
    import uuid
    m = EVENT_TOPIC_RE.match(topic or "")
    if not m:
        return None
    product, instance, t_kind = m.group(1), m.group(2), m.group(3)
    if not PRODUCT_RE.match(product) or not INSTANCE_RE.match(instance):
        return None
    raw = payload.decode("utf-8", "replace") if isinstance(payload, (bytes, bytearray)) else (payload or "")
    try:
        d = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(d, dict):
        return None
    clean_json(d)
    schema = d.get("schema")
    if schema not in (None, "nm.event.v1"):
        return None
    kind = _str(d.get("kind"), 96) or _str(d.get("type"), 96) or t_kind.replace("/", ".")[:96]
    if not re.match(r"^[A-Za-z0-9_.\-]{1,96}$", kind):
        return None
    sev = str(d.get("severity") or "info").lower()
    if sev in ("warning", "important"):
        sev = "warn"
    if sev not in SEVERITIES:
        sev = "info"
    try:
        eid = str(uuid.UUID(str(d.get("id"))))
    except (ValueError, TypeError):
        eid = str(uuid.uuid4())
    ts = _rfc3339_to_dt(d.get("ts") or d.get("time")) or datetime.now(timezone.utc)
    data = d.get("data") if isinstance(d.get("data"), dict) else {}
    data = {str(k)[:64]: v for k, v in list(data.items())[:64]
            if isinstance(v, (str, int, float, bool, type(None)))}
    subject = d.get("subject") if isinstance(d.get("subject"), dict) else None
    links = d.get("links") if isinstance(d.get("links"), dict) else None
    title = _str(d.get("title"), 300) or _str(data.get("text"), 300)
    return {"id": eid, "ts": ts, "product": product, "instance": instance, "kind": kind,
            "severity": sev, "title": title, "subject": subject, "data": data,
            "links": links, "topic": topic[:300]}


# ---------------------------------------------------------------------------------
# здраве
# ---------------------------------------------------------------------------------

@dataclass
class Health:
    status: str                    # up | degraded | down | absent | planned
    reasons: list[str] = field(default_factory=list)


def instance_health(svc: dict) -> tuple[str, str | None]:
    """Една инстанция → (up|degraded|down, причина)."""
    st = svc.get("status") or "unknown"
    h = svc.get("health")
    name = f"{svc.get('product')}/{svc.get('instance')}"
    if st == "offline":
        return "down", f"{name}: офлайн" + (f" ({svc['reason']})" if svc.get("reason") else "")
    if st == "unknown":
        return "down", f"{name}: няма данни" + (f" ({svc['reason']})" if svc.get("reason") else "")
    if h == "down":
        return "down", f"{name}: обявява здраве „down“"
    if st == "degraded" or h == "degraded":
        return "degraded", f"{name}: частично работи" + (f" ({svc['reason']})" if svc.get("reason") else "")
    return "up", None


def aggregate(product: Product | None, services: list[dict]) -> Health:
    """Инстанциите на един продукт → обща оценка.
      • няма инстанции → absent (или planned за NVR);
      • всички up → up;  всички down → down;  иначе → degraded."""
    if product is not None and product.kind == "planned" and not services:
        return Health("planned", [product.note or "по-нататък"])
    if not services:
        return Health("absent", ["не е свързан"])
    if all(s.get("last_seen") is None and s.get("status") in ("offline", "unknown") for s in services):
        # никога не е виждан жив: не е „паднал“, а не е разгърнат/свързан
        why = "не е разгърнат" if product is not None and product.kind == "managed" else "не е свързан"
        return Health("absent", [why])
    parts = [instance_health(s) for s in services]
    reasons = [r for _, r in parts if r]
    states = {p for p, _ in parts}
    if states == {"up"}:
        return Health("up", [])
    if states == {"down"}:
        return Health("down", reasons)
    return Health("degraded", reasons)


def suite_health(per_product: dict[str, Health]) -> str:
    """Общата лампа на комплекта: само реално присъстващите продукти броят."""
    present = [h.status for h in per_product.values() if h.status not in ("absent", "planned")]
    if not present:
        return "down"
    if all(s == "up" for s in present):
        return "up"
    if all(s == "down" for s in present):
        return "down"
    return "degraded"
