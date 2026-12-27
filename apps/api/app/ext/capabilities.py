"""№5: какво умее тази инстанция — модули, режим на изхода, версии на договорите.

Едно и също във `GET /v1/ext/capabilities` и в retained статуса `nm/meshgate/<инст>/status`
(полета capabilities[], contracts{}, mode_outbound, backup_age_s)."""
from __future__ import annotations

from . import EXT_VERSION
from .hub import CHANNELS, SCHEMAS
from .scopes import ALL_SCOPES

CONTRACTS = {"ext": EXT_VERSION, "packet": "mg.packet.v1", "event": "nm.event.v1",
             "status": "nm.status.v1", "entity": "nm.entity.v1", "capabilities": "nm.capabilities.v1"}


def modules(state) -> dict[str, bool]:
    """модул → включен ли е сега. Недостъпен обект на state = изключен (не се хвърля)."""
    def g(name, default=None):
        return getattr(state, name, default)

    ha = g("ha")
    out = {
        "ingest": g("ingest") is not None,
        "bridges": g("bridge") is not None,
        "filters": g("policy") is not None,
        "zones": g("zones") is not None,
        "routing": g("routing") is not None,
        "automation": g("automation") is not None,
        "notify": g("notify") is not None,
        "enrichment": g("enricher") is not None,
        "analytics": g("analytics") is not None,
        "center": g("center") is not None,
        "ext_ws": g("ext_hub") is not None,
        "home_assistant": bool(ha is not None and getattr(ha, "enabled", False)),
    }
    try:
        from ..backup import backup_dir
        out["backup"] = backup_dir() is not None
    except Exception:
        out["backup"] = False
    return out


def outbound_mode(state) -> str:
    """Това издание не излъчва в мрежата."""
    return "off"


def _notify_kinds() -> list[str]:
    from ..channels.adapters import KINDS
    return list(KINDS)


def build(state, instance: str, version: str) -> dict:
    mods = modules(state)
    return {
        "schema": CONTRACTS["capabilities"], "product": "meshgate", "instance": instance,
        "version": version, "contracts": dict(CONTRACTS), "modules": mods,
        "mode_outbound": outbound_mode(state), "scopes": list(ALL_SCOPES),
        "ws": {"path": "/v1/ext/ws", "channels": dict(CHANNELS), "schemas": dict(SCHEMAS)},
        "notify": {"path": "/v1/ext/notify", "scope": "write:notify", "severities": ["info", "important", "critical"],
                   "kinds": _notify_kinds()},
        "entity": {"colors": 12, "rule": "fnv1a32(kind + ':' + id) % 12 + 1"},
    }


def status_fields(state) -> dict:
    """Какво влиза допълнително в retained статуса."""
    return {"capabilities": sorted(k for k, v in modules(state).items() if v),
            "contracts": dict(CONTRACTS), "mode_outbound": outbound_mode(state)}
