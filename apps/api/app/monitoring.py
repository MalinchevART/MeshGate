"""„Наблюдение“: едно място за състоянието на гейтове, възли и мостове, пътя между тях и групите устройства.

Правилото за състоянието е същото като в „Точки“ (endpoints/model.py): на линия — чут до 30 минути, мълчи — до
24 часа, извън линия — по-отдавна. За наблюдаваните (мои, предпочитани, от MeshControl) гейт, който мълчи над
30 минути, вече е DOWN. Гейт е възел, който качва в MQTT; „зад него“ са възлите, чути през него."""
from __future__ import annotations

import datetime as _dt
import json

from .endpoints.model import IDLE_WINDOW_S, LIVE_WINDOW_S
from .endpoints.sync import BEHIND_LB_SQL
from .names import hw_name, role_name
from .testnet.catalog import is_test_id

GONE_S = 7 * 86400           # над седмица: отишъл си е, не е „паднал“
DEAF_SHARE, DEAF_MIN = 0.25, 40    # чува под 1/4 от обичайното за три часа (и обичайното е поне 40 пакета)
GROUPS = ("all", "net", "mine", "suite", "fav")      # net = „Моята мрежа“: моите гейтове и радиата зад MeshControl

STATE_SQL = (f"CASE WHEN {{c}} > now() - interval '{LIVE_WINDOW_S} seconds' THEN 'online'"
             f" WHEN {{c}} > now() - interval '{IDLE_WINDOW_S} seconds' THEN 'idle' ELSE 'offline' END")


def live_state(last, now=None) -> str:
    if last is None:
        return "offline"
    now = now or _dt.datetime.now(_dt.timezone.utc)
    age = (now - last).total_seconds()
    return "online" if age <= LIVE_WINDOW_S else "idle" if age <= IDLE_WINDOW_S else "offline"


def gateway_health(last, watched: bool, recent: float = 0, usual: float = 0, now=None) -> str:
    """up · quiet · deaf · down · gone — какво показва картата за един гейт."""
    now = now or _dt.datetime.now(_dt.timezone.utc)
    if last is None or (now - last).total_seconds() > GONE_S:
        return "gone"
    st = live_state(last, now)
    if st == "offline" or (watched and st == "idle"):
        return "down"
    if st == "idle":
        return "quiet"
    return "deaf" if usual >= DEAF_MIN and recent < usual * DEAF_SHARE else "up"


def why_unnamed(opened: int, closed: int, named: bool, gateway: bool = False) -> str | None:
    """Защо няма име: own_key — всичко негово е с ключ, който нямаме; waiting — четем го, но още не е казал името си;
    relay_only — гейт, който качва чужди пакети, а свои не праща; silent — нищо от него за седем дни."""
    if named:
        return None
    if opened:
        return "waiting"
    return "own_key" if closed else "relay_only" if gateway else "silent"


async def group_sets(pool) -> dict[str, set[str]]:
    mine = {r[0].lower() for r in await pool.fetch("SELECT gateway_id FROM gateways WHERE trust = 'trusted' AND gateway_id LIKE '!%'")}
    suite = {r[0].lower() for r in await pool.fetch("SELECT gateway_id FROM gateways WHERE via_suite IS NOT NULL AND gateway_id LIKE '!%'")}
    fav = {r[0].lower() for r in await pool.fetch("SELECT node_id FROM favorites")}
    mine, suite = ({x for x in s if not is_test_id(x)} for s in (mine, suite))
    return {"net": mine | suite, "mine": mine, "suite": suite, "fav": fav}


async def watched_ids(pool) -> set[str]:
    """За кого се вдига аларма: мои, предпочитани и от MeshControl. Чуждите се виждат, но не звънят."""
    g = await group_sets(pool)
    return g["mine"] | g["suite"] | g["fav"]


WINDOWS = {"now": LIVE_WINDOW_S // 60, "24": 1440, "48": 2880, "all": 7 * 1440}      # активни сега · 24 ч · 48 ч · всички за седмицата (минути)

PAIRS_SQL = """
SELECT o.mesh_from, lower(o.gateway_id) AS gw,
       count(*) FILTER (WHERE o.first_ts > now() - make_interval(mins => $1)) AS n24, count(*) AS n7, max(o.last_ts) AS last,
       avg(o.rx_snr) FILTER (WHERE o.hop_start > 0 AND o.hop_start = o.hop_limit AND NOT coalesce(o.via_mqtt, false)
                             AND o.first_ts > now() - make_interval(mins => $1)) AS snr,
       count(*) FILTER (WHERE o.hop_start > 0 AND o.hop_start = o.hop_limit AND NOT coalesce(o.via_mqtt, false)
                        AND o.first_ts > now() - make_interval(mins => $1)) AS direct,
       array_agg(DISTINCT o.bridge_id) AS bridges
FROM packet_obs o WHERE o.first_ts > now() - interval '7 days' AND o.gateway_id LIKE '!%' GROUP BY 1, 2"""

RHYTHM_SQL = """
SELECT lower(gateway_id) AS gw, count(*) FILTER (WHERE first_ts > now() - interval '3 hours') AS recent,
       count(*) FILTER (WHERE first_ts <= now() - interval '3 hours') / 24.0 AS usual
FROM packet_obs WHERE first_ts > now() - interval '75 hours' AND gateway_id LIKE '!%' GROUP BY 1"""

CHAN_SQL = """
SELECT DISTINCT ON (mesh_from) mesh_from, channel FROM (
  SELECT mesh_from, channel, count(*) AS n FROM packet_obs
  WHERE first_ts > now() - interval '24 hours' AND channel IS NOT NULL GROUP BY 1, 2) x ORDER BY mesh_from, n DESC"""

OPEN_SQL = """
SELECT from_node AS id, count(*) FILTER (WHERE packet_type <> 'meshtastic-encrypted') AS opened,
       count(*) FILTER (WHERE packet_type = 'meshtastic-encrypted' AND NOT pki) AS closed
FROM packets WHERE ts > now() - interval '7 days' AND from_node IS NOT NULL GROUP BY 1"""

BATT_SQL = """
SELECT DISTINCT ON (node_id) node_id, value, ts FROM node_attr_obs
WHERE attr = 'device_metrics' AND ts > now() - interval '7 days' ORDER BY node_id, ts DESC"""


def _hex(n: int) -> str:
    return f"!{n & 0xFFFFFFFF:08x}"


def _js(v):
    return json.loads(v) if isinstance(v, str) else v


async def suites(pool, now) -> tuple[list[dict], dict[str, str]]:
    """Програмите със собствен акаунт (MeshControl, Вигито, Окото) и кое радио стои зад коя."""
    accs = await pool.fetch("SELECT id::text AS id, username, product, instance, label FROM mqtt_credentials"
                            " WHERE kind = 'suite' AND product IS NOT NULL AND coalesce(instance, '') <> 'test' ORDER BY product, instance")
    rows = await pool.fetch(f"SELECT lower(g.gateway_id) AS gw, g.via_suite::text AS cid, g.via_suite_at AS at FROM gateways g WHERE {BEHIND_LB_SQL}")
    last: dict[str, _dt.datetime] = {}
    for r in rows:
        if r["at"] and (r["cid"] not in last or r["at"] > last[r["cid"]]):
            last[r["cid"]] = r["at"]
    ids = {a["id"] for a in accs}
    return ([{"id": a["id"], "product": a["product"], "name": a["label"] or a["instance"] or a["username"],
              "last": last[a["id"]].isoformat() if a["id"] in last else None, "up": live_state(last.get(a["id"]), now) == "online"} for a in accs],
            {r["gw"]: r["cid"] for r in rows if r["cid"] in ids and not is_test_id(r["gw"])})


async def network(pool, state, win: str = "24") -> dict:
    """Цялата мрежа с пътищата: възли (вкл. гейтове), мостове, ядро и какво не е наред. win: за колко назад са връзките и пакетите."""
    now = _dt.datetime.now(_dt.timezone.utc)
    groups = await group_sets(pool)
    watched = groups["mine"] | groups["suite"] | groups["fav"]
    pairs, rhythm, chans, opened, batt, regs, devs, gws, brs = [await pool.fetch(PAIRS_SQL, WINDOWS[win])] + [await pool.fetch(q) for q in (
        RHYTHM_SQL, CHAN_SQL, OPEN_SQL, BATT_SQL,
        "SELECT node_id, long_name, short_name, alias, name_quality, hw_model, role, firmware, status, last_position, name_source FROM node_registry",
        "SELECT id, lower(external_id) AS node, first_seen_at, last_seen_at, muted, blocked FROM devices"
        " WHERE protocol = 'meshtastic' AND lower(external_id) ~ '^![0-9a-f]{8}$'",
        "SELECT lower(gateway_id) AS id, first_seen, last_heard, trust FROM gateways WHERE kind = 'mqtt' AND lower(gateway_id) ~ '^![0-9a-f]{8}$'",
        "SELECT id::text AS id, name, enabled, direction, role FROM bridge_configs ORDER BY name")]
    reg = {r["node_id"]: r for r in regs}
    dev = {r["node"]: r for r in devs}
    gw = {r["id"]: r for r in gws}
    rh = {r["gw"]: (r["recent"], float(r["usual"])) for r in rhythm}
    ch = {_hex(r["mesh_from"]): r["channel"] for r in chans}
    op = {r["id"].lower(): (r["opened"], r["closed"]) for r in opened}
    ba = {r["node_id"]: (_js(r["value"]) or {}).get("battery") for r in batt}
    ba = {k: min(v, 101) for k, v in ba.items() if v is not None}      # 101 = на захранване

    via: dict[str, list] = {}              # възел → през кои гейтове
    behind: dict[str, dict] = {}           # гейт → {24 ч, 7 д, само през него, мостове}
    for p in pairs:
        n = _hex(p["mesh_from"])
        b = behind.setdefault(p["gw"], {"d": set(), "w": set(), "br": set(), "pk": 0})
        b["br"].update(str(x) if x else "" for x in p["bridges"])
        b["pk"] += p["n24"]
        if n == p["gw"]:
            continue
        b["w"].add(n)
        if p["n24"]:
            b["d"].add(n)
            via.setdefault(n, []).append({"gw": p["gw"], "n": p["n24"], "direct": p["direct"],
                                          "snr": round(float(p["snr"]), 1) if p["snr"] is not None else None})
    only: dict[str, int] = {}
    for n, v in via.items():
        v.sort(key=lambda x: -x["n"])
        if len(v) == 1:
            only[v[0]["gw"]] = only.get(v[0]["gw"], 0) + 1

    progs, prog_of = await suites(pool, now)
    out = []
    ids = [x for x in sorted(set(dev) | set(gw)) if not is_test_id(x)]
    names = await state.names.many(ids)
    for nid in ids:
        d, g, r = dev.get(nid), gw.get(nid), reg.get(nid)
        nm = names[nid]
        last = max((x for x in (d and d["last_seen_at"], g and g["last_heard"]) if x), default=None)
        named = nm["origin"] not in ("unnamed", "none")
        o, c = op.get(nid, (0, 0))
        pos = _js(r["last_position"]) if r and r["last_position"] else None
        item = {
            "id": nid, "uuid": str(d["id"]) if d else None, "name": nm["title"], "short": nm["badge"] if named else None, "named": named,
            "why": why_unnamed(o, c, named, g is not None and (now - g["last_heard"]).total_seconds() < GONE_S), "state": live_state(last, now), "last": last.isoformat() if last else None,
            "first": min((x for x in (d and d["first_seen_at"], g and g["first_seen"]) if x), default=None),
            "muted": bool(d and (d["muted"] or d["blocked"])), "ch": ch.get(nid), "hw": hw_name(r["hw_model"]) if r else None,
            "role": role_name(r["role"]) if r else None, "fw": r["firmware"] if r else None, "batt": ba.get(nid),
            "mine": nid in groups["mine"], "suite": nid in groups["suite"], "fav": nid in groups["fav"],
            "via": via.get(nid, [])[:16], "gws": len(via.get(nid, [])), "n24": sum(x["n"] for x in via.get(nid, [])[:1]),
        }
        item["first"] = item["first"].isoformat() if item["first"] else None
        if pos and pos.get("lat") is not None:
            item.update(lat=pos["lat"], lng=pos["lng"], approx=pos.get("source") == "inferred",
                        pos_ts=pos.get("ts"))
        if g is not None:
            b = behind.get(nid, {"d": set(), "w": set(), "br": set(), "pk": 0})
            rec, usual = rh.get(nid, (0, 0.0))
            h = gateway_health(g["last_heard"], nid in watched, rec, usual, now)
            item["g"] = {"health": h, "last": g["last_heard"].isoformat(), "behind": len(b["d"]) if h in ("up", "deaf", "quiet") else len(b["w"]),
                         "only": only.get(nid, 0), "packets": b["pk"], "recent": rec, "usual": round(usual), "bridges": sorted(x for x in b["br"] if x),
                         "direct": "" in b["br"], "sid": prog_of.get(nid)}
        out.append({k: v for k, v in item.items() if v is not None and v is not False and v != []})

    be = state.bridge.bridges
    traffic = {r["id"]: r for r in await pool.fetch(
        "SELECT bridge_id::text AS id, count(*) FILTER (WHERE first_ts > now() - interval '24 hours') AS n, max(last_ts) AS last"
        " FROM packet_obs WHERE bridge_id IS NOT NULL AND first_ts > now() - interval '7 days' GROUP BY 1")}
    bridges = []
    for b in brs:
        s, t = be.get(b["id"]), traffic.get(b["id"])
        health = getattr(s, "health", None) or "unknown"
        bridges.append({"id": b["id"], "name": b["name"], "enabled": b["enabled"], "direction": b["direction"],
                        "health": "off" if not b["enabled"] else {"up": "up", "down": "down"}.get(health, "quiet"),
                        "error": getattr(s, "last_error", None), "n24": t["n"] if t else 0, "last": t["last"].isoformat() if t else None})
    return {"nodes": out, "bridges": bridges, "suites": progs, "ts": now.isoformat(), "win": win,
            "watched": len(watched), "groups": {k: len(v) for k, v in groups.items()}}


# ---------- най-доброто време ----------

def best_hours(cells: list[dict], dow: int, h: int, days: float) -> dict:
    """Изводът на „Кога се чува най-добре“, по часа на екрана. Връща ключ и числа — думите са в интерфейса."""
    known = [c for c in cells if c.get("snr") is not None]
    if not known:
        return {"action": "no_data"}
    med = sorted(c["snr"] for c in known)[len(known) // 2]
    at = {(c["dow"], c["h"]): c["snr"] for c in known}
    cur = at.get((dow, h))
    base = {"median": round(med, 1), "now": round(cur, 1) if cur is not None else None, "short_history": days < 7}
    if cur is not None and cur >= med:
        return {"action": "now", **base}
    for step in range(1, 25):
        hh, dd = (h + step) % 24, (dow - 1 + (h + step) // 24) % 7 + 1
        v = at.get((dd, hh))
        if v is not None and v > med:
            return {"action": "later", "hour": hh, "snr": round(v, 1), "tomorrow": h + step >= 24, **base}
    return {"action": "flat", **base}


async def quality(pool, ids: set[str] | None, days: int = 7, tz: str = "Europe/Sofia") -> dict:
    """Сила на сигнала по ден и час (по местното време). ids: само пакети от тези възли или чути през тези гейтове."""
    args: list = [days, tz]
    cond = ""
    if ids is not None:
        nums = [int(x[1:], 16) for x in ids if len(x) == 9 and x.startswith("!")]
        args += [nums, sorted(ids)]
        cond = " AND (mesh_from = ANY($3::bigint[]) OR lower(gateway_id) = ANY($4::text[]))"
    rows = await pool.fetch(
        "SELECT extract(isodow from first_ts AT TIME ZONE $2)::int AS dow, extract(hour from first_ts AT TIME ZONE $2)::int AS h,"
        " percentile_cont(0.5) WITHIN GROUP (ORDER BY rx_snr) AS snr, count(*) AS n FROM packet_obs"
        " WHERE first_ts > now() - make_interval(days => $1) AND rx_snr IS NOT NULL" + cond + " GROUP BY 1, 2", *args)
    span = await pool.fetchrow("SELECT extract(epoch FROM now() - min(first_ts)) / 86400.0 AS d,"
                               " extract(isodow from now() AT TIME ZONE $1)::int AS dow, extract(hour from now() AT TIME ZONE $1)::int AS h FROM packet_obs", tz)
    cells = [{"dow": r["dow"], "h": r["h"], "snr": round(float(r["snr"]), 1), "n": r["n"]} for r in rows]
    d = min(float(span["d"] or 0), days)
    return {"cells": cells, "days": round(d, 1), "tz": tz, "now": {"dow": span["dow"], "h": span["h"]},
            "verdict": best_hours(cells, span["dow"], span["h"], d)}
