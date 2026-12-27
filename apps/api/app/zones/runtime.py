"""ФZ: I/O обвивката на зоните — зарежда матрицата/регистъра, класифицира,
оценява клетките през ОБЩИЯ PolicyEngine, води броячи на потоците
(zone_counters_1m, flush на 5 s), пръстен от последните 200 отказа/monitor
на клетка (памет) и живи числа m1/m15/h24.

`evaluate()` е синхронна и евтина — вика се през `PolicyRuntime.apply()`."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections import deque
from datetime import datetime, timedelta, timezone

import asyncpg

from ..config import settings
from ..ingest.mesh_decode import topic_parts
from ..policy.engine import DENY, PASS, WOULD_DENY, Decision, PolicyEngine
from ..policy.match import PolicyCtx
from .classify import CORE, Classification, Registry, classify, namespace_zone
from .matrix import build_rules, cell_from_rule_id

log = logging.getLogger("meshgate.zones")

POLL_S = 2.0
FLUSH_S = 5.0
RING = 200

COUNTER_SQL = (
    "INSERT INTO zone_counters_1m (minute, src_zone, dst_zone, verdict, n) VALUES ($1,$2,$3,$4,$5)"
    " ON CONFLICT (minute, src_zone, dst_zone, verdict) DO UPDATE SET n = zone_counters_1m.n + EXCLUDED.n"
)

VERDICT = {PASS: "allow", DENY: "deny", WOULD_DENY: "monitor"}


class ZoneRuntime:
    def __init__(self, pool: asyncpg.Pool | None):
        self.pool = pool
        self.engine = PolicyEngine()
        self.cells: list[dict] = []
        self.reg = Registry({}, {})
        self.stamp_active = False         # EMQX ли поставя mg_user (ADR-011)
        self.stamp_mode: str | None = None  # "transform" (5.9+) | "rule" (5.8: копие под mg/stamped/) | None
        self._pending: dict[tuple, int] = {}
        self.ring: dict[str, deque] = {}  # "src>dst" → последни отказани/monitor
        self.reloads = 0
        self._tasks: list[asyncio.Task] = []
        self._sig = None

    # --- идентичност ---

    @property
    def trust_user_property(self) -> bool:
        mode = (settings().zones_identity or "auto").lower()
        if mode == "off":
            return False
        if mode == "property":
            return True
        return self.stamp_active

    def username_of(self, user_props) -> str | None:
        if not self.trust_user_property:
            return None
        for k, v in user_props or []:
            if k == "mg_user" and isinstance(v, str) and v and v != "undefined":
                return v
        return None

    # --- зареждане ---

    async def load(self) -> None:
        cells = [dict(src_zone=r["src_zone"], dst_zone=r["dst_zone"], action=r["action"], active=r["active"],
                      params=json.loads(r["params"]) if isinstance(r["params"], str) else dict(r["params"]))
                 for r in await self.pool.fetch(
                     "SELECT src_zone, dst_zone, action, params, active FROM zone_policy ORDER BY src_zone, dst_zone")]
        trusted = {r["gateway_id"].lower(): r["username"] for r in await self.pool.fetch(
            "SELECT g.gateway_id, c.username FROM gateways g"
            " LEFT JOIN mqtt_credentials c ON c.id = g.credential_id WHERE g.trust = 'trusted'")}
        kinds = {r["username"]: r["kind"] for r in await self.pool.fetch(
            "SELECT username, kind FROM mqtt_credentials")}
        quarantined = frozenset(r["gateway_id"].lower() for r in await self.pool.fetch(
            "SELECT gateway_id FROM gateways WHERE quarantine_state = 'active'"))
        self.apply_config(cells, trusted, kinds, quarantined)

    def apply_config(self, cells: list[dict], trusted: dict, kinds: dict, quarantined=()) -> None:
        quarantined = frozenset(quarantined)
        sig = (json.dumps(cells, sort_keys=True), json.dumps(trusted, sort_keys=True),
               json.dumps(kinds, sort_keys=True), json.dumps(sorted(quarantined)))
        if sig == self._sig:
            return
        self._sig = sig
        self.cells = cells
        self.engine.update(build_rules(cells))
        self.reg = Registry(trusted, kinds, quarantined)
        self.reloads += 1

    async def reload(self) -> None:
        await self.load()

    def start(self) -> None:
        if not self._tasks:
            self._tasks = [asyncio.create_task(self._poll_loop(), name="zones-poll"),
                           asyncio.create_task(self._flush_loop(), name="zones-flush")]

    async def _poll_loop(self) -> None:
        while True:
            await asyncio.sleep(POLL_S)
            try:
                await self.load()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("zones: poll")

    async def _flush_loop(self) -> None:
        while True:
            await asyncio.sleep(FLUSH_S)
            try:
                await self.flush()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("zones: flush")

    async def stop(self) -> None:
        for t in self._tasks:
            t.cancel()
            try:
                await t
            except (asyncio.CancelledError, Exception):
                pass
        self._tasks = []
        await self.flush()

    # --- класификация и оценка (горещ път) ---

    def classify(self, topic: str, *, username: str | None = None, origin: str | None = "local",
                 gateway_id: str | None = None) -> Classification:
        return classify(topic, username=username, origin=origin, gateway_id=gateway_id, reg=self.reg)

    def count(self, src: str, dst: str, verdict: str, now: float | None = None) -> None:
        now = now if now is not None else time.time()
        minute = datetime.fromtimestamp(now - now % 60, tz=timezone.utc)
        k = (minute, src, dst, verdict)
        self._pending[k] = self._pending.get(k, 0) + 1

    def evaluate(self, ctx: PolicyCtx, stage: str, now: float | None = None) -> Decision:
        """Оценява (src_zone → dst_zone) през общия engine. Брои потока."""
        now = now if now is not None else (ctx.now or time.time())
        if ctx.channel is None and ctx.topic and ctx.topic.startswith("msh/"):
            ctx.channel = topic_parts(ctx.topic)["channel"]
        dec = self.engine.evaluate(ctx, stage, now)
        v = VERDICT.get(dec.verdict, "allow")
        self.count(ctx.src_zone, ctx.dst_zone, v, now)
        if v != "allow":
            r = dec.rule
            key = cell_from_rule_id(r.id) if r else (ctx.src_zone, ctx.dst_zone)
            dq = self.ring.setdefault(f"{key[0]}>{key[1]}", deque(maxlen=RING))
            dq.append({"ts": now, "verdict": v, "stage": stage, "src_zone": ctx.src_zone,
                       "dst_zone": ctx.dst_zone, "gateway": ctx.gateway_id,
                       "channel": ctx.channel, "topic": ctx.topic, "bridge_id": ctx.bridge_id})
        return dec

    def samples(self, src: str, dst: str, limit: int = 50) -> list[dict]:
        dq = self.ring.get(f"{src}>{dst}")
        return list(dq)[-limit:][::-1] if dq else []

    # --- запис и четене на броячите ---

    async def flush(self) -> int:
        pending, self._pending = self._pending, {}
        if not pending:
            return 0
        try:
            await self.pool.executemany(COUNTER_SQL, [
                (m, s, d, v, n) for (m, s, d, v), n in pending.items()])
        except BaseException as exc:                    # и при отмяна — stop() го записва
            for k, n in pending.items():
                self._pending[k] = self._pending.get(k, 0) + n
            if not isinstance(exc, Exception):
                raise
            log.exception("zones: flush пропадна (ще се опита пак)")
            return 0
        return len(pending)

    async def counts(self, minutes: int) -> dict[tuple, int]:
        """(src, dst, verdict) → брой за последните `minutes` (DB + още неизпразненото)."""
        since = datetime.now(timezone.utc) - timedelta(minutes=minutes)
        since_m = since.replace(second=0, microsecond=0)
        rows = await self.pool.fetch(
            "SELECT src_zone, dst_zone, verdict, sum(n)::bigint AS n FROM zone_counters_1m"
            " WHERE minute >= $1 GROUP BY 1,2,3", since_m)
        out = {(r["src_zone"], r["dst_zone"], r["verdict"]): int(r["n"]) for r in rows}
        for (m, s, d, v), n in list(self._pending.items()):
            if m >= since_m:
                out[(s, d, v)] = out.get((s, d, v), 0) + n
        return out
