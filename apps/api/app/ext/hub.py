"""Ф9: ExtHub — живият поток /v1/ext/ws.

* канали: packet (mg.packet.v1), bridge.counters, anomaly, node.enriched;
* всеки клиент има СВОЯ ограничена опашка: при бавен клиент се изпуска НАЙ-СТАРОТО
  съобщение и расте брояч `dropped` (клиентът получава {"type":"lag",…}); бавен клиент
  никога не блокира ingest или другите;
* emit() е синхронна и O(клиенти) — вика се от ingest/анализатора без I/O;
* дедуп-броячът „колко гейта са чули пакета" (heard_by_count) е LRU в паметта (подател, id) → гейтове.
"""
from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone
from collections import OrderedDict, deque
from dataclasses import dataclass, field

from .scopes import has_scope

CHANNELS: dict[str, str] = {            # канал → нужен обхват
    "packet": "read:packets",
    "bridge.counters": "read:bridges",
    "anomaly": "read:analytics",
    "node.enriched": "read:nodes",
    "critical": "read:critical",           # №16
    "gateway.state": "read:gateways",
    "filter.changed": "read:zones",
}
SCHEMAS: dict[str, str] = {
    "packet": "mg.packet.v1",
    "bridge.counters": "mg.bridge.counters.v1",
    "anomaly": "mg.anomaly.v1",
    "node.enriched": "mg.node.enriched.v1",
    "critical": "mg.critical.v1",
    "gateway.state": "mg.gateway.state.v1",
    "filter.changed": "mg.filter.changed.v1",
}
CLIENT_QUEUE_MAX = 500
EARS_MAX = 20000


def iso(ts=None) -> str | None:
    """Единен формат на времето в договора: UTC, милисекунди, суфикс Z (2026-11-11T14:48:17.460Z).
    Приема float (epoch), datetime или ISO низ; None → сега само при липса на аргумент."""
    if ts is None:
        ts = time.time()
    if isinstance(ts, (int, float)):
        dt = datetime.fromtimestamp(ts, timezone.utc)
    elif isinstance(ts, str):
        try:
            dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        except ValueError:
            return ts
    else:
        dt = ts
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    dt = dt.astimezone(timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def hops_of(hop_start, hop_limit) -> int | None:
    """hop_start = 0 → „неизвестно“ (стар firmware), не „директно“."""
    if hop_start and hop_limit is not None and hop_start >= hop_limit:
        return int(hop_start) - int(hop_limit)
    return None


def packet_event(*, from_node: str, packet_id: int, ts: str, channel, portnum, hop_start, hop_limit, via_mqtt,
                 size, origin: str | None, zone, gateway_id, heard_by_count: int,
                 verdict: str = "accepted", bridge_id: str | None = None) -> dict:
    """mg.packet.v1 — ЕДНА форма за REST (/v1/ext/packets) и WS (канал packet)."""
    origin = origin or "local"
    if bridge_id is None and origin.startswith("bridge:"):
        bridge_id = origin[7:] or None
    return {
        "key": {"from": from_node, "packet_id": int(packet_id)},
        "ts": ts,
        "channel": channel,
        "portnum": portnum,
        "hops": hops_of(hop_start, hop_limit),
        "via_mqtt": via_mqtt,
        "size": size,
        "attribution": {
            "source_kind": "bridge" if bridge_id else "direct",
            "zone": zone,
            "bridge_id": bridge_id,
            "gateway_id": gateway_id,
        },
        "heard_by_count": int(heard_by_count),
        "verdict": verdict,
    }


@dataclass(eq=False)
class ExtClient:
    principal: object
    maxlen: int = CLIENT_QUEUE_MAX
    subs: set = field(default_factory=set)
    q: deque = field(default_factory=deque)
    dropped_total: int = 0
    dropped_unreported: int = 0
    sent: int = 0
    wake: asyncio.Event = field(default_factory=asyncio.Event)
    connected_at: float = field(default_factory=time.time)

    def push(self, msg: dict) -> None:
        if len(self.q) >= self.maxlen:
            self.q.popleft()                 # drop-oldest
            self.dropped_total += 1
            self.dropped_unreported += 1
        self.q.append(msg)
        self.wake.set()

    def take_lag(self) -> int:
        n, self.dropped_unreported = self.dropped_unreported, 0
        return n

    def drain(self) -> list[dict]:
        out = list(self.q)
        self.q.clear()
        self.wake.clear()
        return out


class ExtHub:
    def __init__(self, ears_max: int = EARS_MAX):
        self.clients: set[ExtClient] = set()
        self._ears: OrderedDict[tuple, set] = OrderedDict()
        self._ears_max = ears_max
        self.counters = {"emitted": 0, "delivered": 0, "dropped": 0, "connections": 0, "auth_failed": 0}

    # --- клиенти ---
    def add(self, c: ExtClient) -> None:
        self.clients.add(c)
        self.counters["connections"] += 1

    def remove(self, c: ExtClient) -> None:
        self.clients.discard(c)
        self.counters["dropped"] += c.dropped_total

    def wants(self, channel: str) -> bool:
        return any(channel in c.subs for c in self.clients)

    def can_subscribe(self, c: ExtClient, channel: str) -> bool:
        need = CHANNELS.get(channel)
        return bool(need) and has_scope(getattr(c.principal, "scopes", []), need)

    # --- излъчване ---
    def emit(self, channel: str, data: dict, ts: float | None = None) -> int:
        targets = [c for c in self.clients if channel in c.subs]
        if not targets:
            return 0
        msg = {"type": "event", "channel": channel, "schema": SCHEMAS[channel], "ts": iso(ts), "data": data}
        for c in targets:
            c.push(msg)
        self.counters["emitted"] += 1
        self.counters["delivered"] += len(targets)
        return len(targets)

    # --- „чут от“ в паметта ---
    def ear(self, frm: str | None, packet_id, gateway: str | None) -> int:
        """Отбелязва, че гейт е чул (подател, id); връща броя различни гейтове до момента."""
        if not frm or packet_id is None or not gateway:
            return 0
        k = (frm, int(packet_id))
        s = self._ears.get(k)
        if s is None:
            s = self._ears[k] = set()
            if len(self._ears) > self._ears_max:
                self._ears.popitem(last=False)
        else:
            self._ears.move_to_end(k)
        s.add(gateway)
        return len(s)

    def heard_count(self, frm: str | None, packet_id) -> int:
        s = self._ears.get((frm, int(packet_id))) if frm and packet_id is not None else None
        return len(s) if s else 0

    def stats(self) -> dict:
        return {**self.counters, "clients": len(self.clients),
                "dropped": self.counters["dropped"] + sum(c.dropped_total for c in self.clients)}
