"""Идея 3 — маяци: периодичните пакети като безплатна проба.

Телеметрия, позиция и име се пращат на равни интервали, затова се знае КОГА е трябвало да дойде пакет, без да се
праща нищо. Повечето пакети са шифровани и типът им не се вижда, затова редица = (възел, тип, ако е известен, или
размер): периодичният пакет има почти винаги един и същ размер.
  удар     — пакет от редицата или друг пакет на възела в същия момент: размерът се мени с байт-два, а типът ту се
             вижда, ту не, и едната редица не бива да обвинява другата;
  период   — най-големият P, при който поне FIT от интервалите са цяло число пъти P (± TOL·P); разредени пакети
             дават около 20 % съвпадения, не 80;
  липса    — очакван удар, който никой гейт не е чул. Дупка над MAX_GAP удара = възелът е бил спрян, не се брои;
  гейт     — глух, ако напоследък изпуска ударите на поне MIN_GW_NODES маяка, които обичайно чува. Маяк, който и друг
             обичаен гейт е спрял да чува, не се брои: тогава мълчи възелът, не гейтът. Трябва да е изпуснал и повечето си
             маяци (GW_MOST): три спрели възела не правят гейта глух;
  прекъсване — време, в което самият MeshGate не е приемал нищо, не говори срещу никого."""
from __future__ import annotations

import asyncio
import datetime as dt
import math
from bisect import bisect_left
from collections import defaultdict
from typing import Iterable, Mapping

from .common import fetch_limited, median, node_hex
from .findings import node_scope, save, scope_gw

WINDOW = dt.timedelta(days=7)
RECENT_S = 6 * 3600.0
MIN_P, MAX_P = 240.0, 24 * 3600.0
TOL = 0.1
FIT = 0.8
MIN_BEATS = 12
MAX_GAP = 8
LINK = 0.6               # гейтът „обичайно чува“ маяка
MIN_BASE = 8             # толкова удара за обичайното
MIN_GW_NODES = 3
MIN_GW_BEATS = 10
GW_MOST = 0.7
SILENT = 3               # поне толкова пропуснати удара накрая = мълчи (повече, ако и иначе се губят)
DEAD_AIR_S = 900.0       # приемът е бил спрян: толкова време без нито един пакет от цялата мрежа
LOSES = 0.8
HOUR_BLOCK = 4
MAX_ROWS = 400_000

SQL = """
SELECT mesh_from, packet_id, extract(epoch FROM min(first_ts))::float8 AS ts, max(portnum)::int AS port,
       max(size)::int AS size, array_agg(DISTINCT gateway_id) AS gws
  FROM packet_obs
 WHERE day >= (($1::timestamptz) AT TIME ZONE 'UTC')::date AND first_ts >= $1 AND first_ts < $2
   AND via_mqtt IS NOT TRUE AND gateway_id <> '!' || lpad(to_hex(mesh_from), 8, '0') AND {scope}
 GROUP BY 1, 2 ORDER BY 3 DESC LIMIT {limit}
"""

# собствените пакети на гейтовете (по един на 5 минути): глух гейт, който още ги праща, не е спрян, а приемът работи
OWN_SQL = """
SELECT gateway_id, extract(epoch FROM max(first_ts))::float8 AS ts FROM packet_obs
 WHERE day >= (($1::timestamptz) AT TIME ZONE 'UTC')::date AND first_ts >= $1 AND first_ts < $2
   AND gateway_id = '!' || lpad(to_hex(mesh_from), 8, '0') AND {scope}
 GROUP BY gateway_id, floor(extract(epoch FROM first_ts) / 300)
"""


def _fit(ivs: list[float], p: float) -> tuple[float, float]:
    """→ (дял интервали, които са цяло число пъти p; уточнен период)."""
    ok, n, est = 0, 0, []
    for d in ivs:
        k = round(d / p)
        if k > MAX_GAP:
            continue                      # възелът е бил спрян — не говори нито за, нито против
        n += 1
        if k >= 1 and abs(d - k * p) <= TOL * p:
            ok += 1
            est.append(d / k)
    return (ok / n if n >= MIN_BEATS - 1 else 0.0), (median(est) if est else p)


def period(times: list[float]) -> float | None:
    """times — подредени. Периодът или None, ако редицата не е маяк."""
    ivs = [b - a for a, b in zip(times, times[1:])]
    good = sorted(d for d in ivs if MIN_P <= d <= MAX_P)
    if len(times) < MIN_BEATS or len(good) < MIN_BEATS - 1:
        return None
    best = None
    for q in range(1, 20):
        p = good[min(len(good) - 1, len(good) * q // 20)]
        for _ in range(2):
            f, p = _fit(ivs, p)
        if f >= FIT and MIN_P <= p <= MAX_P and (best is None or p > best):
            best = p
    return best


def series(rows: Iterable[Mapping]) -> list[dict]:
    """rows: mesh_from, packet_id, ts, port, size, gws → маяците с ударите им [(време, гейтове)]."""
    by: dict[tuple, list[tuple[float, frozenset]]] = defaultdict(list)
    for r in rows:
        if r["port"] is None and not r["size"]:
            continue
        key = ("port", r["port"]) if r["port"] is not None else ("size", r["size"])
        by[(r["mesh_from"], key)].append((r["ts"], frozenset(r["gws"])))
    out = []
    for (node, key), beats in by.items():
        beats.sort(key=lambda b: b[0])
        p = period([b[0] for b in beats])
        if p:
            out.append({"node": node, "key": key, "period": p, "beats": beats})
    return out


def slots(s: Mapping, until: float) -> list[tuple[float, frozenset]]:
    """Всички очаквани удари: чутите и пропуснатите (с празно множество), вкл. след последния чут."""
    out, p, bs = [], s["period"], s["beats"]
    for i, (t, g) in enumerate(bs):
        out.append((t, g))
        nxt = bs[i + 1][0] if i + 1 < len(bs) else None
        if nxt is not None:
            k = round((nxt - t) / p)
            if 1 < k <= MAX_GAP and abs(nxt - t - k * p) <= TOL * p:
                out += [(t + j * (nxt - t) / k, frozenset()) for j in range(1, k)]
        else:
            k = int((until - t) / p - 0.5)          # половин период търпение за закъснял удар
            out += [(t + j * p, frozenset()) for j in range(1, min(k, 200) + 1)]
    return out


def weak_hours(exp: list[int], got: list[int]) -> dict | None:
    """Четири поредни часа (UTC), в които ударите се губят много по-често от останалото време."""
    te, tg, best = sum(exp), sum(got), None
    for h in range(24):
        hs = [(h + j) % 24 for j in range(HOUR_BLOCK)]
        e, g = sum(exp[x] for x in hs), sum(got[x] for x in hs)
        if e < 8 or te - e < 20:
            continue
        a, b = g / e, (tg - g) / (te - e)
        m = tg / te
        z = (b - a) / max(1e-9, (m * (1 - m) * (1 / e + 1 / (te - e))) ** 0.5)
        if b - a >= 0.3 and z >= 3.5 and (best is None or z > best[0]):
            best = (z, {"from": h, "to": (h + HOUR_BLOCK) % 24, "share": round(a, 3), "rest": round(b, 3)})
    return best[1] if best else None


def dead_air(times: list[float], until: float) -> list[tuple[float, float]]:
    """times — подредени, от цялата мрежа. Промеждутъците, в които приемът явно не е работил."""
    if len(times) < 2:
        return []
    ds = sorted(b - a for a, b in zip(times, times[1:]))
    # обичайната тишина е тази, в която попада случаен момент: в малка мрежа и половин час е обичаен, а пакетите
    # на куп (стотици промеждутъци по секунда) не бива да я скъсяват
    half, usual = sum(ds) / 2, ds[-1]
    for d in ds:
        half -= d
        if half <= 0:
            usual = d
            break
    lim = max(DEAD_AIR_S, 3 * usual)
    return [(a, b) for a, b in zip(times, [*times[1:], until]) if b - a > lim]


def judge(rows: Iterable[Mapping], until: float, own: Iterable[tuple[str, float]] = ()) -> tuple[list[dict], dict, list[dict]]:
    """own: (гейт, време) на собствените пакети на гейтовете. → (находки, обхват, маяците за идея 9)."""
    rows = sorted(rows, key=lambda r: r["ts"])
    own = list(own)
    holes = dead_air(sorted([*(r["ts"] for r in rows), *(t for _, t in own)]), until)
    any_t: dict[int, list[float]] = defaultdict(list)
    any_g: dict[int, list[frozenset]] = defaultdict(list)
    gw_last: dict[str, float] = {}
    for r in rows:
        any_t[r["mesh_from"]].append(r["ts"])
        any_g[r["mesh_from"]].append(frozenset(r["gws"]))
        for g in r["gws"]:
            gw_last[g] = max(gw_last.get(g, 0.0), r["ts"])
    for g, t in own:
        gw_last[g] = max(gw_last.get(g, 0.0), t)

    def near(node: int, t: float, w: float) -> frozenset | None:
        """Гейтовете, чули друг пакет на възела до w секунди от t; None — няма такъв."""
        ts = any_t[node]
        j, out = bisect_left(ts, t - w), None
        while j < len(ts) and ts[j] <= t + w:
            out = (out or frozenset()) | any_g[node][j]
            j += 1
        return out

    def filled(s: Mapping) -> list[tuple[float, frozenset]]:
        p, end, out = s["period"], s["beats"][-1][0], []
        for t, g in slots(s, until):
            if not g:
                if any(a - TOL * p < t < b + TOL * p for a, b in holes):
                    continue
                # след края на редицата тя може да е продължила с друг размер и фазата вече се е разместила
                g = near(s["node"], t, p / 2 if t > end else TOL * p) or g
            out.append((t, g))
        return out

    ss = series(rows)
    since_recent = until - RECENT_S
    base: dict[int, dict[str, float]] = {}                  # № на маяка → гейт → обичаен дял
    recent: dict[int, list[tuple[float, frozenset]]] = {}
    per: dict[int, list[int]] = defaultdict(list)
    for i, s in enumerate(ss):
        s["slots"] = filled(s)
        per[s["node"]].append(i)
        old = [g for t, g in s["slots"] if t < since_recent]
        heard_old = [g for g in old if g]
        # ударите, които никой не е чул, са обща липса; обичайното на гейта е спрямо чутите
        if len(heard_old) >= MIN_BASE:
            c: dict[str, int] = defaultdict(int)
            for g in heard_old:
                for x in g:
                    c[x] += 1
            base[i] = {x: n / len(heard_old) for x, n in c.items() if n / len(heard_old) >= LINK}
        recent[i] = [(t, g) for t, g in s["slots"] if t >= since_recent]

    # гейтове
    gw: dict[str, dict] = defaultdict(lambda: {"nodes": set(), "fine": set(), "expected": 0, "want": 0.0, "heard": 0})
    for i, links in base.items():
        s, rec = ss[i], recent[i]
        if not rec or s["beats"][-1][0] < since_recent - 2 * s["period"]:
            continue                                        # възелът е спрял по-рано
        share = {x: sum(x in g for _, g in rec) / len(rec) for x in links}
        for x, usual in links.items():
            if share[x] < 0.5 * usual and any(share[y] < 0.5 * links[y] for y in links if y != x):
                continue                                    # и другите не го чуват → мълчи възелът
            d = gw[x]
            if share[x] >= 0.5 * usual:
                d["fine"].add(s["node"])
                continue
            d["nodes"].add(s["node"])
            d["expected"] += len(rec)
            d["want"] += usual * len(rec)
            d["heard"] += sum(x in g for _, g in rec)
    items, sick = [], set()
    for x, d in gw.items():
        bad = d["nodes"] - d["fine"]
        if len(bad) < MIN_GW_NODES or d["expected"] < MIN_GW_BEATS or len(bad) < GW_MOST * len(d["nodes"] | d["fine"]):
            continue
        off = gw_last[x] < until - max(1800.0, 0.5 * RECENT_S)
        sick.add(x)
        items.append({"subject": f"gw:{x}", "kind": "gateway", "gateway": x, "verdict": "off" if off else "deaf",
                      "beacons": len(bad), "expected": round(d["want"]), "heard": d["heard"],
                      "last": gw_last[x], "rank": 4.0 + min(len(bad), 999) / 1000})

    for node, idx in per.items():
        main = max((ss[i] for i in idx), key=lambda s: len(s["beats"]))
        exp_h, got_h, lost, alive = [0] * 24, [0] * 24, 0, 0
        ears: dict[str, int] = defaultdict(int)
        last = any_t[node][-1]
        for i in idx:
            half = ss[i]["period"] / 2
            for t, g in ss[i]["slots"]:
                if t > ss[i]["beats"][-1][0]:
                    continue                                # редицата е свършила: „мълчи“ или друг размер, не „губи се“
                h = int(t // 3600) % 24
                exp_h[h] += 1
                got_h[h] += bool(g)
                for x in g:
                    ears[x] += 1
                if not g:
                    lost += 1
                    alive += near(node, t, half) is not None
        n, heard = sum(exp_h), sum(got_h)
        miss = sum(1 for t, g in main["slots"] if t > last and not g)
        usual = {x for i in idx for x in base.get(i, {})}
        share = heard / n
        # при загуби няколко липси подред са обичайни: шансът да са случайни трябва да е под 1 %
        need = max(SILENT, math.ceil(math.log(0.01) / math.log(1 - share))) if 0 < share < 1 else SILENT
        weak = weak_hours(exp_h, got_h)
        v = "silent" if miss >= need and not (usual and usual <= sick) else "loses" if share < LOSES or weak else "steady"
        items.append({"subject": node_hex(node), "kind": "node", "verdict": v, "period_min": round(main["period"] / 60, 1),
                      "by": main["key"][0], "expected": n, "heard": heard, "share": round(share, 3), "lost": lost,
                      "lost_alive": alive, "missed_now": miss, "last": last, "weak": weak,
                      "gateways": [{"gateway": x, "share": round(c / heard, 3)}
                                   for x, c in sorted(ears.items(), key=lambda kv: (-kv[1], kv[0]))[:6]],
                      "rank": {"silent": 3.0, "loses": 2.0, "steady": 1.0}[v] + (1 - share) / 2 + min(n, 9999) / 100_000})
    items.sort(key=lambda i: -i["rank"])
    meta = {"nodes": len(any_t), "beacons": len(per), "series": len(ss), "packets": len(rows),
            "truncated": len(rows) >= MAX_ROWS}
    return items, meta, ss


async def analyze(pool, since: dt.datetime, until: dt.datetime, test: bool = False) -> tuple[list[dict], dict, list[dict]]:
    rows = await fetch_limited(pool, SQL.format(scope=node_scope(test), limit=MAX_ROWS), since, until, timeout="300s")
    own = await fetch_limited(pool, OWN_SQL.format(scope=scope_gw(test)), since, until)
    items, meta, ss = await asyncio.to_thread(judge, rows, until.timestamp(), [(r["gateway_id"], r["ts"]) for r in own])
    return items, {**meta, "window_days": WINDOW.days, "min_beats": MIN_BEATS, "recent_h": int(RECENT_S // 3600)}, ss


async def compute(pool, now: dt.datetime | None = None) -> int:
    """Маяците и хорът (идея 9) стъпват на едни и същи редици — смятат се заедно."""
    from . import chorus
    now = now or dt.datetime.now(dt.timezone.utc)
    items, meta, ss = await analyze(pool, now - WINDOW, now)
    groups, cmeta = await asyncio.to_thread(chorus.judge, ss, now.timestamp())
    n = await save(pool, "beacons", items, meta)
    return n + await save(pool, "chorus", groups, cmeta)
