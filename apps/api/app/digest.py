"""„Докато те нямаше“: какво важно е станало, откакто човекът за последно е бил в програмата.

Само четене и само вече записани неща: прекъсвания на bridges, аномалии (шумен, оглушал, зле настроен …), нови гейтове,
аларми, предложения и колко време самият MeshGate не е приемал. Пропуснатото над седмица назад не се събира."""
from __future__ import annotations

import datetime as dt
import json

from .bridge.history import outages
from .testnet.catalog import is_test_id

AWAY_S = 24 * 3600                 # толкова отсъствие отваря прозореца
MAX_BACK = dt.timedelta(days=7)
MIN_DOWN_S = 600                   # мигване при рестарт не е новина
TOP = 5
NOISY = ("noisy_node", "flood")


def window(away_from: dt.datetime | None, now: dt.datetime) -> tuple[dt.datetime, bool]:
    """→ (откога, отрязано ли е до седмица). Без отсъствие — последното денонощие."""
    if away_from is None:
        return now - dt.timedelta(hours=24), False
    return (now - MAX_BACK, True) if now - away_from > MAX_BACK else (away_from, False)


def bridge_downs(events: dict[str, list[tuple]], since: dt.datetime, now: dt.datetime) -> list[dict]:
    """Прекъсванията по bridge след `since`: общо секунди, брой, още ли е долу. Кратките се пропускат."""
    out = []
    for bid, ev in events.items():
        sec, n, now_down, last = 0.0, 0, False, None
        for o in outages(ev):
            a, z = dt.datetime.fromisoformat(o["from"]), dt.datetime.fromisoformat(o["to"]) if o["to"] else None
            s = ((z or now) - max(a, since)).total_seconds()
            if s < MIN_DOWN_S:
                continue
            sec, n, now_down = sec + s, n + 1, now_down or z is None
            last = max(last, a) if last else a
        if n:
            out.append({"id": bid, "seconds": round(sec), "times": n, "down": now_down, "last": last.isoformat()})
    return sorted(out, key=lambda x: (not x["down"], -x["seconds"]))


def _js(v):
    return json.loads(v) if isinstance(v, str) else v


async def build(pool, state, away_from: dt.datetime | None, now: dt.datetime | None = None) -> dict:
    now = now or dt.datetime.now(dt.timezone.utc)
    since, cut = window(away_from, now)
    span = now - since
    ev: dict[str, list] = {}
    names = {}
    # събитията малко преди периода казват дали bridge вече е бил долу в началото му
    for r in await pool.fetch("SELECT e.bridge_id::text AS id, b.name, e.ts, e.reason FROM bridge_events e JOIN bridge_configs b ON b.id = e.bridge_id"
                              " AND b.enabled AND b.remote_host <> 'remote-broker' WHERE e.decision = 'state' AND e.ts >= $1 ORDER BY e.ts LIMIT 20000", since - MAX_BACK):
        ev.setdefault(r["id"], []).append((r["ts"], r["reason"] or ""))
        names[r["id"]] = r["name"]
    bridges = [{**b, "name": names[b["id"]]} for b in bridge_downs(ev, since, now)]

    an = await pool.fetch("SELECT id, kind, subject, score, status, last_ts, culprit, occurrences FROM net_anomalies WHERE last_ts >= $1 AND kind <> 'bridge_degraded'"
                          " ORDER BY (status = 'open') DESC, score DESC LIMIT 400", since)
    gw = await pool.fetch("SELECT lower(gateway_id) AS id, first_seen FROM gateways WHERE first_seen >= $1 AND lower(gateway_id) ~ '^![0-9a-f]{8}$'"
                          " AND kind = 'mqtt' ORDER BY first_seen DESC", since)
    gw = [g for g in gw if not is_test_id(g["id"])]
    alarms = await pool.fetch("SELECT kind, status, payload, first_seen_at FROM critical_events WHERE first_seen_at >= $1 OR (status = 'open' AND last_seen_at >= $1)"
                              " ORDER BY (status = 'open') DESC, first_seen_at DESC LIMIT 200", since)
    subj = {a["subject"].lower() for a in an if a["subject"].startswith("!")} | {g["id"] for g in gw[:TOP]}
    nm = await state.names.many(sorted(subj)) if subj else {}
    title = lambda x: nm[x.lower()]["title"] if x.lower() in nm else x

    groups: dict[str, dict] = {k: {"n": 0, "open": 0, "top": []} for k in ("noisy", "deaf", "other")}
    seen: set[tuple] = set()
    for a in an:
        if is_test_id(a["subject"]):
            continue
        k = "noisy" if a["kind"] in NOISY else "deaf" if a["kind"] == "gateway_deaf" else "other"
        key = (k, a["subject"].lower())
        g = groups[k]
        if key in seen:                              # един и същ възел два пъти е един ред
            continue
        seen.add(key)
        g["n"] += 1
        g["open"] += a["status"] == "open"
        if len(g["top"]) < TOP:
            cul = _js(a["culprit"]) or {}
            g["top"].append({"anomaly": a["id"], "kind": a["kind"], "id": a["subject"], "name": title(a["subject"]) if a["subject"].startswith("!") else cul.get("name") or a["subject"],
                             "open": a["status"] == "open", "last": a["last_ts"].isoformat()})

    traffic = await pool.fetchrow("SELECT coalesce(sum(packets) FILTER (WHERE hour >= $1), 0)::bigint AS n, coalesce(sum(packets) FILTER (WHERE hour < $1), 0)::bigint AS prev"
                                  " FROM node_1h WHERE hour >= $2", since, since - span)
    blocked = await pool.fetchval("SELECT coalesce(sum(n), 0)::bigint FROM bridge_counters_1m WHERE guard = '_total' AND verdict = 'block' AND minute >= $1", since)
    gaps = await pool.fetch("SELECT greatest(from_ts, $1) AS a, to_ts AS z FROM data_gaps WHERE to_ts > $1 ORDER BY 1", since)
    off = sum((g["z"] - g["a"]).total_seconds() for g in gaps)
    advice = await pool.fetch("SELECT title FROM advisor_items WHERE status = 'open' AND created_at >= $1 ORDER BY (severity = 'warn') DESC, created_at DESC", since)
    act = [a for a in alarms if a["status"] == "open"]
    return {
        "from": since.isoformat(), "to": now.isoformat(), "away_from": away_from.isoformat() if away_from else None, "cut": cut,
        "traffic": {"packets": traffic["n"], "prev": traffic["prev"] or None, "blocked": blocked, "off_s": round(off), "off_n": len(gaps)},
        "bridges": bridges, **groups,
        "new_gw": {"n": len(gw), "top": [{"id": g["id"], "name": title(g["id"]), "first": g["first_seen"].isoformat()} for g in gw[:TOP]]},
        "alarms": {"n": len(alarms), "open": len(act), "kinds": sorted({a["kind"] for a in alarms})},
        "advice": {"n": len(advice), "top": [_js(a["title"]) for a in advice[:TOP]]},
    }
