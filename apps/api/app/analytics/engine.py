"""Ф7b: AnalyticsEngine — фонов цикъл (по подразбиране на 60 s, като CriticalEngine)
върху снимката на събирача + няколко леки SQL. Състоянието е в net_anomalies;
рестартът е безопасен (пропуснат цикъл само забавя). Всеки детектор е изолиран
(грешка в единия не спира останалите — урокът от Ф2 с критичните детектори)."""
from __future__ import annotations

import asyncio
import json
import logging
import statistics
import time
from datetime import datetime, timezone

from ..config import settings as app_settings
from . import detectors as D
from .collector import AnalyticsCollector
from ..testnet.catalog import is_test_id

log = logging.getLogger("meshgate.analytics")

BASELINE_TTL_S = 600
SILENT_TTL_S = 120


def bridge_rows_from_minutes(minutes: dict[str, dict[int, int]], names: dict[str, str], now: float) -> list[dict]:
    """Чиста: минутни броячи на моста {bridge: {минута: n}} → редове за detect_bridge_degraded.
    Текущо = 10 мин, завършващи ПРЕДИ последната минута (тя може още да не е записана);
    база = медиана на 10-мин кошове от предходните ≤24 ч (празните кошове в обхвата на
    данните са нули; кошове без трафик не правят история)."""
    m_now = int(now // 60)
    cur_lo, cur_hi = m_now - 11, m_now - 2          # включително — 10 минути
    out = []
    for bid, mins in minutes.items():
        if not mins:
            continue
        cur = sum(n for m, n in mins.items() if cur_lo <= m <= cur_hi)
        hist_hi = cur_lo - 1
        past = {m: n for m, n in mins.items() if m <= hist_hi}
        if not past:
            continue
        first = max(min(past), hist_hi - 1440 + 1)
        slots = max((hist_hi - first) // 10 + 1, 1)
        sums = [0] * slots
        for m, n in past.items():
            if m >= first:
                sums[(hist_hi - m) // 10] += n
        out.append({"bridge_id": bid, "name": names.get(bid), "current": cur,
                    "baseline": statistics.median(sums), "base_buckets": sum(1 for x in sums if x > 0)})
    return out


def rhythm_from_minutes(mins: list[int]) -> float | None:
    """Обичаен интервал (сек) = медианата на паузите между последователните активни минути."""
    if len(mins) < 3:
        return None
    ms = sorted(mins)
    gaps = [(b - a) * 60 for a, b in zip(ms, ms[1:])]
    return float(max(statistics.median(gaps), 60.0))


def live_only(snap: dict) -> dict:
    """Снимката на колектора без тестовата мрежа (!7e57…): живите детектори (наводнение, грешно
    настроен гейт, подправяне, непознат порт) не бива да отварят аномалии — и да пращат истински
    известия — от тестовите пакети. Шумният възел си има отделна проверка (detect_noisy(only_test))."""
    out = dict(snap)
    out["senders"] = {n: a for n, a in (snap.get("senders") or {}).items() if not is_test_id(n)}
    out["gateways"] = {g: a for g, a in (snap.get("gateways") or {}).items() if not is_test_id(g)}
    out["conflicts"] = [c for c in snap.get("conflicts") or []
                        if not is_test_id(c.get("node")) and not any(is_test_id(g) for g in c.get("gateways") or [])]
    ups = []
    for u in snap.get("unknown_ports") or []:
        nodes = [n for n in u.get("nodes") or [] if not is_test_id(n)]
        if u.get("nodes") and not nodes:
            continue
        ups.append(u)
    out["unknown_ports"] = ups
    return out


class AnalyticsEngine:
    def __init__(self, pool, names=None, collector: AnalyticsCollector | None = None):
        self.pool = pool
        self.names = names
        self.collector = collector or AnalyticsCollector()
        self.on_transition = None            # callback(opened, resolved) → AutomationService.on_anomaly
        self.policy = None                   # Е1 т.3: PolicyEngine — презарежда филтрите след авто-спиране
        self._stop = asyncio.Event()
        self._task: asyncio.Task | None = None
        self.cycles = 0
        self.last_run_at: datetime | None = None
        self.last_error: str | None = None
        self.last_duration_s = 0.0
        self.last_counts: dict = {}
        self.detector_errors: dict[str, int] = {}
        self._baseline_cache: dict[str, tuple[float, dict | None]] = {}
        self._silent_cache: tuple[float, list] | None = None

    # ------------------------------------------------------------ настройки ----
    async def thresholds(self) -> dict:
        row = await self.pool.fetchrow("SELECT value FROM settings WHERE key = $1", D.SETTINGS_KEY)
        cfg = None
        if row is not None:
            try:
                cfg = json.loads(row["value"]) if isinstance(row["value"], str) else row["value"]
            except (json.JSONDecodeError, TypeError):
                cfg = None
        return D.thresholds(cfg)

    # ----------------------------------------------------------- SQL входове ----
    async def _baselines(self, nodes: list[str]) -> dict[str, dict | None]:
        now = time.monotonic()
        need = [n for n in nodes if n not in self._baseline_cache or now - self._baseline_cache[n][0] > BASELINE_TTL_S]
        if need:
            ids = []
            for n in need:
                try:
                    ids.append(int(n[1:], 16))
                except ValueError:
                    continue
            rows = await self.pool.fetch(
                "SELECT mesh_from, date_trunc('hour', first_ts) h, count(DISTINCT packet_id)::int c"
                " FROM packet_obs WHERE mesh_from = ANY($1::bigint[])"
                "  AND first_ts >= now() - interval '7 days' AND first_ts < date_trunc('hour', now())"
                "  AND day >= (now() - interval '7 days')::date GROUP BY 1, 2", ids)
            per: dict[str, list[int]] = {}
            for r in rows:
                per.setdefault(f"!{r['mesh_from']:08x}", []).append(r["c"])
            for n in need:
                self._baseline_cache[n] = (now, D.baseline_stats(per.get(n, [])))
            if len(self._baseline_cache) > 5000:
                self._baseline_cache = {k: v for k, v in self._baseline_cache.items() if now - v[0] < BASELINE_TTL_S}
        return {n: self._baseline_cache[n][1] for n in nodes if n in self._baseline_cache}

    async def _pubkey_rows(self, th: dict) -> list[dict]:
        rows = await self.pool.fetch(
            "SELECT node_id, first_pubkey_fp, pubkey_fp, pubkey_changed_at FROM node_registry"
            " WHERE pubkey_changed_at IS NOT NULL AND first_pubkey_fp IS DISTINCT FROM pubkey_fp"
            "   AND pubkey_changed_at > now() - make_interval(hours => $1::int)", int(th["pubkey_hold_h"]))
        return [{"node_id": r["node_id"], "first_fp": r["first_pubkey_fp"], "fp": r["pubkey_fp"],
                 "changed_ts": r["pubkey_changed_at"].timestamp()} for r in rows]

    async def _silent_rows(self) -> list[dict]:
        now = time.monotonic()
        if self._silent_cache and now - self._silent_cache[0] < SILENT_TTL_S:
            return self._silent_cache[1]
        rows = await self.pool.fetch(
            "SELECT o.gateway_id, array_agg(DISTINCT floor(extract(epoch FROM o.first_ts) / 60)::bigint) mins,"
            " extract(epoch FROM max(o.last_ts)) last_ts"
            " FROM packet_obs o JOIN gateways g ON g.gateway_id = o.gateway_id AND g.trust = 'trusted'"
            " WHERE o.bridge_id IS NULL AND o.first_ts >= now() - interval '24 hours'"
            "   AND o.day >= (now() - interval '1 day')::date GROUP BY 1")
        out = [{"gateway_id": r["gateway_id"], "last_ts": float(r["last_ts"]),
                "rhythm_s": rhythm_from_minutes(list(r["mins"])), "active_min": len(r["mins"])} for r in rows
               if not is_test_id(r["gateway_id"])]          # тестовите гейтове мълчат след всяка проверка — не е аномалия
        self._silent_cache = (now, out)
        return out

    async def _bridge_rows(self, now: float) -> list[dict]:
        rows = await self.pool.fetch(
            "SELECT c.bridge_id::text AS bid, floor(extract(epoch FROM c.minute) / 60)::bigint AS m, sum(c.n)::bigint AS n"
            " FROM bridge_counters_1m c JOIN bridge_configs b ON b.id = c.bridge_id"
            " WHERE c.guard = '_total' AND b.enabled AND b.direction IN ('inbound', 'bidirectional')"
            "   AND c.minute >= now() - interval '25 hours' GROUP BY 1, 2")
        mins: dict[str, dict[int, int]] = {}
        for r in rows:
            mins.setdefault(r["bid"], {})[int(r["m"])] = int(r["n"])
        names = {r["id"]: r["name"] for r in await self.pool.fetch(
            "SELECT id::text AS id, name FROM bridge_configs WHERE id = ANY($1::uuid[])", list(mins) or [])} if mins else {}
        return bridge_rows_from_minutes(mins, names, now)

    # --------------------------------------------------------------- цикъл ----
    async def detect(self, th: dict, now: float) -> list[D.Finding]:
        snap = live_only(self.collector.snapshot(int(th["window_s"]), now))   # тестовата мрежа не отваря живи аномалии
        found: list[D.Finding] = []

        async def run(kind: str, coro):
            if kind in th["disabled"]:
                return
            try:
                found.extend(await coro)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.detector_errors[kind] = self.detector_errors.get(kind, 0) + 1
                self.last_error = f"{kind}: {type(exc).__name__}: {exc}"
                log.exception("analytics: детектор %s", kind)

        async def flood():
            cands = [n for n, a in snap["senders"].items() if a["n"] >= th["flood_min_pkts"]]
            base = await self._baselines(cands) if cands else {}
            return D.detect_flood(snap, base, th)

        async def misconfig():
            return D.detect_misconfig_gw(snap, th)

        async def spoof():
            return D.detect_spoof(snap, await self._pubkey_rows(th), th)

        async def silent():
            return D.detect_gateway_silent(await self._silent_rows(), th, now)

        async def bridge():
            return D.detect_bridge_degraded(await self._bridge_rows(now), th)

        async def unknown_port():
            return D.detect_unknown_port(snap, now)

        await run("flood", flood())
        await run("misconfig_gw", misconfig())
        await run("spoof", spoof())
        await run("gateway_silent", silent())
        await run("bridge_degraded", bridge())
        await run("unknown_port", unknown_port())

        async def noisy():
            return D.detect_noisy(self.collector.snapshot(3600, now), self.collector.snapshot(300, now), th)

        await run("noisy_node", noisy())
        return found

    async def _label(self, findings: list[D.Finding]) -> None:
        """Попълва culprit.name и {who} в обяснението."""
        ids = [f.culprit["id"] for f in findings if f.culprit.get("type") in ("node", "gateway")]
        titles: dict[str, str] = {}
        if ids and self.names is not None:
            try:
                titles = {k: (v.get("title") or k) for k, v in (await self.names.many(ids)).items()}
            except Exception:
                titles = {}
        for f in findings:
            cid = f.culprit["id"]
            name = f.culprit.get("name") or titles.get(cid) or cid
            f.culprit["name"] = name
            label = cid if name == cid else f"{name} ({cid})"
            f.explain = f.explain.replace("{who}", label)

    async def run_once(self, force: bool = False) -> dict:
        """force=True (ръчно пускане) пропуска кешовете на SQL входовете."""
        t0 = time.monotonic()
        if force:
            self._silent_cache = None
            self._baseline_cache.clear()
        th = await self.thresholds()
        now = time.time()
        findings = await self.detect(th, now)
        await self._label(findings)
        opened, resolved = await self._apply(findings, th, now)
        if self.on_transition is not None and (opened or resolved):
            try:
                self.on_transition(opened, resolved)
            except Exception:
                log.exception("analytics: on_transition")
        self.last_run_at = datetime.now(timezone.utc)
        self.last_duration_s = time.monotonic() - t0
        self.cycles += 1
        self.last_counts = {k: sum(1 for f in findings if f.kind == k) for k in D.KINDS}
        return {"detected": len(findings), "kinds": self.last_counts, "opened": len(opened),
                "resolved": len(resolved), "duration_s": round(self.last_duration_s, 4)}

    @staticmethod
    def _row(r) -> dict:
        cul = r["culprit"]
        return {"id": r["id"], "kind": r["kind"], "subject": r["subject"], "score": float(r["score"]),
                "explain": r["explain"], "status": r["status"],
                "culprit": json.loads(cul) if isinstance(cul, str) else cul}

    async def _apply(self, findings: list[D.Finding], th: dict, now: float) -> tuple[list[dict], list[dict]]:
        opened: list[dict] = []
        resolved: list[dict] = []
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                act = await conn.fetch(
                    "SELECT id, kind, subject, status, extract(epoch FROM last_ts) AS lt, explain, score, culprit"
                    " FROM net_anomalies WHERE status <> 'resolved' AND kind = ANY($1::text[])", list(D.KINDS))
                active = {(r["kind"], r["subject"]): {"id": r["id"], "status": r["status"]} for r in act}
                last = {(r["kind"], r["subject"]): float(r["lt"]) for r in act}
                manual = {(r["kind"], r["subject"]) for r in await conn.fetch(
                    "SELECT kind, subject FROM net_anomalies WHERE status = 'resolved' AND resolved_by IS NOT NULL"
                    " AND kind = ANY($2::text[]) AND resolved_at > now() - make_interval(secs => $1::float)",
                    float(th["resolve_cooldown_s"]), list(D.KINDS))}
                plan = D.plan_anomalies(active, findings, manual, last, now, th)
                for f in plan["insert"]:
                    rid = await conn.fetchval(
                        "INSERT INTO net_anomalies (kind, subject, score, window_s, details, explain, culprit)"
                        " VALUES ($1,$2,$3,$4,$5::jsonb,$6,$7::jsonb)"
                        " ON CONFLICT (kind, subject) WHERE status <> 'resolved' DO NOTHING RETURNING id",
                        f.kind, f.subject, f.score, f.window_s, json.dumps(f.details, ensure_ascii=False, default=str),
                        f.explain, json.dumps(f.culprit, ensure_ascii=False))
                    if rid is not None:
                        opened.append({"id": rid, "kind": f.kind, "subject": f.subject, "score": f.score,
                                       "explain": f.explain, "culprit": f.culprit, "status": "open"})
                for rid, f in plan["update"]:
                    await conn.execute(
                        "UPDATE net_anomalies SET score = $2, window_s = $3,"
                        " details = $4::jsonb || jsonb_strip_nulls(jsonb_build_object('filter_id', details->'filter_id')),"   # Е1 т.3: връзката към авто-филтъра остава
                        " explain = $5,"
                        " culprit = $6::jsonb, last_ts = now() WHERE id = $1",
                        rid, f.score, f.window_s, json.dumps(f.details, ensure_ascii=False, default=str),
                        f.explain, json.dumps(f.culprit, ensure_ascii=False))
                if plan["resolve"]:
                    rows = await conn.fetch(
                        "UPDATE net_anomalies SET status = 'resolved', resolved_at = now(), resolved_by = NULL"
                        " WHERE id = ANY($1::bigint[]) AND status <> 'resolved'"
                        " RETURNING id, kind, subject, score, explain, status, culprit", plan["resolve"])
                    resolved = [self._row(r) for r in rows]
        return opened, resolved

    def emit(self, opened: list[dict], resolved: list[dict]) -> None:
        """За ръчно затваряне през API: същото известяване като при авто-затваряне."""
        if self.on_transition is not None and (opened or resolved):
            try:
                self.on_transition(opened, resolved)
            except Exception:
                log.exception("analytics: emit")

    # ---------------------------------------------------------------- живот ----
    def start(self) -> None:
        tick = float(getattr(app_settings(), "analytics_tick_s", 60) or 60)
        self._task = asyncio.create_task(self._loop(tick), name="analytics")

    async def _loop(self, tick: float) -> None:
        await asyncio.sleep(min(tick, 5.0))
        while not self._stop.is_set():
            try:
                await self.run_once()
                self.last_error = None if not self.detector_errors else self.last_error
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.last_error = f"{type(exc).__name__}: {exc}"
                log.exception("analytics: цикъл")
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=tick)
            except asyncio.TimeoutError:
                pass

    async def stop(self) -> None:
        self._stop.set()
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass
