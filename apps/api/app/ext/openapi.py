"""Ф9: OpenAPI само за /v1/ext/* — ЖИВ (GET /v1/ext/openapi.json) и за снимката docs/api/ext-v1.json.

Договорът включва и схемите на WS събитията (x-websocket), защото REST схемата не ги носи."""
from __future__ import annotations

from fastapi.openapi.utils import get_openapi
from fastapi.routing import APIRoute

from . import EXT_VERSION
from .hub import CHANNELS, SCHEMAS
from .scopes import ALL_SCOPES, SCOPE_HELP

API_VERSION = "1.0.0"      # semver на договора; MAJOR само при нова версия на пътя (/v2/ext)
TITLE = "MeshGate Federation API"
DESCRIPTION = (
    "Стабилен договор за MeshControl (плъгин meshgate-source), N&M Контролния център и n8n. "
    "Bearer токен с обхвати; промени само добавящи в рамките на v1. WS /v1/ext/ws — вж. x-websocket."
)

WS_DOC = {
    "path": "/v1/ext/ws",
    "auth": {"first_message": {"auth": "<token>"}, "timeout_s": 5, "needs_scope": "events:subscribe",
             "close_codes": {"4400": "първото съобщение не е {auth}", "4401": "лош токен", "4403": "няма events:subscribe",
                             "4408": "няма auth за 5 s", "4429": "твърде много клиенти"}},
    "client_messages": {"sub": ["канал", "…"], "unsub": ["канал", "…"], "ping": 1},
    "server_messages": ["ready", "subscribed", "event", "lag", "ping", "pong", "error"],
    "channels": {c: {"schema": SCHEMAS[c], "needs_scope": need} for c, need in CHANNELS.items()},
    "backpressure": "опашка 500 съобщения на клиент; при препълване се изпуска най-старото и клиентът получава "
                    "{type: lag, dropped, dropped_total}",
}


def ext_openapi(app) -> dict:
    routes = [r for r in app.routes if isinstance(r, APIRoute) and r.path.startswith("/v1/ext/") and r.include_in_schema]
    spec = get_openapi(title=TITLE, version=API_VERSION, description=DESCRIPTION, routes=routes)
    from ..routes.ext import PacketEvent
    schema = PacketEvent.model_json_schema(ref_template="#/components/schemas/{model}")
    defs = schema.pop("$defs", {})
    comps = spec.setdefault("components", {}).setdefault("schemas", {})
    for name, d in defs.items():
        comps.setdefault(name, d)
    comps.setdefault("PacketEvent", schema)
    for r in routes:       # обхватът на всяка операция (HTTPBearer не носи scopes сам)
        need = next((d.call.required_scope for d in r.dependant.dependencies
                     if hasattr(d.call, "required_scope")), None)
        for m in r.methods or ():
            op = spec["paths"].get(r.path, {}).get(m.lower())
            if op is not None:
                op["security"] = [{"BearerToken": [need] if need else []}]
                op["x-required-scope"] = need
    spec["x-websocket"] = WS_DOC
    spec["x-scopes"] = {s: SCOPE_HELP[s] for s in ALL_SCOPES}
    spec["x-api-version"] = EXT_VERSION
    return spec
