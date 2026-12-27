"""№18: маркер „дупка в данните“ за периодите, в които приемникът е бил спрян.
Пулсът е ред в settings ('receiver_beat'), писан на всеки BEAT_S само докато приемникът е свързан и абониран.
 * Старт на API: ако последният пулс е по-стар от GAP_MIN_S → дупка [пулс, сега] (причина receiver_stopped).
 * По време на работа: ако връзката с брокера е била паднала ≥ GAP_MIN_S → дупка (broker_down).
Кратки рестарти (< GAP_MIN_S) не са дупка — постоянната QoS 1 сесия връща опашката."""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import logging

log = logging.getLogger("meshgate.gaps")

BEAT_S = 20
GAP_MIN_S = 90
KEY = "receiver_beat"


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def is_gap(last_beat: dt.datetime | None, now: dt.datetime, min_s: float = GAP_MIN_S) -> bool:
    return last_beat is not None and (now - last_beat).total_seconds() >= min_s


async def read_beat(pool) -> dt.datetime | None:
    v = await pool.fetchval("SELECT value->>'ts' FROM settings WHERE key = $1", KEY)
    try:
        return dt.datetime.fromisoformat(v) if v else None
    except ValueError:
        return None


async def write_beat(pool, now: dt.datetime | None = None) -> None:
    now = now or utcnow()
    await pool.execute(
        "INSERT INTO settings (key, value) VALUES ($1, $2::jsonb)"
        " ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()",
        KEY, json.dumps({"ts": now.isoformat()}))


async def add_gap(pool, start: dt.datetime, end: dt.datetime, reason: str, resumed: bool | None) -> int:
    return await pool.fetchval(
        "INSERT INTO data_gaps (from_ts, to_ts, reason, resumed) VALUES ($1, $2, $3, $4) RETURNING id",
        start, end, reason, resumed)


async def record_start(pool, now: dt.datetime | None = None, resumed: bool | None = None) -> int | None:
    """Вика се при (повторно) стартиране, СЛЕД като приемникът е свързан. Връща id на дупката или None."""
    now = now or utcnow()
    last = await read_beat(pool)
    gid = None
    if is_gap(last, now):
        gid = await add_gap(pool, last, now, "receiver_stopped", resumed)
        log.warning("приемникът е бил спрян %s → %s — записана дупка в данните", last.isoformat(), now.isoformat())
    await write_beat(pool, now)
    return gid


async def gaps_between(pool, start: dt.datetime) -> list[dict]:
    rows = await pool.fetch(
        "SELECT from_ts, to_ts, reason, resumed FROM data_gaps WHERE to_ts >= $1 ORDER BY from_ts", start)
    return [{"from": r["from_ts"].isoformat(), "to": r["to_ts"].isoformat(), "reason": r["reason"],
             "resumed": r["resumed"]} for r in rows]


async def gap_loop(pool, ingest, beat_s: float = BEAT_S) -> None:
    """Пулс + откриване на падане на връзката по време на работа. Стартира след ingest.subscribed."""
    try:
        await asyncio.wait_for(ingest.subscribed.wait(), timeout=120)
    except asyncio.TimeoutError:
        log.warning("gaps: приемникът не се е абонирал за 120 с — пулсът започва щом се свърже")
        await ingest.subscribed.wait()
    try:
        await record_start(pool, resumed=ingest.session_present)
    except Exception:
        log.exception("gaps: record_start")
    last_ok = utcnow()
    down_since: dt.datetime | None = None
    while True:
        await asyncio.sleep(beat_s)
        try:
            now = utcnow()
            if ingest.healthy:
                if down_since is not None and is_gap(down_since, now):
                    await add_gap(pool, down_since, now, "broker_down", ingest.session_present)
                down_since = None
                last_ok = now
                await write_beat(pool, now)
            elif down_since is None:
                down_since = last_ok
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("gaps: пулс")
