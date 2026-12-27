"""Ф4: I/O обвивката на policy engine-а — зарежда правилата от filter_rules,
горещо презарежда (≤1 s), води броячи (flush към filter_counters_1m на 5 s),
hits/last_hit_at и пръстен от последните 200 отказа на правило (в паметта).

`apply()` е синхронна и евтина — вика се от ръба на моста и от ingest."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections import deque
from datetime import datetime, timezone

import asyncpg

from .engine import DENY, PASS, TAG, WOULD_DENY, Decision, PolicyEngine, Rule, egress_allows
from ..endpoints.filters import is_point_out
from .match import PolicyCtx, parse_match

log = logging.getLogger("meshgate.policy")

POLL_S = 1.0
FLUSH_S = 5.0
RING = 200
TEST_TAP_MAX = 20000
TEST_TOPIC = "msh/TEST/"

COUNTER_SQL = (
    # само за правило, което още го има: изтритото междувременно не дава ред (и не събаря партидата)
    "INSERT INTO filter_counters_1m (rule_id, minute, verdict, n)"
    " SELECT f.id, $2::timestamptz, $3::text, $4::bigint FROM filter_rules f WHERE f.id = $1::uuid FOR KEY SHARE"
    " ON CONFLICT (rule_id, minute, verdict) DO UPDATE SET n = filter_counters_1m.n + EXCLUDED.n"
)
HITS_SQL = (
    "UPDATE filter_rules SET hits = hits + $2, last_hit_at = greatest(coalesce(last_hit_at, $3), $3)"
    " WHERE id = $1"
)


def row_to_rule(r) -> Rule:
    m = r["match"]
    p = r["params"]
    exp = r["expires_at"]
    return Rule(
        id=str(r["id"]), name=r["name"], stage=r["stage"], action=r["action"],
        match=parse_match(json.loads(m) if isinstance(m, str) else dict(m)),
        mode=r["mode"], enabled=r["enabled"], priority=r["priority"],
        params=json.loads(p) if isinstance(p, str) else dict(p),
        expires_at=exp.timestamp() if exp is not None else None,
        seq=int(r["created_at"].timestamp() * 1000),
        window=r["active"] if "active" in r.keys() else None,
    )


def _fmt_node(v) -> str | None:
    return f"!{v:08x}" if isinstance(v, int) else None


class PolicyRuntime:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool
        self.engine = PolicyEngine()
        self.out_engine = PolicyEngine()   # етап 2: филтри „навън към мост“ (само при изпращане към моста)
        self.rules: list[Rule] = []
        self.ring: dict[str, deque] = {}
        self.totals: dict[str, dict[str, int]] = {}      # rule_id → verdict → n (от старта)
        self._pending: dict[tuple, int] = {}              # (rule_id, minute, verdict) → n
        self._hits: dict[str, list] = {}                  # rule_id → [n, last_ts]
        self._token = None
        self._tasks: list[asyncio.Task] = []
        self.reloads = 0
        self.gw_scores: dict[str, int] = {}   # №10: гейт (lower) → оценка 0–100 (почасово)
        self.zones = None   # ФZ: ZoneRuntime — матрицата между зоните (същият engine)
        # тестовата мрежа: попаденията САМО на пакети от msh/TEST/… (броячът на правилото в базата
        # смесва тестовите с живите гейтове на същото ниво — тестът брои оттук, с доказателство)
        self.test_hits: deque = deque(maxlen=TEST_TAP_MAX)

    # --- зареждане ---

    async def load(self) -> None:
        rows = await self.pool.fetch(
            "SELECT id, name, enabled, mode, stage, priority, match, action, params,"
            " expires_at, created_at, active FROM filter_rules WHERE enabled"
        )
        rules = []
        for r in rows:
            try:
                rules.append(row_to_rule(r))
            except Exception:
                log.exception("policy: невалидно правило %s — пропуснато", r["id"])
        self.rules = rules
        pout = [r for r in rules if is_point_out(r.stage, r.match.dst_zones)]
        self.engine.update([r for r in rules if not is_point_out(r.stage, r.match.dst_zones)])
        self.out_engine.update(pout)
        self._token = await self._fetch_token()
        try:
            await self.refresh_scores()
        except Exception:
            log.exception("policy: оценките не се заредиха")
        self.reloads += 1
        log.info("policy: заредени %d активни правила", len(rules))

    async def reload(self) -> None:
        await self.load()

    async def refresh_scores(self) -> int:
        """№10: оценките на гейтовете от gw_scores (смятат се почасово)."""
        rows = await self.pool.fetch(
            "SELECT subject, score FROM gw_scores WHERE subject_type = 'gateway' AND score IS NOT NULL")
        self.gw_scores = {r["subject"].lower(): int(r["score"]) for r in rows}
        return len(self.gw_scores)

    async def _fetch_token(self):
        r = await self.pool.fetchrow(
            "SELECT count(*) AS n, max(updated_at) AS u, count(*) FILTER (WHERE enabled) AS e"
            " FROM filter_rules")
        return (r["n"], r["u"], r["e"])

    def start(self) -> None:
        if not self._tasks:
            self._tasks = [asyncio.create_task(self._poll_loop(), name="policy-poll"),
                           asyncio.create_task(self._flush_loop(), name="policy-flush")]

    async def _poll_loop(self) -> None:
        while True:
            await asyncio.sleep(POLL_S)
            try:
                if await self._fetch_token() != self._token:
                    await self.load()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("policy: poll")

    async def _flush_loop(self) -> None:
        while True:
            await asyncio.sleep(FLUSH_S)
            try:
                await self.flush()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("policy: flush")

    async def stop(self) -> None:
        for t in self._tasks:
            t.cancel()
            try:
                await t
            except (asyncio.CancelledError, Exception):
                pass
        self._tasks = []
        await self.flush()

    # --- оценка (горещ път) ---

    def apply(self, ctx: PolicyCtx, stage: str) -> Decision:
        """Филтри (filter_rules) + матрицата между зоните (ФZ) през един вход.
        Ако ctx няма src_zone/dst_zone, матрицата не участва."""
        if ctx.gw_score is None and ctx.gateway_id and self.gw_scores:
            ctx.gw_score = self.gw_scores.get(ctx.gateway_id.lower())
        dec = self._apply_filters(ctx, stage)
        if self.zones is not None and ctx.src_zone and ctx.dst_zone:
            zd = self.zones.evaluate(ctx, stage, ctx.now or None)
            if zd.blocked and not dec.blocked:
                return Decision(blocked=True, hits=dec.hits + zd.hits, tags=dec.tags)
        return dec

    def apply_zone(self, ctx: PolicyCtx, stage: str) -> Decision:
        """Само матрицата (изходящи потоци: мост навън, доставка от routing) —
        потребителските филтри там имат своя семантика (downlink/egress)."""
        if self.zones is None or not (ctx.src_zone and ctx.dst_zone):
            return self.engine.evaluate(ctx, stage)
        return self.zones.evaluate(ctx, stage, ctx.now or None)

    def apply_point_out(self, ctx: PolicyCtx) -> Decision:
        """Етап 2: филтрите „навън“ на външен мост (dst_zone = bridge:<id>), с броячите."""
        return self._apply_filters(ctx, "egress", self.out_engine)

    def _apply_filters(self, ctx: PolicyCtx, stage: str, engine: PolicyEngine | None = None) -> Decision:
        engine = engine or self.engine
        if not engine.rules:
            return engine.evaluate(ctx, stage)  # ALLOW
        now = time.time()
        ctx.now = now
        dec = engine.evaluate(ctx, stage, now)
        if dec.hits:
            minute = datetime.fromtimestamp(now - now % 60, tz=timezone.utc)
            is_test = bool(ctx.topic) and ctx.topic.startswith(TEST_TOPIC)
            for h in dec.hits:
                rid = h.rule.id
                if is_test:
                    self.test_hits.append({
                        "rule": rid, "verdict": h.verdict, "ts": now, "stage": stage,
                        "from": _fmt_node(ctx.from_node), "gateway": (ctx.gateway_id or "").lower() or None,
                        "channel": ctx.channel, "packet_id": ctx.packet_id, "topic": ctx.topic,
                        "user": ctx.username})
                key = (rid, minute, h.verdict)
                self._pending[key] = self._pending.get(key, 0) + 1
                t = self.totals.setdefault(rid, {})
                t[h.verdict] = t.get(h.verdict, 0) + 1
                hh = self._hits.setdefault(rid, [0, now])
                hh[0] += 1
                hh[1] = now
                if h.verdict in (DENY, WOULD_DENY):
                    dq = self.ring.setdefault(rid, deque(maxlen=RING))
                    dq.append({
                        "ts": now, "verdict": h.verdict, "stage": stage,
                        "from": _fmt_node(ctx.from_node), "to": _fmt_node(ctx.to),
                        "gateway": ctx.gateway_id, "bridge_id": ctx.bridge_id,
                        "channel": ctx.channel, "portnum": ctx.portnum,
                        "hops": ctx.hops, "size": ctx.size, "topic": ctx.topic,
                    })
        return dec

    def test_tap(self, rule_id: str, since: float, verdicts: tuple = (DENY, WOULD_DENY)) -> list[dict]:
        """Попаденията на правилото по тестови пакети (msh/TEST/…) от момента `since`."""
        return [h for h in self.test_hits if h["rule"] == rule_id and h["ts"] >= since and h["verdict"] in verdicts]

    def samples(self, rule_id: str, limit: int = 50) -> list[dict]:
        dq = self.ring.get(rule_id)
        return list(dq)[-limit:][::-1] if dq else []

    def egress_rules(self) -> list[Rule]:
        # изходът към ефира: без филтрите „навън към мост“ (етап 2) — те имат свой вход
        return [r for r in self.rules if r.stage == "egress" and not is_point_out(r.stage, r.match.dst_zones)]

    def egress_allows(self, topic: str, channel: str | None = None):
        return egress_allows(self.egress_rules(), topic, channel)

    # --- запис на броячите ---

    async def flush(self) -> int:
        pending, self._pending = self._pending, {}
        hits, self._hits = self._hits, {}
        if not pending and not hits:
            return 0
        try:
            async with self.pool.acquire() as conn:
                async with conn.transaction():
                    if pending:
                        await conn.executemany(COUNTER_SQL, [
                            (rid, minute, verdict, n) for (rid, minute, verdict), n in pending.items()])
                    for rid, (n, ts) in hits.items():
                        await conn.execute(HITS_SQL, rid, n, datetime.fromtimestamp(ts, tz=timezone.utc))
        except asyncio.CancelledError:                  # отмяна по време на запис → stop() го записва
            self._give_back(pending, hits)
            raise
        except Exception:
            # връщаме натрупаното (ред от тип „правилото е изтрито" ще пропадне пак — тогава го изхвърляме)
            self._give_back(pending, hits)
            log.exception("policy: flush пропадна (ще се опита пак)")
            await self._drop_orphans()
            await self._flush_rowwise()
            return 0
        return len(pending)

    async def _flush_rowwise(self) -> None:
        """Лош ред не блокира останалите: ред по ред; успелите се махат от опашката."""
        pend, hits = self._pending, self._hits
        self._pending, self._hits = {}, {}
        try:
            async with self.pool.acquire() as conn:
                for k, n in list(pend.items()):
                    try:
                        await conn.execute(COUNTER_SQL, k[0], k[1], k[2], n)
                    except asyncpg.exceptions.PostgresError:
                        pass       # лош/сирачен ред → изхвърля се
                    del pend[k]    # записаното не се връща (иначе се брои два пъти)
                for rid, (n, ts) in list(hits.items()):
                    try:
                        await conn.execute(HITS_SQL, rid, n,
                                           datetime.fromtimestamp(ts, tz=timezone.utc))
                    except asyncpg.exceptions.PostgresError:
                        pass
                    del hits[rid]
        except BaseException as exc:    # връзката е паднала или отмяна → върни незаписаното
            self._give_back(pend, hits)
            if not isinstance(exc, Exception):
                raise

    def _give_back(self, pending: dict, hits: dict) -> None:
        for k, n in pending.items():
            self._pending[k] = self._pending.get(k, 0) + n
        for rid, (n, ts) in hits.items():
            cur = self._hits.setdefault(rid, [0, ts])
            cur[0] += n

    async def _drop_orphans(self) -> None:
        try:
            ids = {str(r["id"]) for r in await self.pool.fetch("SELECT id FROM filter_rules")}
        except Exception:
            return
        self._pending = {k: n for k, n in self._pending.items() if k[0] in ids}
        self._hits = {k: v for k, v in self._hits.items() if k in ids}
