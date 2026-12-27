"""№17: дълга история — серии за период 24ч / 30д / 365д от агрегатите node_1h и net_1d (и gw_bridge_1h
за гейт). packet_obs НЕ се чете: суровите уши стоят 9 дни, а година се държи в малките агрегати
(така Raspberry Pi 5 не сканира сурови данни за дългите графики).
  24ч  → часови точки (24) от node_1h / gw_bridge_1h
  30д  → дневни точки (30) от net_1d (за нод — node_1h, групирано по ден)
  365д → дневни точки (365), същото
Всички часове/дни са UTC. Липсващите кофи се връщат като нули (графиката не „скача“)."""
from __future__ import annotations

import datetime as dt
import re

PERIODS = {"24h": 24, "30d": 30, "365d": 365}
NODE_RE = re.compile(r"^![0-9a-f]{1,8}$")


def parse_period(p: str | None) -> str:
    p = (p or "24h").strip().lower()
    return p if p in PERIODS else "24h"


def now_utc() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def buckets(period: str, now: dt.datetime | None = None) -> tuple[str, list[dt.datetime]]:
    """→ ('hour'|'day', начала на кофите, най-старата първа, последната съдържа „сега“)."""
    now = now or now_utc()
    if period == "24h":
        end = now.replace(minute=0, second=0, microsecond=0)
        return "hour", [end - dt.timedelta(hours=i) for i in range(23, -1, -1)]
    n = PERIODS[period]
    end = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return "day", [end - dt.timedelta(days=i) for i in range(n - 1, -1, -1)]


def _key(kind: str, t) -> str:
    if isinstance(t, dt.datetime):
        t = t.astimezone(dt.timezone.utc)
        return t.isoformat() if kind == "hour" else t.date().isoformat()
    return t.isoformat()


def fill(kind: str, bks: list[dt.datetime], got: dict, fields: tuple[str, ...]) -> list[dict]:
    out = []
    for b in bks:
        r = got.get(_key(kind, b)) or {}
        out.append({"t": b.isoformat(), **{f: int(r.get(f) or 0) for f in fields}})
    return out


async def _stopped(pool, kind: str, bks: list[dt.datetime]) -> list[int]:
    """Спрените от защитите копия по час или ден (UTC)."""
    trunc = "hour" if kind == "hour" else "day"
    rows = await pool.fetch(f"SELECT date_trunc('{trunc}', minute AT TIME ZONE 'UTC') AS t, sum(n)::bigint AS n FROM bridge_counters_1m"
                            " WHERE guard = '_total' AND verdict = 'block' AND minute >= $1 GROUP BY 1", bks[0])
    got = {_key(kind, r["t"].replace(tzinfo=dt.timezone.utc)): int(r["n"]) for r in rows}
    return [got.get(_key(kind, b), 0) for b in bks]


def down_seconds(downs: list[tuple], kind: str, bks: list[dt.datetime], now: dt.datetime) -> list[dict | None]:
    """Прекъсванията (име, от, до) → за всяка кофа: колко секунди и кои bridges."""
    w = dt.timedelta(hours=1) if kind == "hour" else dt.timedelta(days=1)
    least = 120 if kind == "hour" else 600          # кратко мигване при рестарт не е прекъсване
    out: list[dict | None] = []
    for b in bks:
        sec, names = 0.0, []
        for name, a, z in downs:
            s = (min(z or now, b + w) - max(a, b)).total_seconds()
            if s > 0:
                sec += s
                if name not in names:
                    names.append(name)
        out.append({"seconds": round(sec), "bridges": names[:6]} if sec >= least else None)
    return out


async def _outages(pool, kind: str, bks: list[dt.datetime], now: dt.datetime) -> list[dict | None]:
    from .bridge.history import outages
    rows = await pool.fetch("SELECT e.bridge_id, b.name, e.ts, e.reason FROM bridge_events e JOIN bridge_configs b ON b.id = e.bridge_id AND b.enabled AND b.remote_host <> 'remote-broker'"
                            " WHERE e.decision = 'state' AND e.ts >= $1 ORDER BY e.ts LIMIT 20000", bks[0])
    ev: dict = {}
    for r in rows:
        ev.setdefault(r["name"], []).append((r["ts"], r["reason"] or ""))
    downs = [(name, dt.datetime.fromisoformat(o["from"]), dt.datetime.fromisoformat(o["to"]) if o["to"] else None)
             for name, e in ev.items() for o in outages(e)]
    return down_seconds(downs, kind, bks, now)


async def network(pool, period: str, now: dt.datetime | None = None) -> dict:
    now = now or now_utc()
    period = parse_period(period)
    kind, bks = buckets(period, now)
    start = bks[0]
    fields = ("packets", "ears", "copies", "nodes")
    if kind == "hour":
        source = "node_1h"
        rows = await pool.fetch(
            "SELECT hour AS t, sum(packets)::int AS packets, sum(ears)::int AS ears, sum(copies)::int AS copies,"
            " count(DISTINCT mesh_from)::int AS nodes FROM node_1h WHERE hour >= $1 GROUP BY 1", start)
        ports = await pool.fetch(
            "SELECT portnum, sum(packets)::bigint AS packets FROM node_1h WHERE hour >= $1"
            " GROUP BY 1 ORDER BY 2 DESC LIMIT 12", start)
        chans = await pool.fetch(
            "SELECT channel, sum(packets)::bigint AS packets FROM node_1h WHERE hour >= $1"
            " GROUP BY 1 ORDER BY 2 DESC LIMIT 12", start)
    else:
        source = "net_1d"
        d0 = start.date()
        rows = await pool.fetch(
            "SELECT day AS t, packets, ears, copies, nodes FROM net_1d"
            " WHERE day >= $1 AND channel = '*' AND portnum = -2", d0)
        ports = await pool.fetch(
            "SELECT portnum, sum(packets)::bigint AS packets FROM net_1d WHERE day >= $1 AND channel <> '*'"
            " GROUP BY 1 ORDER BY 2 DESC LIMIT 12", d0)
        chans = await pool.fetch(
            "SELECT channel, sum(packets)::bigint AS packets FROM net_1d WHERE day >= $1 AND channel <> '*'"
            " GROUP BY 1 ORDER BY 2 DESC LIMIT 12", d0)
    got = {_key(kind, r["t"]): dict(r) for r in rows}
    points = fill(kind, bks, got, fields)
    prev = None
    if period == "30d":                      # същите дни от предишните 30: за сравнение
        old = {r["day"]: int(r["packets"]) for r in await pool.fetch(
            "SELECT day, packets FROM net_1d WHERE day >= $1 AND day < $2 AND channel = '*' AND portnum = -2",
            start.date() - dt.timedelta(days=30), start.date())}
        prev = [old.get(b.date() - dt.timedelta(days=30)) for b in bks]
    if period != "365d":
        for p, n, d in zip(points, await _stopped(pool, kind, bks), await _outages(pool, kind, bks, now)):
            p["blocked"], p["down"] = n, d
    raw = await pool.fetchval("SELECT min(ts) FROM packets")
    return {"period": period, "bucket": kind, "source": source, "prev": prev, "raw_from": raw.isoformat() if raw else None,
            "from": start.isoformat(), "points": points,
            "ports": [{"portnum": int(r["portnum"]), "packets": int(r["packets"])} for r in ports],
            "channels": [{"channel": r["channel"] or "?", "packets": int(r["packets"])} for r in chans]}


def node_num(node_id: str) -> int | None:
    nid = (node_id or "").strip().lower()
    return int(nid[1:], 16) if NODE_RE.match(nid) else None


async def node(pool, mesh_from: int, period: str, now: dt.datetime | None = None) -> dict:
    period = parse_period(period)
    kind, bks = buckets(period, now)
    start = bks[0]
    trunc = "hour" if kind == "hour" else "day"
    rows = await pool.fetch(
        f"SELECT date_trunc('{trunc}', hour AT TIME ZONE 'UTC') AS t, sum(packets)::int AS packets,"
        " sum(ears)::int AS ears, sum(copies)::int AS copies FROM node_1h"
        " WHERE mesh_from = $1 AND hour >= $2 GROUP BY 1", mesh_from, start)
    got = {}
    for r in rows:   # date_trunc върху „AT TIME ZONE UTC“ дава наивно време = UTC
        t = r["t"].replace(tzinfo=dt.timezone.utc)
        got[_key(kind, t)] = dict(r)
    ports = await pool.fetch(
        "SELECT portnum, sum(packets)::bigint AS packets FROM node_1h WHERE mesh_from = $1 AND hour >= $2"
        " GROUP BY 1 ORDER BY 2 DESC LIMIT 12", mesh_from, start)
    chans = await pool.fetch(
        "SELECT channel, sum(packets)::bigint AS packets FROM node_1h WHERE mesh_from = $1 AND hour >= $2"
        " GROUP BY 1 ORDER BY 2 DESC LIMIT 12", mesh_from, start)
    return {"period": period, "bucket": kind, "source": "node_1h", "from": start.isoformat(),
            "node": f"!{mesh_from:08x}", "points": fill(kind, bks, got, ("packets", "ears", "copies")),
            "ports": [{"portnum": int(r["portnum"]), "packets": int(r["packets"])} for r in ports],
            "channels": [{"channel": r["channel"] or "?", "packets": int(r["packets"])} for r in chans]}


async def gateway(pool, gw: str, period: str, now: dt.datetime | None = None) -> dict:
    period = parse_period(period)
    kind, bks = buckets(period, now)
    start = bks[0]
    trunc = "hour" if kind == "hour" else "day"
    rows = await pool.fetch(
        f"SELECT date_trunc('{trunc}', hour AT TIME ZONE 'UTC') AS t, sum(packets)::int AS packets,"
        " sum(unique_pkts)::int AS unique_pkts, sum(first_wins)::int AS first_wins,"
        " sum(dup_copies)::int AS dup_copies FROM gw_bridge_1h"
        " WHERE gateway_id = $1 AND hour >= $2 GROUP BY 1", gw, start)
    got = {_key(kind, r["t"].replace(tzinfo=dt.timezone.utc)): dict(r) for r in rows}
    return {"period": period, "bucket": kind, "source": "gw_bridge_1h", "from": start.isoformat(),
            "gateway": gw, "points": fill(kind, bks, got, ("packets", "unique_pkts", "first_wins", "dup_copies"))}
