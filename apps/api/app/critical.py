"""Т7 „Критични събития" (docs/16 Етап 3): детектори + фонов evaluator.

Платформата вече брои мъртви букви и провалени известия (лентата на
аномалиите); това е агрегаторът „критично СЕГА" — събития с живот:
open → acked | silenced(до timestamp) → resolved (self-resolve при
изчезнало условие; връщане на условието = нов епизод, occurrences+1).

Детекторите са чисти функции върху редове (unit тестове без БД);
клеъният към данните е CriticalEngine.run_once — тестваем и през
интеграционните тестове (tick през env CRITICAL_TICK_S).
"""
from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Sequence

from .config import settings as app_settings
from .testnet.catalog import is_test_id

log = logging.getLogger("meshgate.critical")

# прагове по подразбиране; реалните идват от settings ключ 'critical'
DEFAULTS = {"battery_pct": 20, "deadletter_24h": 3, "silence_hours": 12}
# Мълчанието е критично, докато има кого да чакаме. Минувач (чут общо под денонощие) никога не е бил „редовен“, а
# възел, мълчал над седмица, си е отишъл — иначе всеки чужд възел, чут веднъж, стои завинаги в алармите
# (23.12.2026: 1044 отворени „мълчания“, 2000 заявки на всеки 30 s).
SILENCE_MIN_SPAN_H = 24.0
SILENCE_GONE_H = 7 * 24.0
REFRESH_S = 300                 # отворено събитие без промяна се опреснява на толкова секунди, не на всеки цикъл

SETTINGS_KEY = "critical"


def thresholds(cfg: dict | None) -> dict:
    """Слей настройките от БД с defaults — боклучивите стойности падат."""
    import math
    out = dict(DEFAULTS)
    if isinstance(cfg, dict):
        for k in DEFAULTS:
            try:
                v = cfg.get(k)
                if v is None:
                    continue
                fv = float(v)
                if math.isfinite(fv) and fv >= 0:
                    out[k] = fv
            except (TypeError, ValueError):
                continue  # боклучива стойност → default (defensive, правило №4)
    return out


# ============================================================================
# Детектори — чисти функции
# ============================================================================

@dataclass(frozen=True)
class Detected:
    event_key: str
    kind: str                      # battery | deadletter | silence | geofence | system
    severity: str = "critical"
    payload: dict = field(default_factory=dict)


def detect_battery(rows: Sequence[Any], threshold_pct: float) -> list[Detected]:
    """rows: най-скорошна батерия на възел от events (node, bat, ts).
    Прагът е включващ: равен на прага = критично („под 20%" → <= 20)."""
    out: list[Detected] = []
    for r in rows:
        node, bat = r.get("node"), r.get("bat")
        if not node or bat is None:
            continue
        try:
            if float(bat) <= threshold_pct:
                out.append(Detected(
                    event_key=f"battery:{node}",
                    kind="battery",
                    payload={
                        "node": node,
                        "battery": float(bat),
                        "links": [{"page": "map", "label": "карта"},
                                  {"page": "packets", "params": {"node": node},
                                   "label": "пакети"}],
                    },
                ))
        except (TypeError, ValueError):
            continue
    return out


def detect_system(checks: Sequence[Any]) -> list[Detected]:
    """№2: проверки на здравето на Гейта (selfhealth.evaluate) → събития system:<проверка>."""
    out: list[Detected] = []
    for c in checks:
        if c.get("status") in ("warn", "crit"):
            out.append(Detected(
                event_key=f"system:{c['check']}", kind="system",
                severity="critical" if c["status"] == "crit" else "important",
                payload={"check": c["check"], "value": c.get("value"), "detail": c.get("detail", ""),
                         "links": [{"page": "admin", "params": {"tab": "system"}, "label": "здраве"}]}))
    return out


def detect_deadletter(rows: Sequence[Any], threshold: float) -> list[Detected]:
    """rows: (rule, cnt) от packets тема deadletter/% за 24 ч."""
    out: list[Detected] = []
    for r in rows:
        rule, cnt = r.get("rule"), r.get("cnt")
        if not rule or cnt is None:
            continue
        if int(cnt) >= threshold:
            out.append(Detected(
                event_key=f"deadletter:{rule}",
                kind="deadletter",
                payload={
                    "rule": rule,
                    "deadletter_24h": int(cnt),
                    "links": [{"page": "packets", "params": {"topic": "deadletter/"},
                               "label": "мъртви букви"}],
                },
            ))
    return out


def detect_silence(rows: Sequence[Any], threshold_hours: float,
                   now: datetime | None = None) -> list[Detected]:
    """rows: meshtastic възли (node, last_seen, first_seen, muted, blocked).
    Мълчание = last_seen по-стар от прага; новите възли (по-млади от
    прага) не алармират — урокът от Т18 „канаря": без история няма ритъм."""
    now = now or datetime.now(timezone.utc)
    limit = now - timedelta(hours=threshold_hours)
    out: list[Detected] = []
    for r in rows:
        node = r.get("node")
        last_seen, first_seen = r.get("last_seen"), r.get("first_seen")
        if not node or last_seen is None or first_seen is None:
            continue
        if r.get("muted") or r.get("blocked"):
            continue  # заглушен възел мълчи по желание — не е инцидент
        if first_seen > limit:
            continue  # нов възел — още няма очакван ритъм
        if last_seen < limit:
            silent_h = (now - last_seen).total_seconds() / 3600.0
            out.append(Detected(
                event_key=f"silence:{node}",
                kind="silence",
                severity="important",
                payload={
                    "node": node,
                    "silent_hours": round(silent_h, 1),
                    "last_seen": last_seen.isoformat(),
                    "links": [{"page": "devices", "label": "устройства"},
                              {"page": "map", "label": "карта"}],
                },
            ))
    return out


def canary_threshold_hours(p95_seconds: float | None,
                           base_hours: float) -> float | None:
    """Т18 Канаря: научен ритъм — праг = max(базата, 2.5×p95 интервал).
    None (няма достатъчно история) → само базата; рядко пишещ възел не
    алармира рано (урокът от спеката: „нов възел не алармира")."""
    if p95_seconds is None or p95_seconds <= 0:
        return base_hours
    return max(base_hours, round((p95_seconds * 2.5) / 3600.0, 1))


# ============================================================================
# Преходи на състоянието — чиста функция (unit тествана)
# ============================================================================

def silence_gone(first_seen, last_seen, now, thr_h: float = 0.0) -> bool:
    """Няма кого да чакаме: минувач или отдавна изчезнал (прагът, зададен от оператора, винаги е с предимство)."""
    span_h = (last_seen - first_seen).total_seconds() / 3600.0
    silent_h = (now - last_seen).total_seconds() / 3600.0
    return span_h < SILENCE_MIN_SPAN_H or silent_h > max(SILENCE_GONE_H, thr_h * 2)


def detect_silence_canary(rows: Sequence[Any], base_hours: float,
                          rhythms: dict[str, float],
                          now: datetime | None = None) -> list[Detected]:
    """Канаря-версия на detect_silence: прагът е max(базата, 2.5×p95
    ритъм) per възел; ритъмът влиза в payload („научен ритъм: X мин")."""
    from datetime import datetime, timedelta, timezone
    now = now or datetime.now(timezone.utc)
    out: list[Detected] = []
    for r in rows:
        node = r.get("node")
        last_seen, first_seen = r.get("last_seen"), r.get("first_seen")
        if not node or last_seen is None or first_seen is None:
            continue
        if r.get("muted") or r.get("blocked"):
            continue
        thr_h = canary_threshold_hours(rhythms.get(node), base_hours)
        if first_seen > now - timedelta(hours=thr_h):
            continue
        if last_seen < now - timedelta(hours=thr_h) and not silence_gone(first_seen, last_seen, now, thr_h):
            silent_h = (now - last_seen).total_seconds() / 3600.0
            payload = {
                "node": node,
                "silent_hours": round(silent_h, 1),
                "last_seen": last_seen.isoformat(),
                "links": [{"page": "devices", "label": "устройства"},
                          {"page": "map", "label": "карта"}],
            }
            p95 = rhythms.get(node)
            if p95:
                payload["rhythm_p95_min"] = round(p95 / 60.0, 1)
            out.append(Detected(
                event_key=f"silence:{node}",
                kind="silence",
                severity="important",
                payload=payload,
            ))
    return out


def plan_transitions(existing: Sequence[dict], detected_keys: set[str],
                     now: datetime) -> dict[str, list[dict]]:
    """Решава upsert/resolve стъпките за един цикъл.

    existing: редове от critical_events (event_key, status, silenced_until).
    Връща {'upsert': [...], 'resolve': [...]} — водещият ги прилага в
    една транзакция. Логика:
    • отсъстващ ключ + open/acked/silenced условие изчезнало → resolved
    • silence изтекъл + условие още налице → open (пак буди оператора)
    • resolved + условие върнало се → reopen (occurrences+1)
    """
    by_key = {r["event_key"]: r for r in existing}
    upsert: list[dict] = []
    resolve: list[dict] = []
    for key in detected_keys:
        row = by_key.get(key)
        if row is None:
            continue  # новите се вмъкват от run_once директно
        if row.get("status") == "resolved":
            upsert.append({"event_key": key, "action": "reopen"})
        elif row.get("status") == "silenced":
            until = row.get("silenced_until")
            if until is not None and until <= now:
                upsert.append({"event_key": key, "action": "wake"})  # изтекъл silence
            else:
                upsert.append({"event_key": key, "action": "refresh"})
        else:
            upsert.append({"event_key": key, "action": "refresh"})
    for r in existing:
        key, status = r["event_key"], r.get("status")
        if status == "resolved" or key in detected_keys:
            continue
        resolve.append({"event_key": key})  # условието изчезнало → resolved
    return {"upsert": upsert, "resolve": resolve}


# ============================================================================
# Engine — фонов работник по шаблона на NotificationEngine
# ============================================================================

def haversine_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Т35: разстояние в метри (haversine; достатъчно за км-радиуси)."""
    import math
    r = 6_371_000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def detect_geofence(rows: Sequence[Any], zones: list[dict], open_keys: Any = ()) -> list[Detected]:
    """Т35: „възел напусна зоната" — последната позиция ИЗВЪН радиуса И
    предходна позиция ВЪТРЕ (преход вътре→извън). Зона с node="*" важи за
    всички. Един event на (зона, възел). rows: [{node, ts, lat, lng}]
    подредени DESC по ts (първите 2 на възел са преходът).
    open_keys: вече отворените аларми — стоят, докато възелът е ОТВЪН (втората
    позиция извън зоната не значи „върна се“)."""
    by_node: dict[str, list[dict]] = {}
    for r in rows:
        by_node.setdefault(r["node"], []).append(r)
    out: list[Detected] = []
    seen: set[tuple[str, str]] = set()
    for z in zones or []:
        try:
            zlat, zlng = float(z["lat"]), float(z["lng"])
            radius = float(z["radius_m"])
            if radius <= 0:
                continue
        except (KeyError, TypeError, ValueError):
            continue
        zname = str(z.get("name") or "зона")
        scope = str(z.get("node") or "*").lower()
        for node, positions in by_node.items():
            if scope != "*" and scope != node:
                continue
            key = f"geofence:{zname}:{node}"
            is_open = key in open_keys
            if len(positions) < 2 and not is_open:
                continue  # няма преход вътре→извън
            if (zname, node) in seen:
                continue
            last, prev = positions[0], positions[min(1, len(positions) - 1)]
            d_last = haversine_m(last["lat"], last["lng"], zlat, zlng)
            d_prev = haversine_m(prev["lat"], prev["lng"], zlat, zlng)
            if d_last > radius and (d_prev <= radius or is_open):
                seen.add((zname, node))
                out.append(Detected(
                    event_key=key,
                    kind="geofence",
                    severity="important",
                    payload={
                        "node": node, "zone": zname,
                        "distance_m": round(d_last),
                        "radius_m": round(radius),
                    }))
    return out


class CriticalEngine:
    """Префеизчислява критичните събития на всеки tick и materialализира
    състоянието в critical_events. Рестарт-безопасен: състоянието е
    изцяло в БД; пропуснат цикъл само забавя с ≤tick."""

    def __init__(self, pool):
        self.pool = pool
        self._stop = asyncio.Event()
        self._task: asyncio.Task | None = None
        self.last_run_at: datetime | None = None
        self.last_error: str | None = None
        self.cycles = 0
        # Ф11: callback(opened, resolved) → AutomationService.on_critical
        self.on_transition = None
        # №2: async () -> list[проверки]; задава се от main (None = без self-health)
        self.health_fn = None

    # ---- настройки -------------------------------------------------------
    async def _thresholds(self) -> dict:
        row = await self.pool.fetchrow(
            "SELECT value FROM settings WHERE key = $1", SETTINGS_KEY)
        cfg = None
        if row is not None:
            try:
                cfg = json.loads(row["value"]) if isinstance(row["value"], str) \
                    else row["value"]
            except (json.JSONDecodeError, TypeError):
                cfg = None
        return thresholds(cfg)

    # ---- данни за детекторите ---------------------------------------------
    async def _watched(self) -> set[str]:
        """Аларма се вдига само за наблюдаваните: мои, предпочитани и от MeshControl (решение на собственика 26.12.2026).
        Чуждите възли се виждат със състоянието си във „Възли“ и „Карта“, но не звънят."""
        from .monitoring import watched_ids
        return {x for x in await watched_ids(self.pool) if not is_test_id(x)}

    async def _battery_rows(self) -> list[dict]:
        rows = await self.pool.fetch(
            "SELECT DISTINCT ON (e.payload->'decoded'->>'node')"
            " (e.payload->'decoded'->>'node') AS node,"
            " (e.payload->'decoded'->>'battery')::numeric AS bat"
            " FROM events e"
            " WHERE e.ts > now() - interval '24 hours'"
            # само число: {"battery":"85%"} от произволен MQTT клиент гърмеше
            # ::numeric и спираше ВСИЧКИ детектори (QA-B02)
            "   AND e.payload->'decoded'->>'battery' ~ '^-?[0-9]+([.][0-9]+)?$'"
            " ORDER BY node, e.ts DESC")
        w = await self._watched()
        return [dict(r) for r in rows if (r["node"] or "").lower() in w]

    async def _deadletter_rows(self) -> list[dict]:
        rows = await self.pool.fetch(
            "SELECT split_part(topic, '/', 2) AS rule, count(*) AS cnt"
            " FROM packets WHERE topic LIKE 'deadletter/%'"
            "   AND ts > now() - interval '24 hours'"
            " GROUP BY 1")
        return [dict(r) for r in rows]

    async def _silence_rows(self) -> list[dict]:
        rows = await self.pool.fetch(
            "SELECT external_id AS node, last_seen_at AS last_seen,"
            " first_seen_at AS first_seen, muted, blocked"
            " FROM devices WHERE protocol = 'meshtastic'"
            "   AND external_id LIKE '!%'")
        # тестовите възли (!7e57…) мълчат между проверките — не е критично събитие и не буди оператора
        w = await self._watched()
        return [dict(r) for r in rows if (r["node"] or "").lower() in w]

    async def _rhythms(self, nodes: list[str]) -> dict[str, float]:
        """p95 на интервалите (сек) за възлите-кандидати, 7 д история;
        възли с <20 АКТИВНИ ЧАСА нямат ритъм (None).
        Pulse-моделът (урокът от миграция 009): стъпка 1 групира по
        (тема, час) върху частичния индекс — НЕ сканира милиони events."""
        if not nodes:
            return {}
        rows = await self.pool.fetch(
            "WITH per AS ("
            " SELECT from_node, CASE WHEN from_node IS NULL THEN topic END AS topic,"
            "  date_trunc('hour', ts) AS h FROM packets"
            " WHERE topic LIKE 'msh/%' AND ts > now() - interval '7 days'"
            " GROUP BY 1, 2, 3"
            "), n AS ("
            " SELECT lower(coalesce(from_node, (regexp_match(topic, '(![0-9a-fA-F]+)$'))[1])) AS node, h"
            " FROM per WHERE coalesce(from_node, (regexp_match(topic, '(![0-9a-fA-F]+)$'))[1]) IS NOT NULL"
            "), f AS ("
            " SELECT node, h, lag(h) OVER (PARTITION BY node ORDER BY h) AS prev"
            " FROM n WHERE node = ANY($1::text[]))"
            " SELECT node, count(*) AS n,"
            "  percentile_cont(0.95) WITHIN GROUP"
            "   (ORDER BY extract(epoch FROM h - prev)) AS p95"
            " FROM f WHERE prev IS NOT NULL GROUP BY node HAVING count(*) >= 20",
            nodes)
        return {r["node"]: float(r["p95"]) for r in rows if r["p95"] is not None}

    async def _geofence_rows(self, hours: int = 48) -> list[dict]:
        """Последните 2 позиции на всеки възел с числова позиция — входът на
        detect_geofence (прехода вътре→извън в прозореца)."""
        rows = await self.pool.fetch(
            "SELECT node, ts, lat, lng FROM ("
            " SELECT lower(d.external_id) AS node, e.ts,"
            "  (e.payload->'decoded'->>'lat')::numeric AS lat,"
            "  (e.payload->'decoded'->>'lng')::numeric AS lng,"
            "  row_number() OVER (PARTITION BY lower(d.external_id) ORDER BY e.ts DESC) AS rn"
            " FROM events e JOIN devices d ON d.id = e.device_id"
            " WHERE e.ts > now() - make_interval(hours => $1)"
            "   AND e.payload->'decoded'->>'lat' ~ '^-?[0-9]+([.][0-9]+)?$'"
            "   AND e.payload->'decoded'->>'lng' ~ '^-?[0-9]+([.][0-9]+)?$'"
            ") t WHERE rn <= 2 ORDER BY node, ts DESC", hours)
        return [
            {"node": r["node"], "ts": r["ts"],
             "lat": float(r["lat"]), "lng": float(r["lng"])}
            for r in rows if not is_test_id(r["node"])          # тестовата мрежа не буди оператора
        ]

    async def _health_checks(self) -> list[dict]:
        if self.health_fn is None:
            return []
        try:
            return await self.health_fn()
        except Exception:
            log.exception("critical: self-health")
            return []

    # ---- един цикъл (тестваем вход) ---------------------------------------
    async def run_once(self) -> dict:
        cfg = await self._thresholds()
        # Т18 канаря: за мълчаливите над базовия праг — научи собствения
        # ритъм (p95 на интервалите, 7 д) и алармирай САМО над 2.5×ритъм
        from datetime import datetime as _dt, timedelta as _td, timezone as _tz
        silence_rows = await self._silence_rows()
        now_ = _dt.now(_tz.utc)
        base_lim = now_ - _td(hours=cfg["silence_hours"])
        cand = sorted({r.get("node") for r in silence_rows
                       if r.get("last_seen") is not None
                       and r.get("first_seen") is not None
                       and r.get("last_seen") < base_lim
                       and not r.get("muted") and not r.get("blocked")})
        if not hasattr(self, "_rhythms_at") or (now_ - self._rhythms_at).total_seconds() > 600:
            self._rhythm_cache = await self._rhythms(cand)
            self._rhythm_known = set(cand)
            self._rhythms_at = now_
        elif not self._rhythm_known.issuperset(cand):
            # току-що мина прага: ритъмът му се учи веднага, иначе рядко говорещ възел звъни фалшиво
            new = [n for n in cand if n not in self._rhythm_known]
            self._rhythm_cache.update(await self._rhythms(new))
            self._rhythm_known.update(new)
        rhythms = self._rhythm_cache
        # Т35: зони от settings 'geofence' (празни/боклучиви — без детекция);
        # evaluator-ът чете settings на всеки цикъл → живо без рестарт
        gz_row = await self.pool.fetchrow("SELECT value FROM settings WHERE key='geofence'")
        zones: list[dict] = []
        if gz_row is not None:
            try:
                zones = json.loads(gz_row["value"]) if isinstance(gz_row["value"], str) else gz_row["value"]
            except (json.JSONDecodeError, TypeError):
                zones = []
        gf_rows = await self._geofence_rows() if zones else []
        gf_open = {r["event_key"] for r in await self.pool.fetch(
            "SELECT event_key FROM critical_events WHERE kind = 'geofence' AND status <> 'resolved'")} if zones else set()
        detected = (
            detect_battery(await self._battery_rows(), cfg["battery_pct"])
            + detect_deadletter(await self._deadletter_rows(), cfg["deadletter_24h"])
            + detect_silence_canary(silence_rows, cfg["silence_hours"], rhythms)
            + detect_geofence(gf_rows, zones, gf_open)
            + detect_system(await self._health_checks())
        )
        detected_keys = {d.event_key for d in detected}
        now = datetime.now(timezone.utc)

        opened: list[dict] = []
        resolved_items: list[dict] = []
        by_key = {d.event_key: d for d in detected}

        def _item(key: str, d=None) -> dict:
            kind = d.kind if d else key.split(":", 1)[0]
            return {"key": key, "kind": kind, "severity": d.severity if d else "critical",
                    "payload": d.payload if d else {}}

        async with self.pool.acquire() as conn:
            async with conn.transaction():
                existing = [
                    dict(r) for r in await conn.fetch(
                        "SELECT event_key, status, silenced_until"
                        " FROM critical_events WHERE status <> 'resolved'")
                ]
                resolved_rows = [
                    dict(r) for r in await conn.fetch(
                        "SELECT event_key, status, silenced_until"
                        " FROM critical_events WHERE status = 'resolved'"
                        "   AND event_key = ANY($1::text[])",
                    list(detected_keys) or ["-"],
                )]
                plan = plan_transitions(existing + resolved_rows, detected_keys, now)

                # на партида: нов → insert; стар (вкл. resolved) → payload/last_seen, но само при промяна или на
                # REFRESH_S; статусът се мени от plan стъпките (reopen/wake) подолу
                keys = [d.event_key for d in detected]
                payloads = [json.dumps(d.payload, ensure_ascii=False) for d in detected]
                if detected:
                    new = await conn.fetch(
                        "INSERT INTO critical_events (event_key, kind, severity, payload, status, first_seen_at, last_seen_at)"
                        " SELECT k, n, v, p::jsonb, 'open', $5, $5"
                        " FROM unnest($1::text[], $2::text[], $3::text[], $4::text[]) AS x(k, n, v, p)"
                        " ON CONFLICT (event_key) DO NOTHING RETURNING event_key",
                        keys, [d.kind for d in detected], [d.severity for d in detected], payloads, now)
                    fresh = {r["event_key"] for r in new}
                    opened += [_item(d.event_key, d) for d in detected if d.event_key in fresh]
                    await conn.execute(
                        "UPDATE critical_events c SET payload = x.p::jsonb, last_seen_at = $3::timestamptz,"
                        " updated_at = $3::timestamptz"
                        " FROM unnest($1::text[], $2::text[]) AS x(k, p) WHERE c.event_key = x.k"
                        " AND (c.last_seen_at < $3::timestamptz - make_interval(secs => $4::float) OR c.status = 'resolved'"
                        "      OR c.payload - 'silent_hours' IS DISTINCT FROM x.p::jsonb - 'silent_hours')",
                        keys, payloads, now, REFRESH_S)

                for step in plan["upsert"]:
                    key = step["event_key"]
                    if step["action"] in ("reopen", "wake"):
                        opened.append(_item(key, by_key.get(key)))
                    if step["action"] == "reopen":
                        await conn.execute(
                            "UPDATE critical_events SET status='open', resolved_at=NULL,"
                            " acked_by=NULL, acked_at=NULL, silenced_until=NULL,"
                            " occurrences = occurrences + 1, last_seen_at=$2,"
                            " updated_at=$2 WHERE event_key=$1", key, now)
                    elif step["action"] == "wake":
                        await conn.execute(
                            "UPDATE critical_events SET status='open',"
                            " silenced_until=NULL, last_seen_at=$2, updated_at=$2"
                            " WHERE event_key=$1", key, now)
                    # refresh: вече направен горе с payload/last_seen

                gone = {f"silence:{r['node']}" for r in silence_rows
                        if r.get("node") and r.get("last_seen") is not None and r.get("first_seen") is not None
                        and r["last_seen"] < base_lim and silence_gone(r["first_seen"], r["last_seen"], now)}
                done = [step["event_key"] for step in plan["resolve"]]
                # „отиде си“ не е „пак се чува“ — затваря се без известие
                # както и „вече не го наблюдавам“: затваря се тихо
                w = await self._watched() if any(k.startswith(("battery:", "silence:")) for k in done) else set()
                resolved_items += [_item(k) for k in done if k not in gone
                                   and not (k.startswith(("battery:", "silence:")) and k.split(":", 1)[1].lower() not in w)]
                if done:
                    await conn.execute(
                        "UPDATE critical_events SET status='resolved', resolved_at=$2, updated_at=$2"
                        " WHERE event_key = ANY($1::text[]) AND status <> 'resolved'", done, now)

        if self.on_transition is not None and (opened or resolved_items):
            try:
                self.on_transition(opened, resolved_items)
            except Exception:
                log.exception("critical: on_transition")
        self.last_run_at = now
        self.last_error = None
        self.cycles += 1
        return {"detected": len(detected), "kinds": {
            k: sum(1 for d in detected if d.kind == k)
            for k in ("battery", "deadletter", "silence", "geofence", "system")}}

    # ---- живот ------------------------------------------------------------
    def start(self) -> None:
        tick = float(getattr(app_settings(), "critical_tick_s", 30) or 30)
        self._task = asyncio.create_task(self._loop(tick), name="critical")

    async def _loop(self, tick: float) -> None:
        while not self._stop.is_set():
            try:
                await self.run_once()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # worker никога не умира тихо завинаги
                self.last_error = f"{type(exc).__name__}: {exc}"
                log.warning("critical: цикълът гръмна (%s)", self.last_error)
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=tick)
            except asyncio.TimeoutError:
                pass

    async def stop(self) -> None:
        self._stop.set()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
