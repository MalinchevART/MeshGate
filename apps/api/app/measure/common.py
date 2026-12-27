from __future__ import annotations

import datetime as dt
import statistics
from typing import Sequence

WINDOWS = {"24h": dt.timedelta(hours=24), "7d": dt.timedelta(days=7)}
QUERY_TIMEOUT = "120s"


def node_hex(n: int) -> str:
    return "!" + format(int(n) & 0xFFFFFFFF, "08x")


def node_int(s: str) -> int:
    s = (s or "").strip().lower()
    if not (s.startswith("!") and len(s) == 9):
        raise ValueError("bad_node_id")
    return int(s[1:], 16)


def median(xs: Sequence[float]) -> float:
    return float(statistics.median(xs))


async def fetch_limited(pool, sql: str, *args, timeout: str = QUERY_TIMEOUT):
    """Четене с statement_timeout: тежка заявка не държи връзка и заключване."""
    async with pool.acquire() as conn:
        async with conn.transaction(readonly=True):
            await conn.execute(f"SET LOCAL statement_timeout = '{timeout}'")
            return await conn.fetch(sql, *args)
