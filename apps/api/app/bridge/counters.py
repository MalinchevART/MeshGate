"""Ф2: броячи на защитите — в паметта (1 мин / 15 мин / 24 ч + последни 5
примера на защита), с изпразване в bridge_counters_1m на всеки 60 s.

Прозорците: 1m = последните 60 s (секундни кошове); 15m и 24h = минутни
кошове (текущата минута + предишните N-1). Без I/O — flush работи през
подаден `executemany`."""

from __future__ import annotations

import datetime as _dt
import time
from collections import defaultdict, deque

from .guards import BLOCK, PASS, TOTAL, WOULD_BLOCK, Ctx, Result

VERDICTS = (PASS, BLOCK, WOULD_BLOCK)
KEEP_MINUTES = 24 * 60 + 2
SAMPLES = 5
EVENT_SAMPLE_EVERY_S = 60.0   # ≤1 bridge_events пример на защита/мин


class BridgeStats:
    def __init__(self):
        # (guard, verdict) -> {minute_index: n}; minute_index = int(ts // 60)
        self.minutes: dict[tuple, dict[int, int]] = defaultdict(dict)
        # (guard, verdict) -> deque[(second, n)] само за последната минута
        self.seconds: dict[tuple, deque] = defaultdict(deque)
        self.samples: dict[str, deque] = defaultdict(lambda: deque(maxlen=SAMPLES))
        self.last_hit: dict[str, float] = {}
        self.pending: dict[tuple, int] = defaultdict(int)   # (minute, guard, verdict) -> delta
        self.last_event_sample: dict[str, float] = {}
        self.since_start = {"received": 0, "passed": 0, "blocked": 0,
                            "filtered": 0, "publish_error": 0}     # №33: passed ≠ публикувани

    def add(self, guard: str, verdict: str, now: float, n: int = 1) -> None:
        key = (guard, verdict)
        m = int(now // 60)
        d = self.minutes[key]
        d[m] = d.get(m, 0) + n
        if len(d) > KEEP_MINUTES + 5:
            for old in [k for k in d if k < m - KEEP_MINUTES]:
                del d[old]
        sec = int(now)
        q = self.seconds[key]
        if q and q[-1][0] == sec:
            q[-1] = (sec, q[-1][1] + n)
        else:
            q.append((sec, n))
        while q and q[0][0] <= sec - 60:
            q.popleft()
        self.pending[(m, guard, verdict)] += n

    def record(self, res: Result, ctx: Ctx, now: float) -> None:
        """Едно крайно решение за съобщението + решенията на оценените защити."""
        for g in res.passes:
            self.add(g, PASS, now)
        for h in res.hits:
            self.add(h.guard, h.verdict, now)
            self.last_hit[h.guard] = now
            self.samples[h.guard].appendleft({
                "ts": _iso(now), "topic": ctx.topic, "from": ctx.from_hex,
                "gateway": ctx.gateway_id, "reason": h.reason, "verdict": h.verdict,
            })
        self.since_start["received"] += 1
        if res.blocked:
            self.add(TOTAL, BLOCK, now)
            self.since_start["blocked"] += 1
        else:
            self.add(TOTAL, PASS, now)
            self.since_start["passed"] += 1

    def note(self, name: str) -> None:
        self.since_start[name] = self.since_start.get(name, 0) + 1

    def want_event_sample(self, guard: str, now: float) -> bool:
        """true най-много веднъж/мин на защита → ред в bridge_events."""
        if now - self.last_event_sample.get(guard, 0.0) >= EVENT_SAMPLE_EVERY_S:
            self.last_event_sample[guard] = now
            return True
        return False

    def window(self, guard: str, verdict: str, which: str, now: float) -> int:
        key = (guard, verdict)
        if which == "m1":
            q = self.seconds.get(key)
            if not q:
                return 0
            lo = int(now) - 60
            return sum(n for s, n in q if s > lo)
        span = 15 if which == "m15" else 24 * 60
        d = self.minutes.get(key)
        if not d:
            return 0
        m = int(now // 60)
        return sum(n for k, n in d.items() if m - span < k <= m)

    def snapshot(self, guards: list[str], now: float) -> dict:
        per = {}
        for g in guards:
            per[g] = {w: {v: self.window(g, v, w, now) for v in VERDICTS}
                      for w in ("m1", "m15", "h24")}
        totals = {}
        for w in ("m1", "m15", "h24"):
            p = self.window(TOTAL, PASS, w, now)
            b = self.window(TOTAL, BLOCK, w, now)
            totals[w] = {"received": p + b, "passed": p, "blocked": b}
        return {"guards": per, "totals": totals, "since_start": dict(self.since_start)}

    def last_hit_iso(self, guard: str) -> str | None:
        t = self.last_hit.get(guard)
        return _iso(t) if t else None

    def sample_list(self, guard: str) -> list[dict]:
        return list(self.samples.get(guard, ()))

    def take_pending(self) -> dict:
        p, self.pending = self.pending, defaultdict(int)
        return p

    def restore_pending(self, p: dict) -> None:
        for k, n in p.items():
            self.pending[k] += n

    def warm(self, rows) -> None:
        """Зарежда минутни кошове от БД (след рестарт) без да ги маркира за flush."""
        for guard, verdict, minute, n in rows:
            self.minutes[(guard, verdict)][int(minute.timestamp() // 60)] = int(n)


def _iso(ts: float) -> str:
    return _dt.datetime.fromtimestamp(ts, _dt.timezone.utc).isoformat(timespec="seconds")


def flush_rows(bridge_id: str, pending: dict) -> list[tuple]:
    return [
        (bridge_id, _dt.datetime.fromtimestamp(m * 60, _dt.timezone.utc), g, v, n)
        for (m, g, v), n in pending.items() if n
    ]


FLUSH_SQL = (
    "INSERT INTO bridge_counters_1m (bridge_id, minute, guard, verdict, n)"
    # само за мост, който още го има (изтритият междувременно не събаря партидата)
    " SELECT b.id, $2::timestamptz, $3::text, $4::text, $5::bigint FROM bridge_configs b WHERE b.id = $1::uuid FOR KEY SHARE"
    " ON CONFLICT (bridge_id, minute, guard, verdict)"
    " DO UPDATE SET n = bridge_counters_1m.n + EXCLUDED.n"
)
