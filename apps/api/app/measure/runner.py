"""Почасов цикъл на измервателните задачи. Никога не пречи на приема: отделна asyncio задача,
заявките са само четене с таймаут, грешка в една задача не спира останалите, а между
задачите има пауза."""
from __future__ import annotations

import asyncio
import datetime as dt
import logging
import time
from typing import Awaitable, Callable

from . import beacons, capture, collisions, counter, fingerprint, hops, keystone, photometry, power, reach, roles, spill, witnesses

log = logging.getLogger("meshgate.measure")

INTERVAL_S = 3600
START_DELAY_S = 90
PAUSE_S = 2.0

Job = Callable[..., Awaitable[int]]


def jobs(ctx) -> list[tuple[str, float, Callable[[], Awaitable[int]]]]:
    """(име, минимален интервал в часове, функция) — тежките прозорци не се пускат всеки час."""
    pool = ctx["pool"]
    return [
        ("delivery_24h", 0.9, lambda: counter.compute(pool, "24h")),
        ("delivery_7d", 5.5, lambda: counter.compute(pool, "7d")),
        ("hops_24h", 0.9, lambda: hops.compute(pool, "24h")),
        ("hops_7d", 5.5, lambda: hops.compute(pool, "7d")),
        ("capture_packets", 0.9, lambda: capture.compute(pool, "packets")),
        ("capture_nodes", 5.5, lambda: capture.compute(pool, "nodes")),
        ("photometry", 0.9, lambda: photometry.run(ctx)),
        ("roles", 0.9, lambda: roles.compute(pool)),
        ("keystone", 5.5, lambda: keystone.compute(pool)),
        ("fingerprint", 0.9, lambda: fingerprint.compute(pool)),
        ("collisions", 5.5, lambda: collisions.compute(pool)),
        ("witnesses", 0.9, lambda: witnesses.compute(pool)),
        ("reach", 0.9, lambda: reach.compute(pool)),
        ("beacons", 0.9, lambda: beacons.compute(pool)),          # и хорът
        ("power", 0.9, lambda: power.compute(pool)),
        ("spill", 0.9, lambda: spill.compute(pool)),
    ]


async def _record(pool, job: str, ok: bool, dur: float, rows: int, err: str | None) -> None:
    try:
        await pool.execute(
            "INSERT INTO measure_runs (job, last_ok, last_error, duration_s, rows)"
            " VALUES ($1, CASE WHEN $2 THEN now() END, $3, $4, $5)"
            " ON CONFLICT (job) DO UPDATE SET"
            " last_ok = CASE WHEN $2 THEN now() ELSE measure_runs.last_ok END,"
            " last_error = $3, duration_s = $4, rows = $5", job, ok, err, dur, rows)
    except Exception:
        log.debug("measure: measure_runs", exc_info=True)


async def run_once(ctx, only: str | None = None, force: bool = False) -> dict:
    pool = ctx["pool"]
    out: dict[str, dict] = {}
    last = {r["job"]: r["last_ok"] for r in await pool.fetch("SELECT job, last_ok FROM measure_runs")}
    now = dt.datetime.now(dt.timezone.utc)
    for name, min_h, fn in jobs(ctx):
        if only and not name.startswith(only):
            continue
        lo = last.get(name)
        if not force and lo is not None and (now - lo).total_seconds() < min_h * 3600:
            continue
        t0 = time.monotonic()
        try:
            rows = await fn()
            out[name] = {"ok": True, "rows": rows}
            await _record(pool, name, True, time.monotonic() - t0, int(rows or 0), None)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("measure: %s", name)
            out[name] = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
            await _record(pool, name, False, time.monotonic() - t0, 0, f"{type(exc).__name__}: {exc}"[:300])
        await asyncio.sleep(PAUSE_S)
    return out


async def measure_loop(ctx, interval: float = INTERVAL_S) -> None:
    await asyncio.sleep(START_DELAY_S)
    while True:
        try:
            await run_once(ctx)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("measure: цикъл")
        await asyncio.sleep(interval)
