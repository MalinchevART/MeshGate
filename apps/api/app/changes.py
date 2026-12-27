"""№12: „Преди/след“ при промяна — сравнение 1 ч преди / 1 ч след маркер от change_marks.
Показатели (мрежата, или само през моста при kind=bridge|guard със съществуващ мост):
  packets — различни пакети (подател × id), по най-ранното ухо;  unique — пакети, чути през един гейт;
  dups    — сума (copies − 1) на ушите;  stopped — спрени от самата промяна: deny на филтъра /
  block на защитите на моста / deny на зоните (от броячите по минута).
Ако „след“ още не е цял час, процентът е по скорост на минута (partial = true, after_minutes < 60)."""
from __future__ import annotations

import datetime as dt
import json
import time

HOUR = dt.timedelta(hours=1)
KINDS = ("filter", "guard", "bridge", "zone")
_cache: dict[tuple, tuple[float, dict]] = {}


def pct_change(before: float, after: float, before_min: float, after_min: float) -> float | None:
    """Промяна в % на скоростта (на минута) „след“ спрямо „преди“; None, ако преди няма данни."""
    if before <= 0 or before_min <= 0 or after_min <= 0:
        return None
    return round(((after / after_min) / (before / before_min) - 1.0) * 100.0, 1)


def windows(ts: dt.datetime, now: dt.datetime) -> tuple[tuple, tuple, float, float]:
    before = (ts - HOUR, ts)
    end = min(ts + HOUR, now)
    after = (ts, max(end, ts))
    return before, after, 60.0, round((after[1] - after[0]).total_seconds() / 60.0, 1)


async def _obs(pool, start, end, bridge: str | None) -> dict:
    row = await pool.fetchrow(
        "WITH pkt AS ("
        " SELECT mesh_from, packet_id, count(DISTINCT gateway_id) AS gws, sum(copies - 1) AS dups"
        "   FROM packet_obs"
        "  WHERE day >= (($1::timestamptz) AT TIME ZONE 'UTC')::date AND first_ts >= $1 AND first_ts < $2"
        "    AND ($3::uuid IS NULL OR bridge_id = $3::uuid)"
        "  GROUP BY mesh_from, packet_id)"
        " SELECT count(*)::int AS packets, count(*) FILTER (WHERE gws = 1)::int AS uniq,"
        "        coalesce(sum(dups), 0)::int AS dups FROM pkt", start, end, bridge)
    return {"packets": row["packets"], "unique": row["uniq"], "dups": row["dups"]}


async def _stopped(pool, mark: dict, start, end) -> int:
    kind, subj = mark["kind"], mark.get("subject")
    if kind == "filter" and subj:
        sql, args = ("SELECT coalesce(sum(n),0) FROM filter_counters_1m WHERE rule_id = $3::uuid AND verdict = 'deny'"
                     " AND minute >= $1 AND minute < $2", (start, end, subj))
    elif kind in ("guard", "bridge") and subj:
        sql, args = ("SELECT coalesce(sum(n),0) FROM bridge_counters_1m WHERE bridge_id = $3::uuid AND verdict = 'block'"
                     " AND minute >= $1 AND minute < $2", (start, end, subj))
    elif kind == "zone":
        sql, args = ("SELECT coalesce(sum(n),0) FROM zone_counters_1m WHERE verdict = 'deny'"
                     " AND minute >= $1 AND minute < $2", (start, end))
    else:
        sql, args = ("SELECT coalesce(sum(n),0) FROM bridge_counters_1m WHERE verdict = 'block'"
                     " AND minute >= $1 AND minute < $2", (start, end))
    return int(await pool.fetchval(sql, *args))


async def effect(pool, mark: dict, now: dt.datetime | None = None) -> dict:
    """mark: ред на change_marks като dict. → {before, after, change{…%}, partial, …}"""
    now = now or dt.datetime.now(dt.timezone.utc)
    ts = mark["ts"]
    key = (mark["id"],)
    hit = _cache.get(key)
    if hit and hit[0] > time.monotonic():
        return hit[1]
    b, a, bm, am = windows(ts, now)
    bridge = mark.get("subject") if mark["kind"] in ("guard", "bridge") else None
    before = await _obs(pool, b[0], b[1], bridge)
    after = await _obs(pool, a[0], a[1], bridge) if am > 0 else {"packets": 0, "unique": 0, "dups": 0}
    before["stopped"] = await _stopped(pool, mark, b[0], b[1])
    after["stopped"] = await _stopped(pool, mark, a[0], a[1]) if am > 0 else 0
    change = {k: pct_change(before[k], after[k], bm, am) for k in ("packets", "unique", "dups")}
    change["stopped"] = pct_change(before["stopped"], after["stopped"], bm, am)
    out = {"mark_id": mark["id"], "ts": ts.isoformat(), "before": before, "after": after, "change": change,
           "before_minutes": bm, "after_minutes": am, "partial": am < 60.0, "waiting": am <= 0,
           "scope": "bridge" if bridge else "network"}
    _cache[key] = (time.monotonic() + (60 if out["partial"] else 3600), out)
    if len(_cache) > 500:
        _cache.clear()
    return out


def mark_out(r) -> dict:
    det = r["details"]
    if isinstance(det, str):
        try:
            det = json.loads(det)
        except ValueError:
            det = {}
    return {"id": r["id"], "ts": r["ts"].isoformat(), "kind": r["kind"], "action": r["action"],
            "subject": r["subject"], "name": r["name"], "username": r["username"],
            "detail": {k: v for k, v in (det if isinstance(det, dict) else {}).items()
                       if k in ("mode", "guard", "ttl_hours")}}


async def marks_between(pool, start: dt.datetime, limit: int = 400) -> list[dict]:
    rows = await pool.fetch(
        "SELECT id, ts, kind, action, subject, name, username, details FROM change_marks"
        " WHERE ts >= $1 ORDER BY ts DESC LIMIT $2", start, limit)
    return [mark_out(r) for r in reversed(rows)]
