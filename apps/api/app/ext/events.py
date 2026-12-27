"""Ф9: преобразуване на вътрешни събития → схемите на /v1/ext/ws (без I/O)."""
from __future__ import annotations

import asyncio
import logging

log = logging.getLogger("meshgate.ext")

_tasks: set = set()          # държи задачите живи до края им
NODE_ENRICHED_MAX = 200     # възли в едно съобщение (останалите се броят в `more`)


def anomalies(hub, opened: list[dict], resolved: list[dict]) -> None:
    if not hub.wants("anomaly"):
        return
    for state, items in (("open", opened), ("resolved", resolved)):
        for it in items or []:
            hub.emit("anomaly", {
                "state": state, "id": it.get("id"), "kind": it.get("kind"), "subject": it.get("subject"),
                "score": it.get("score"), "explain": it.get("explain"), "culprit": it.get("culprit"),
            })


def node_enriched(hub, names, changed: dict) -> None:
    """changed: {node_id: [attr…]} след запис в node_attr_obs. Името е от NameResolver (кешът е обновен)."""
    if not changed or not hub.wants("node.enriched"):
        return
    items = sorted(changed.items())
    more = max(0, len(items) - NODE_ENRICHED_MAX)

    async def go():
        out = []
        for nid, attrs in items[:NODE_ENRICHED_MAX]:
            i = await names.info(nid) if names is not None else {}
            out.append({"node": nid, "attrs": attrs, "name": i.get("title") if i and i.get("title") != nid else None,
                        "badge": i.get("badge")})
        hub.emit("node.enriched", {"nodes": out, "more": more})

    try:
        t = asyncio.get_running_loop().create_task(go())
        _tasks.add(t)
        t.add_done_callback(_tasks.discard)
    except RuntimeError:
        pass


def critical(hub, opened: list[dict], resolved: list[dict]) -> None:
    """№16: канал `critical` — критични събития (open / resolved)."""
    if not hub.wants("critical"):
        return
    for state, items in (("open", opened), ("resolved", resolved)):
        for it in items or []:
            hub.emit("critical", {"state": state, **{k: it.get(k) for k in ("key", "kind", "severity", "payload")}})


def on_audit(hub, names, action: str, entity, entity_id, details: dict, actor) -> None:
    """№16: audit → `filter.changed` и `gateway.state` (една точка за всички промени, без да се пипат маршрутите)."""
    if action.startswith("filter.") and entity == "filter_rule" and hub.wants("filter.changed"):
        hub.emit("filter.changed", {"change": action.split(".", 1)[1], "rule_id": entity_id,
                                    "name": (details or {}).get("name"), "by": actor})
    elif action.startswith("gateway.") and entity == "gateway" and hub.wants("gateway.state"):
        change = action.split(".", 1)[1]
        gid = entity_id

        async def go():
            i = await names.info(gid) if names is not None else {}
            hub.emit("gateway.state", {"gateway": gid, "change": change, "by": actor,
                                       "name": i.get("title") if i and i.get("title") != gid else None,
                                       "details": {k: v for k, v in (details or {}).items() if isinstance(v, (str, int, float, bool))}})
        try:
            t = asyncio.get_running_loop().create_task(go())
            _tasks.add(t)
            t.add_done_callback(_tasks.discard)
        except RuntimeError:
            pass


