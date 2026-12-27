"""Ф3: часов агрегат гейт × мост (gw_bridge_1h) от packet_obs.

Избор: отделна rollup задача, а НЕ в ObsWriter. Причини:
  * unique_pkts и first_wins сравняват ВСИЧКИ уши на един пакет (различни
    гейтове/мостове, често в различни flush-ове) — в паметта на ObsWriter това
    значи състояние по пакет и надпревара с flush-а; в SQL е един set-based
    прозоречен запрос върху вече записаните уши;
  * горещият път на ingest не плаща нищо (никакъв допълнителен запис/ключ);
  * заявката е на 5 мин върху 2 часа (индекс packet_obs(first_ts) + дялове по
    ден), идемпотентен upsert → може да се пуска когато и да е, наваксва сам.

Определения (hour = UTC час на НАЙ-РАННОТО ухо на пакета; пакетът е
(mesh_from, packet_id); ухо = ред в packet_obs, т.е. гейт × мост × ден):
  packets     — брой уши (пакет, чут през ухото, се брои веднъж)
  unique_pkts — уши на пакети, чути САМО през един гейт (в прозореца)
  first_wins  — ухото е с най-ранен first_ts (равни → по (гейт, мост) — един победител)
  dup_copies  — сума (copies − 1) на ушите
Ограничение: ухо през полунощ UTC са два реда (по ден) и се броят като две уши.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import logging

log = logging.getLogger("meshgate.gw_rollup")

ZERO_UUID = "00000000-0000-0000-0000-000000000000"
INTERVAL_S = 300
SLACK = dt.timedelta(minutes=10)   # по-късните уши на пакет, започнал преди прозореца

# $1 scan_start, $2 scan_end, $3 emit_from (само пакети с най-ранно ухо >= emit_from)
EARS_SQL = f"""
WITH ears AS (
  SELECT mesh_from, packet_id, gateway_id, bridge_id,
         coalesce(bridge_id, '{ZERO_UUID}'::uuid) AS bk, first_ts, copies
    FROM packet_obs
   WHERE day >= (($1::timestamptz) AT TIME ZONE 'UTC')::date
     AND first_ts >= $1 AND first_ts < $2
), ranked AS (
  SELECT e.*,
         row_number() OVER w AS rn,
         min(gateway_id) OVER p AS gmin, max(gateway_id) OVER p AS gmax,
         min(first_ts) OVER p AS pfirst
    FROM ears e
  WINDOW p AS (PARTITION BY mesh_from, packet_id),
         w AS (p ORDER BY first_ts, gateway_id, bk)
)
SELECT gateway_id, bridge_id,
       (date_trunc('hour', pfirst AT TIME ZONE 'UTC') AT TIME ZONE 'UTC') AS hour,
       count(*)::int AS packets,
       (count(*) FILTER (WHERE gmin = gmax))::int AS unique_pkts,
       (count(*) FILTER (WHERE rn = 1))::int AS first_wins,
       coalesce(sum(copies - 1), 0)::int AS dup_copies
  FROM ranked
 WHERE pfirst >= $3
 GROUP BY gateway_id, bridge_id, 3
"""

UPSERT_SQL = (
    "INSERT INTO gw_bridge_1h (gateway_id, bridge_id, hour, packets, unique_pkts, first_wins, dup_copies)"
    " VALUES ($1, $2::uuid, $3, $4, $5, $6, $7)"
    " ON CONFLICT (gateway_id, bridge_key, hour) DO UPDATE SET"
    "  packets = EXCLUDED.packets, unique_pkts = EXCLUDED.unique_pkts,"
    "  first_wins = EXCLUDED.first_wins, dup_copies = EXCLUDED.dup_copies"
)


# ---- №17: node_1h (час × нод × канал × порт) и net_1d (ден × канал × порт) ----
# $1 scan_start, $2 scan_end, $3 emit_from, $4 emit_to: пакетът е (mesh_from, packet_id);
# часът е на НАЙ-РАННОТО му ухо; packets = уникални пакети, ears = уши, copies = сума на копията.
NODE_SQL = """
WITH pkt AS (
  SELECT mesh_from, packet_id, min(first_ts) AS pfirst,
         coalesce(max(channel), '') AS channel, coalesce(max(portnum), -1)::smallint AS portnum,
         count(*)::int AS ears, sum(copies)::int AS copies
    FROM packet_obs
   WHERE day >= (($1::timestamptz) AT TIME ZONE 'UTC')::date
     AND first_ts >= $1 AND first_ts < $2
   GROUP BY mesh_from, packet_id
)
SELECT (date_trunc('hour', pfirst AT TIME ZONE 'UTC') AT TIME ZONE 'UTC') AS hour,
       mesh_from, channel, portnum,
       count(*)::int AS packets, sum(ears)::int AS ears, sum(copies)::int AS copies
  FROM pkt WHERE pfirst >= $3 AND pfirst < $4
 GROUP BY 1, mesh_from, channel, portnum
"""

NODE_UPSERT = (
    "INSERT INTO node_1h (hour, mesh_from, channel, portnum, packets, ears, copies)"
    " VALUES ($1, $2, $3, $4, $5, $6, $7)"
    " ON CONFLICT (hour, mesh_from, channel, portnum) DO UPDATE SET"
    "  packets = EXCLUDED.packets, ears = EXCLUDED.ears, copies = EXCLUDED.copies")

# $1 ден от (UTC), $2 ден до (изключително). Редът „всичко“ (channel='*', portnum=-2) носи
# различните податели за деня през всички канали/портове.
NET_SQL = """
INSERT INTO net_1d (day, channel, portnum, packets, ears, copies, nodes)
SELECT (hour AT TIME ZONE 'UTC')::date AS day, channel, portnum,
       sum(packets)::int, sum(ears)::int, sum(copies)::int, count(DISTINCT mesh_from)::int
  FROM node_1h
 WHERE hour >= (($1::date)::timestamp AT TIME ZONE 'UTC') AND hour < (($2::date)::timestamp AT TIME ZONE 'UTC')
 GROUP BY 1, channel, portnum
UNION ALL
SELECT (hour AT TIME ZONE 'UTC')::date, '*', -2,
       sum(packets)::int, sum(ears)::int, sum(copies)::int, count(DISTINCT mesh_from)::int
  FROM node_1h
 WHERE hour >= (($1::date)::timestamp AT TIME ZONE 'UTC') AND hour < (($2::date)::timestamp AT TIME ZONE 'UTC')
 GROUP BY 1
ON CONFLICT (day, channel, portnum) DO UPDATE SET
  packets = EXCLUDED.packets, ears = EXCLUDED.ears, copies = EXCLUDED.copies, nodes = EXCLUDED.nodes
"""


async def rollup_nodes(pool, start: dt.datetime, end: dt.datetime) -> int:
    """node_1h за пакети с най-ранно ухо в [start, end) → брой записани реда; след това net_1d
    за засегнатите дни. Идемпотентно (upsert) — безопасно за повторно пускане и за наваксване."""
    rows = await pool.fetch(NODE_SQL, start - SLACK, end + SLACK, start, end)
    async with pool.acquire() as conn:
        async with conn.transaction():
            if rows:
                await conn.executemany(NODE_UPSERT, [
                    (r["hour"], r["mesh_from"], r["channel"], r["portnum"],
                     r["packets"], r["ears"], r["copies"]) for r in rows])
            d0 = start.astimezone(dt.timezone.utc).date()
            d1 = (end - dt.timedelta(seconds=1)).astimezone(dt.timezone.utc).date()
            d = d0
            while d <= d1:
                await conn.execute(NET_SQL, d, d + dt.timedelta(days=1))
                d += dt.timedelta(days=1)
    return len(rows)


async def backfill_nodes(pool, days: int = 9, now: dt.datetime | None = None) -> int:
    """Еднократно (празен node_1h): зарежда наличните уши на packet_obs по часове назад."""
    now = now or dt.datetime.now(dt.timezone.utc)
    end = hour_floor(now) + dt.timedelta(hours=1)
    total = 0
    cur = end - dt.timedelta(days=days)
    while cur < end:
        nxt = min(cur + dt.timedelta(hours=6), end)
        total += await rollup_nodes(pool, cur, nxt)
        cur = nxt
    return total


def hour_floor(t: dt.datetime) -> dt.datetime:
    t = t.astimezone(dt.timezone.utc)
    return t.replace(minute=0, second=0, microsecond=0)


def compute_rollup(ears: list[dict], emit_from: dt.datetime | None = None) -> dict:
    """Чист еталон на EARS_SQL (за unit тестове и сверка със SQL).
    ears: [{mesh_from, packet_id, gateway_id, bridge_id|None, first_ts, copies}].
    → {(gateway_id, bridge_id|None, hour): {packets, unique_pkts, first_wins, dup_copies}}"""
    by_pkt: dict[tuple, list[dict]] = {}
    for e in ears:
        by_pkt.setdefault((e["mesh_from"], e["packet_id"]), []).append(e)
    out: dict[tuple, dict] = {}
    for group in by_pkt.values():
        group = sorted(group, key=lambda e: (e["first_ts"], e["gateway_id"],
                                             str(e.get("bridge_id") or ZERO_UUID)))
        pfirst = group[0]["first_ts"]
        if emit_from is not None and pfirst < emit_from:
            continue
        hour = hour_floor(pfirst)
        single_gw = len({e["gateway_id"] for e in group}) == 1
        for i, e in enumerate(group):
            cell = out.setdefault((e["gateway_id"], e.get("bridge_id"), hour),
                                  {"packets": 0, "unique_pkts": 0, "first_wins": 0, "dup_copies": 0})
            cell["packets"] += 1
            cell["unique_pkts"] += 1 if single_gw else 0
            cell["first_wins"] += 1 if i == 0 else 0
            cell["dup_copies"] += max(int(e.get("copies") or 1) - 1, 0)
    return out


async def fetch_ears_rollup(conn, start: dt.datetime, end: dt.datetime,
                            emit_from: dt.datetime | None = None) -> list:
    return await conn.fetch(EARS_SQL, start, end, emit_from or start)


async def run_once(pool, now: dt.datetime | None = None) -> dict:
    """Пресмята текущия и предходния час (идемпотентно) + node_num на гейтовете."""
    now = now or dt.datetime.now(dt.timezone.utc)
    cur = hour_floor(now)
    prev = cur - dt.timedelta(hours=1)
    rows = await pool.fetch(EARS_SQL, prev - SLACK, cur + dt.timedelta(hours=1), prev)
    async with pool.acquire() as conn:
        async with conn.transaction():
            if rows:
                await conn.executemany(UPSERT_SQL, [
                    (r["gateway_id"], r["bridge_id"], r["hour"], r["packets"],
                     r["unique_pkts"], r["first_wins"], r["dup_copies"]) for r in rows])
            await conn.execute(
                "UPDATE gateways SET node_num = ('x' || substr(gateway_id, 2))::bit(32)::bigint"
                " WHERE node_num IS NULL AND gateway_id ~ '^![0-9a-f]{8}$'")
    node_rows = await rollup_nodes(pool, prev, cur + dt.timedelta(hours=1))   # №17
    return {"rows": len(rows), "node_rows": node_rows, "from": prev.isoformat()}


async def rollup_loop(pool, interval: float = INTERVAL_S) -> None:
    await asyncio.sleep(5)
    try:   # №17: първо пускане — наваксва node_1h/net_1d от наличните уши
        if not await pool.fetchval("SELECT EXISTS (SELECT 1 FROM node_1h)"):
            log.info("gw_rollup: backfill node_1h: %s реда", await backfill_nodes(pool))
    except asyncio.CancelledError:
        raise
    except Exception:
        log.exception("gw_rollup: backfill")
    while True:
        try:
            await run_once(pool)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("gw_rollup: грешка")
        await asyncio.sleep(interval)
