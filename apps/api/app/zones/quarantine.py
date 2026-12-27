"""№9: карантина за нов гейт.

Нов (непознат досега) MQTT гейт влиза в зона `quarantine` — само наблюдение,
без препращане — за N часа. Излиза по критерии (достатъчно пакети, без
аномалии, оценка над праг; и мина времето N) или с един клик.

Режими (настройка `quarantine` в settings):
  advice (по подразбиране) — само предложение: състояние `suggested`, нищо не
                             се блокира; операторът приема („в карантина“) с клик;
  auto                     — гейтът влиза направо в `active` (зона quarantine);
  off                      — функцията е изключена (новите гейтове са `exempt`).

Чистите функции (decide_entry, evaluate_release) са без I/O — тестват се директно."""
from __future__ import annotations

import asyncio
import datetime as dt
import logging
import re

from ..security import audit, get_setting

log = logging.getLogger("meshgate.quarantine")

SETTINGS_KEY = "quarantine"
DEFAULTS = {"mode": "advice", "hours": 24, "min_packets": 200, "min_score": 50}
MODES = ("advice", "auto", "off")
TICK_S = 60.0
GW_RE = re.compile(r"^![0-9a-f]{8}$")   # само реален гейт (не префикс на тема „nm/…“, не bridge:…)


def clean_settings(raw: dict | None) -> dict:
    """Валидира/нормализира настройките; ValueError → 422."""
    cfg = {**DEFAULTS, **{k: v for k, v in (raw or {}).items() if k in DEFAULTS}}
    if cfg["mode"] not in MODES:
        raise ValueError(f"mode трябва да е един от {', '.join(MODES)}")
    for k, lo, hi in (("hours", 1, 24 * 14), ("min_packets", 1, 1_000_000), ("min_score", 0, 100)):
        v = cfg[k]
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not (lo <= v <= hi):
            raise ValueError(f"{k} трябва да е число от {lo} до {hi}")
        cfg[k] = int(v)
    return cfg


def decide_entry(cfg: dict, trust: str, kind: str | None, gateway_id: str | None = None) -> str:
    """Ново-излюпен гейт → следващо състояние."""
    if cfg["mode"] == "off" or trust == "trusted" or (kind not in (None, "mqtt")) \
            or (gateway_id is not None and not GW_RE.match(gateway_id)):
        return "exempt"
    return "active" if cfg["mode"] == "auto" else "suggested"


def evaluate_release(cfg: dict, *, since: dt.datetime, until: dt.datetime, now: dt.datetime,
                     packets: int, anomalies: int, score: int | None) -> dict:
    """Критериите за излизане. ready = всички изпълнени."""
    checks = {
        "time": now >= until,
        "packets": packets >= cfg["min_packets"],
        "anomalies": anomalies == 0,
        "score": score is not None and score >= cfg["min_score"],
    }
    return {"ready": all(checks.values()), "checks": checks, "packets": packets,
            "anomalies": anomalies, "score": score,
            "elapsed_h": round((now - since).total_seconds() / 3600, 1),
            "remaining_h": max(0.0, round((until - now).total_seconds() / 3600, 1))}


async def settings(pool) -> dict:
    cur = await get_setting(pool, SETTINGS_KEY, DEFAULTS)
    try:
        return clean_settings(cur)
    except ValueError:
        return dict(DEFAULTS)


async def release_stats(pool, rows) -> dict[str, dict]:
    """Пакети от началото на карантината, отворени аномалии и оценка — за списък редове."""
    if not rows:
        return {}
    ids = [r["gateway_id"] for r in rows]
    sinces = [r["quarantine_since"] for r in rows]
    lo = min(sinces)
    pk = {r["gateway_id"]: r["n"] for r in await pool.fetch(
        "SELECT o.gateway_id, count(*)::int AS n FROM packet_obs o"
        " JOIN unnest($1::text[], $2::timestamptz[]) AS q(gw, since) ON o.gateway_id = q.gw AND o.first_ts >= q.since"
        " WHERE o.day >= (($3::timestamptz) AT TIME ZONE 'UTC')::date GROUP BY 1", ids, sinces, lo)}
    an = {r["id"]: r["n"] for r in await pool.fetch(
        "SELECT lower(culprit->>'id') AS id, count(*)::int AS n FROM net_anomalies"
        " WHERE status <> 'resolved' AND culprit->>'type' = 'gateway' AND lower(culprit->>'id') = ANY($1::text[])"
        " GROUP BY 1", [i.lower() for i in ids])}
    sc = {r["subject"].lower(): r["score"] for r in await pool.fetch(
        "SELECT subject, score FROM gw_scores WHERE subject_type = 'gateway' AND subject = ANY($1::text[])", ids)}
    return {i: {"packets": pk.get(i, 0), "anomalies": an.get(i.lower(), 0), "score": sc.get(i.lower())}
            for i in ids}


_FIELDS = "gateway_id, kind, trust, first_seen, quarantine_state, quarantine_since, quarantine_until"


class QuarantineManager:
    def __init__(self, pool, zones=None, every_s: float = TICK_S):
        self.pool, self.zones, self.every_s = pool, zones, every_s
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()
        self.last_run_at = None
        self.last_error: str | None = None

    async def _reload_zones(self) -> None:
        if self.zones is not None:
            try:
                await self.zones.reload()
            except Exception:
                log.exception("quarantine: зоните не се презаредиха")

    async def sweep(self, now: dt.datetime | None = None) -> dict:
        """Един цикъл: pending → suggested|active|exempt; suggested|active → released по критерии."""
        now = now or dt.datetime.now(dt.timezone.utc)
        cfg = await settings(self.pool)
        entered = released = 0
        changed_enforced = False
        for r in await self.pool.fetch(f"SELECT {_FIELDS} FROM gateways WHERE quarantine_state = 'pending'"):
            st = decide_entry(cfg, r["trust"], r["kind"], r["gateway_id"])
            if st == "exempt":
                await self.pool.execute(
                    "UPDATE gateways SET quarantine_state = 'exempt' WHERE gateway_id = $1 AND quarantine_state = 'pending'",
                    r["gateway_id"])
                continue
            since = r["first_seen"] if r["first_seen"] > now - dt.timedelta(hours=cfg["hours"]) else now
            until = since + dt.timedelta(hours=cfg["hours"])
            if await self.pool.fetchval(
                    "UPDATE gateways SET quarantine_state = $2, quarantine_since = $3, quarantine_until = $4,"
                    " quarantine_reason = 'new' WHERE gateway_id = $1 AND quarantine_state = 'pending' RETURNING 1",
                    r["gateway_id"], st, since, until):
                entered += 1
                changed_enforced |= st == "active"
                await audit(self.pool, None, "gateway.quarantine.enter", "gateway", r["gateway_id"],
                            {"state": st, "mode": cfg["mode"], "until": until.isoformat()})
        live = await self.pool.fetch(
            f"SELECT {_FIELDS} FROM gateways WHERE quarantine_state IN ('suggested','active')")
        stats = await release_stats(self.pool, live)
        for r in live:
            s = stats[r["gateway_id"]]
            ev = evaluate_release(cfg, since=r["quarantine_since"], until=r["quarantine_until"], now=now, **s)
            if ev["ready"]:
                await self.release(r["gateway_id"], "criteria", by=None, prev=r["quarantine_state"])
                released += 1
                changed_enforced |= r["quarantine_state"] == "active"
        if changed_enforced:
            await self._reload_zones()
        self.last_run_at, self.last_error = now, None
        return {"entered": entered, "released": released}

    async def release(self, gw: str, reason: str, by=None, prev: str | None = None) -> bool:
        ok = await self.pool.fetchval(
            "UPDATE gateways SET quarantine_state = 'released', quarantine_released_at = now(),"
            " quarantine_reason = $2 WHERE gateway_id = $1 AND quarantine_state IN ('suggested','active')"
            " RETURNING 1", gw, reason)
        if ok:
            await audit(self.pool, by, "gateway.quarantine.release", "gateway", gw, {"reason": reason})
        return bool(ok)

    async def start_quarantine(self, gw: str, by=None, hours: int | None = None) -> bool:
        """Принема предложението / слага гейт в карантина с клик → `active`."""
        cfg = await settings(self.pool)
        h = hours or cfg["hours"]
        ok = await self.pool.fetchval(
            "UPDATE gateways SET quarantine_state = 'active', quarantine_since = now(),"
            " quarantine_until = now() + make_interval(hours => $2), quarantine_reason = 'manual',"
            " quarantine_released_at = NULL WHERE gateway_id = $1 AND trust <> 'trusted'"
            " AND quarantine_state IN ('pending','suggested','released','exempt') RETURNING 1", gw, h)
        if ok:
            await audit(self.pool, by, "gateway.quarantine.start", "gateway", gw, {"hours": h})
            await self._reload_zones()
        return bool(ok)

    def start(self, first_delay_s: float = 10.0) -> None:
        self._task = asyncio.create_task(self._loop(first_delay_s), name="quarantine")

    async def _loop(self, delay: float) -> None:
        while not self._stop.is_set():
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=delay)
                return
            except asyncio.TimeoutError:
                pass
            try:
                await self.sweep()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.last_error = f"{type(exc).__name__}: {exc}"
                log.exception("quarantine: цикъл")
            delay = self.every_s

    async def stop(self) -> None:
        self._stop.set()
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass


def _iso(v):
    return v.isoformat() if v is not None else None


async def overview(pool, names_res=None) -> dict:
    """Лентата „Нови гейтове“: гейтове в карантина/предложение + излезлите през последните 24 ч,
    с готовността за излизане (критерии) и име през резолвера."""
    cfg = await settings(pool)
    now = dt.datetime.now(dt.timezone.utc)
    rows = await pool.fetch(
        f"SELECT {_FIELDS}, quarantine_released_at, quarantine_reason, last_heard FROM gateways"
        " WHERE quarantine_state IN ('suggested','active')"
        "    OR (quarantine_state = 'released' AND quarantine_released_at > now() - interval '24 hours')"
        " ORDER BY first_seen DESC LIMIT 200")
    live = [r for r in rows if r["quarantine_state"] in ("suggested", "active")]
    stats = await release_stats(pool, live)
    nm = await names_res.many([r["gateway_id"] for r in rows]) if names_res and rows else {}
    items = []
    for r in rows:
        g = r["gateway_id"]
        it = {"gateway_id": g, "name": (nm.get(g) or {}).get("title") or g, "state": r["quarantine_state"],
              "enforced": r["quarantine_state"] == "active", "first_seen": _iso(r["first_seen"]),
              "since": _iso(r["quarantine_since"]), "until": _iso(r["quarantine_until"]),
              "released_at": _iso(r["quarantine_released_at"]), "reason": r["quarantine_reason"],
              "last_heard": _iso(r["last_heard"]), "release": None}
        if g in stats:
            it["release"] = {**evaluate_release(cfg, since=r["quarantine_since"], until=r["quarantine_until"],
                                                now=now, **stats[g]),
                             "min_packets": cfg["min_packets"], "min_score": cfg["min_score"]}
        items.append(it)
    return {"settings": cfg, "items": items,
            "counts": {"active": sum(i["state"] == "active" for i in items),
                       "suggested": sum(i["state"] == "suggested" for i in items),
                       "released_24h": sum(i["state"] == "released" for i in items)}}
