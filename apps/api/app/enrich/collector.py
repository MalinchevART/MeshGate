"""Ф6a: NodeEnricher — пасивно събиране. Наблюденията се натрупват в паметта
(синхронно, O(1), без I/O в пътя на пакета) и се пишат на партиди на ~2 s
(executemany ... ON CONFLICT), като ObsWriter. След запис се преизчислява
статусът (unknown→partial→known, без понижаване) на засегнатите възли.
Веднъж на 10 мин се извежда позицията на възли без реална (центроид)."""

import asyncio
import datetime as _dt
import json
import logging
import time

import asyncpg

from .observations import (CONF, IDENTITY_TYPES, STOPPED_CONF_CAP, STATUS_RANK, Observation, extract, snr_weighted_centroid,
                           valid_position)

log = logging.getLogger("meshgate.enrich")

FLUSH_INTERVAL_S = 2.0
INFER_INTERVAL_S = 600.0
MAX_KEYS = 20000

UPSERT_ATTR = (
    "INSERT INTO node_attr_obs (node_id, attr, value, source, confidence, gateway_id, bridge_id,"
    " zone, vkey, seen_count, first_ts, ts)"
    " VALUES ($1,$2,$3::jsonb,$4,$5,$6,$7::uuid,$8,$9,$10,$11,$12)"
    " ON CONFLICT (node_id, attr, source, coalesce(gateway_id, ''),"
    "  (coalesce(bridge_id, '00000000-0000-0000-0000-000000000000'::uuid)), vkey)"
    " DO UPDATE SET"
    "  value = CASE WHEN EXCLUDED.ts >= node_attr_obs.ts THEN EXCLUDED.value ELSE node_attr_obs.value END,"
    "  seen_count = node_attr_obs.seen_count + EXCLUDED.seen_count,"
    "  first_ts = least(node_attr_obs.first_ts, EXCLUDED.first_ts),"
    "  ts = greatest(node_attr_obs.ts, EXCLUDED.ts),"
    "  confidence = greatest(node_attr_obs.confidence, EXCLUDED.confidence),"
    "  zone = coalesce(EXCLUDED.zone, node_attr_obs.zone)"
)
# възелът се създава (като „непознат"), ако го няма; реалната позиция печели
# над изведената и по-новата над по-старата
UPSERT_REG = (
    "INSERT INTO node_registry (node_id, last_heard, firmware, last_position, hw_model, role,"
    " first_pubkey_fp)"
    " VALUES ($1, $2, $3, $4::jsonb, $5, $6, $7)"
    " ON CONFLICT (node_id) DO UPDATE SET"
    "  last_heard = greatest(node_registry.last_heard, EXCLUDED.last_heard),"
    "  firmware = coalesce(EXCLUDED.firmware, node_registry.firmware),"
    "  hw_model = coalesce(node_registry.hw_model, EXCLUDED.hw_model),"
    "  role = coalesce(node_registry.role, EXCLUDED.role),"
    "  first_pubkey_fp = coalesce(node_registry.first_pubkey_fp, EXCLUDED.first_pubkey_fp),"
    "  last_position = CASE WHEN EXCLUDED.last_position IS NULL THEN node_registry.last_position"
    "   WHEN node_registry.last_position IS NULL OR node_registry.last_position->>'source' = 'inferred'"
    "     OR (EXCLUDED.last_position->>'ts')::float8 >= (node_registry.last_position->>'ts')::float8"
    "   THEN EXCLUDED.last_position ELSE node_registry.last_position END"
)
UPDATE_STATUS = (
    "UPDATE node_registry r SET status = s.st FROM ("
    " SELECT g.node_id, CASE"
    "  WHEN EXISTS (SELECT 1 FROM node_attr_obs o WHERE o.node_id = g.node_id AND o.source = 'nodeinfo'"
    "               AND o.attr IN ('long_name','short_name'))"
    "    OR ((g.long_name IS NOT NULL OR g.short_name IS NOT NULL)"
    "        AND coalesce(g.name_source, 'nodeinfo') <> 'map_report') THEN 'known'"
    "  WHEN g.long_name IS NOT NULL OR g.short_name IS NOT NULL OR g.hw_model IS NOT NULL"
    "    OR g.role IS NOT NULL OR g.firmware IS NOT NULL"
    "    OR (g.last_position IS NOT NULL AND g.last_position->>'source' <> 'inferred') THEN 'partial'"
    "  ELSE 'unknown' END AS st"
    " FROM node_registry g WHERE g.node_id = ANY($1::text[])) s"
    " WHERE r.node_id = s.node_id AND"
    "  (CASE r.status WHEN 'unknown' THEN 0 WHEN 'partial' THEN 1 ELSE 2 END) <"
    "  (CASE s.st WHEN 'unknown' THEN 0 WHEN 'partial' THEN 1 ELSE 2 END)"
)


def _ts(t: float) -> _dt.datetime:
    return _dt.datetime.fromtimestamp(t, _dt.timezone.utc)


class _Entry:
    __slots__ = ("obs", "seen", "first_ts", "ts")

    def __init__(self, o: Observation):
        self.obs, self.seen, self.first_ts, self.ts = o, 0, o.ts, o.ts


class NodeEnricher:
    def __init__(self, pool: asyncpg.Pool | None, flush_interval: float = FLUSH_INTERVAL_S,
                 max_keys: int = MAX_KEYS):
        self.pool = pool
        self.flush_interval = flush_interval
        self.max_keys = max_keys
        self.names = None            # NameResolver (инвалидира се при нов статус/име)
        self.on_enriched = None      # Ф9: callback({node: [attr…]}) след успешен запис → ExtHub node.enriched
        self._attrs: dict[tuple, _Entry] = {}
        self._touched: dict[str, float] = {}       # node → last_ts
        self._reg: dict[str, dict] = {}            # node → {firmware, last_position, hw_model, role, fp}
        self._task: asyncio.Task | None = None
        self._infer_task: asyncio.Task | None = None
        self._stop = asyncio.Event()
        self._wake = asyncio.Event()
        self._lock = asyncio.Lock()
        self.counters = {"observed": 0, "flushed_rows": 0, "flushes": 0, "dropped_overflow": 0,
                         "errors": 0, "status_upgrades": 0, "inferred_positions": 0, "names_from_stopped": 0,
                         "last_error": None}

    # ---- вход (синхронно) ----
    def collect(self, mesh, sender, gateway, origin: str | None = None,
                zone: str | None = None, ts: float | None = None,
                conf_cap: float | None = None) -> int:
        from ..ingest.obs_writer import _bridge_uuid
        ts = ts if ts is not None else time.time()
        obs, seen = extract(mesh, sender, gateway, _bridge_uuid(origin), zone, ts)
        if conf_cap is not None:   # недоверен гейт / спрян пакет: не бие собствените източници
            for o in obs:
                if o.confidence is not None and o.confidence > conf_cap:
                    o.confidence = conf_cap
        for nid in seen:
            self._touch(nid, ts)
        for o in obs:
            self.observe(o)
        return len(obs)

    def collect_stopped(self, mesh, sender, gateway, origin: str | None = None,
                        zone: str | None = None) -> int:
        """П2: самоличност (NODEINFO/MAP_REPORT) от пакет, спрян от защита, филтър
        или дедуп — името пак се учи, но с по-ниско доверие."""
        n = self.collect(mesh, sender, gateway, origin, zone, conf_cap=STOPPED_CONF_CAP)
        if n and (mesh or {}).get("packet_type") in IDENTITY_TYPES:
            self.counters["names_from_stopped"] = self.counters.get("names_from_stopped", 0) + 1
        return n

    def _touch(self, nid: str, ts: float) -> None:
        if len(self._touched) < 2 * self.max_keys or nid in self._touched:
            self._touched[nid] = max(ts, self._touched.get(nid, 0.0))

    def observe(self, o: Observation) -> bool:
        k = o.key()
        e = self._attrs.get(k)
        if e is None:
            if len(self._attrs) >= 2 * self.max_keys:
                self.counters["dropped_overflow"] += 1
                return False
            e = self._attrs[k] = _Entry(o)
            if len(self._attrs) >= self.max_keys:
                self._wake.set()
        e.seen += 1
        e.first_ts = min(e.first_ts, o.ts)
        if o.ts >= e.ts:
            e.ts, e.obs = o.ts, o   # последната стойност (за летливите)
        self.counters["observed"] += 1
        # профил на регистъра: реална позиция / firmware / hw / role / първи pubkey
        r = self._reg.setdefault(o.node_id, {})
        self._touch(o.node_id, o.ts)
        if o.attr == "position" and o.source != "inferred" and isinstance(o.value, dict):
            cur = r.get("last_position")
            if cur is None or o.ts >= cur["ts"]:
                r["last_position"] = {**o.value, "source": o.source, "confidence": o.confidence,
                                      "ts": o.ts, "gateway_id": o.gateway_id}
        elif o.attr == "firmware":
            r["firmware"] = str(o.value)[:64]
        elif o.attr in ("hw_model", "role") and isinstance(o.value, int):
            r[o.attr] = o.value
        elif o.attr == "pubkey_fp" and isinstance(o.value, str):
            r.setdefault("fp", o.value)
        return True

    # ---- запис ----
    async def flush(self) -> int:
        if self.pool is None:
            return 0
        async with self._lock:
            attrs, self._attrs = self._attrs, {}
            touched, self._touched = self._touched, {}
            reg, self._reg = self._reg, {}
            if not attrs and not touched:
                return 0
            try:
                n_up = await self._write(attrs, touched, reg)
            except asyncio.CancelledError:              # отмяна по време на запис → stop() го записва
                self._requeue(attrs, touched, reg)
                raise
            except Exception as exc:
                self.counters["errors"] += 1
                self.counters["last_error"] = str(exc)[:200]
                log.exception("enrich: изпразването пропадна (%d наблюдения) — връщам в паметта",
                              len(attrs))
                self._requeue(attrs, touched, reg)
                return 0
            self.counters["flushes"] += 1
            self.counters["flushed_rows"] += len(attrs)
            self.counters["status_upgrades"] += n_up
            if self.names is not None:
                self.names.invalidate()
            if self.on_enriched is not None and attrs:
                try:
                    changed: dict[str, set] = {}
                    for e in attrs.values():
                        changed.setdefault(e.obs.node_id, set()).add(e.obs.attr)
                    self.on_enriched({n: sorted(a) for n, a in changed.items()})
                except Exception:
                    log.exception("enrich: on_enriched")
            return len(attrs)

    async def _write(self, attrs: dict, touched: dict, reg: dict) -> int:
        rows = []
        for k in sorted(attrs):
            e = attrs[k]
            o = e.obs
            rows.append((o.node_id, o.attr, json.dumps(o.value, ensure_ascii=False), o.source,
                         float(o.confidence), o.gateway_id, o.bridge_id, o.zone, o.vkey,
                         e.seen, _ts(e.first_ts), _ts(e.ts)))
        reg_rows = []
        for nid in sorted(touched):
            r = reg.get(nid, {})
            lp = r.get("last_position")
            reg_rows.append((nid, _ts(touched[nid]), r.get("firmware"),
                             json.dumps(lp) if lp else None, r.get("hw_model"), r.get("role"),
                             r.get("fp")))
        try:
            async with self.pool.acquire() as conn:
                async with conn.transaction():
                    if reg_rows:
                        await conn.executemany(UPSERT_REG, reg_rows)
                    if rows:
                        await conn.executemany(UPSERT_ATTR, rows)
                    before, after = await self._status_count(conn, touched)
        except (asyncpg.exceptions.DataError, asyncpg.exceptions.PostgresError,
                ValueError, TypeError, OverflowError):
            # лош ред в партидата: ред по ред, лошите се изхвърлят (като automation._flush)
            before, after = await self._write_rowwise(rows, reg_rows, touched)
        return max(after - before, 0)

    async def _status_count(self, conn, touched: dict) -> tuple[int, int]:
        ids = sorted(touched)
        q = ("SELECT count(*) FROM node_registry WHERE node_id = ANY($1::text[])"
             " AND status <> 'unknown'")
        before = await conn.fetchval(q, ids) if ids else 0
        if ids:
            await conn.execute(UPDATE_STATUS, ids)
        after = await conn.fetchval(q, ids) if ids else 0
        return before, after

    async def _write_rowwise(self, rows: list, reg_rows: list, touched: dict) -> tuple[int, int]:
        bad = 0
        async with self.pool.acquire() as conn:
            for sql, data in ((UPSERT_REG, reg_rows), (UPSERT_ATTR, rows)):
                for r in data:
                    try:
                        async with conn.transaction():
                            await conn.execute(sql, *r)
                    except (asyncpg.exceptions.DataError, asyncpg.exceptions.PostgresError,
                            ValueError, TypeError, OverflowError):
                        bad += 1
            res = await self._status_count(conn, touched)
        if bad:
            self.counters["dropped_bad_rows"] = self.counters.get("dropped_bad_rows", 0) + bad
            log.warning("enrich: изхвърлени %d лоши реда от партида", bad)
        return res

    def _requeue(self, attrs: dict, touched: dict, reg: dict) -> None:
        for k, e in attrs.items():
            cur = self._attrs.get(k)
            if cur is None:
                if len(self._attrs) < 2 * self.max_keys:
                    self._attrs[k] = e
            else:
                cur.seen += e.seen
                cur.first_ts = min(cur.first_ts, e.first_ts)
                if e.ts > cur.ts:
                    cur.ts, cur.obs = e.ts, e.obs
        for n, t in touched.items():
            self._touch(n, t)
        for n, r in reg.items():
            self._reg.setdefault(n, {}).update({k: v for k, v in r.items() if k not in self._reg.get(n, {})})

    # ---- изведена позиция ----
    async def infer_positions(self, hours: int = 24) -> int:
        return await infer_positions(self.pool, hours, enricher=self)

    # ---- жизнен цикъл ----
    def start(self) -> None:
        if self._task is None:
            self._stop.clear()
            self._task = asyncio.create_task(self._loop(), name="enrich-writer")
            self._infer_task = asyncio.create_task(self._infer_loop(), name="enrich-infer")

    async def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=self.flush_interval)
            except asyncio.TimeoutError:
                pass
            self._wake.clear()
            try:
                await self.flush()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("enrich: цикълът")

    async def _infer_loop(self) -> None:
        await asyncio.sleep(30)
        while not self._stop.is_set():
            try:
                self.counters["inferred_positions"] += await self.infer_positions()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("enrich: изведена позиция")
            await asyncio.sleep(INFER_INTERVAL_S)

    async def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        for t in (self._task, self._infer_task):
            if t is not None:
                t.cancel()
                try:
                    await t
                except (asyncio.CancelledError, Exception):
                    pass
        self._task = self._infer_task = None
        await self.flush()

    def stats(self) -> dict:
        return {**self.counters, "pending": len(self._attrs)}


INFER_SQL = (
    "SELECT o.mesh_from, o.gateway_id, max(o.rx_snr) AS snr"
    " FROM packet_obs o"
    " WHERE o.first_ts > now() - make_interval(hours => $1)"
    "   AND o.hop_start > 0 AND o.hop_limit IS NOT NULL AND o.hop_start - o.hop_limit = 0"
    "   AND o.rx_snr IS NOT NULL AND o.bridge_id IS NULL"
    " GROUP BY o.mesh_from, o.gateway_id"
)


async def infer_positions(pool, hours: int = 24, enricher: "NodeEnricher | None" = None) -> int:
    """SNR-претеглен центроид на позициите на гейтовете, чули възела на хоп 0 през
    последните `hours` ч. Само за възли без реална позиция; източник inferred,
    доверие 0.3. Гейтът трябва да има РЕАЛНА позиция (не изведена)."""
    rows = await pool.fetch(INFER_SQL, hours)
    by_node: dict[int, list[tuple[str, float]]] = {}
    for r in rows:
        by_node.setdefault(r["mesh_from"], []).append((r["gateway_id"], float(r["snr"])))
    if not by_node:
        return 0
    node_ids = {n: f"!{n & 0xFFFFFFFF:08x}" for n in by_node}
    gw_ids = sorted({g for v in by_node.values() for g, _ in v})
    regs = await pool.fetch(
        "SELECT node_id, last_position FROM node_registry WHERE node_id = ANY($1::text[])",
        sorted(set(node_ids.values()) | set(gw_ids)))
    pos = {r["node_id"]: (json.loads(r["last_position"]) if isinstance(r["last_position"], str)
                          else r["last_position"]) for r in regs}
    n_done = 0
    now = time.time()
    for n, gws in by_node.items():
        nid = node_ids[n]
        cur = pos.get(nid)
        if cur and cur.get("source") != "inferred":
            continue    # има реална позиция
        pts = []
        for g, snr in gws:
            gp = pos.get(g)
            if gp and gp.get("source") != "inferred" and valid_position(gp.get("lat"), gp.get("lng")):
                pts.append((gp["lat"], gp["lng"], snr))
        c = snr_weighted_centroid(pts)
        if c is None:
            continue
        value = {"lat": round(c[0], 5), "lng": round(c[1], 5), "gateways": len(pts)}
        conf = CONF["inferred"]
        lp = {**value, "source": "inferred", "confidence": conf, "ts": now}
        async with pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute(UPSERT_ATTR, nid, "position", json.dumps(value), "inferred",
                                   conf, None, None, None, "", 1, _ts(now), _ts(now))
                await conn.execute(
                    "UPDATE node_registry SET last_position = $2::jsonb WHERE node_id = $1"
                    " AND (last_position IS NULL OR last_position->>'source' = 'inferred')",
                    nid, json.dumps(lp))
        n_done += 1
    return n_done
