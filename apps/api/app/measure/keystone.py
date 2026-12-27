"""Идея 12 — какво губиш, ако този възел падне (естествени експерименти).

Всеки път, когато възел X е мълчал няколко часа, историята показва кой е изчезнал заедно с него.
Работи се по часове:
  X е жив в час, ако е чут негов пакет ИЛИ пакет, препредаден от него (виж relays.py);
  мълчание = поредни часове без него, поне MIN_GAP_H и поне 2 пъти обичайната му пауза, с живот преди и след;
  часът се брои само ако поне половината от гейтовете, които обичайно чуват X, работят — иначе е паднал
  гейтът, не X. Същото за всеки подател S: поне един от неговите гейтове работи.
За S, чиито пакети минават през X: колко пъти се очаква да е чут в тези часове (по същия час от другите дни)
срещу колко е чут. „Губиш го“ = изчезва в поне MIN_LOST мълчания, в поне 3/4 от проверимите, и шансът да е
случайно е под 1 %. „По-дълъг път“ = чува се, но с поне половин скок повече.
Възел, който изчезва заедно с X, но никога не е минавал през него, НЕ се приписва на X (общ ток, общо място)
— брои се отделно в `together`."""
from __future__ import annotations

import asyncio
import datetime as dt
import math
from collections import defaultdict
from typing import Iterable, Mapping

from .common import fetch_limited, node_hex, node_int
from .findings import node_scope, roles_of, save
from .relays import ROUTER_ROLES, Resolver

WINDOW = dt.timedelta(days=14)
MIN_GAP_H = 2
MIN_EPISODES = 3
MIN_LOST = 3
LOST_SHARE = 0.75
P_MAX = 0.01
EXPECT = 0.7             # толкова очаквани чувания, за да е проверимо едно мълчание
MIN_ALIVE = 0.3          # X, чут в по-малко от 30 % от часовете, говори твърде рядко
LONGER = 0.5
MAX_ROWS = 600_000

SQL = """
SELECT (extract(epoch FROM first_ts)::bigint / 3600)::int AS h, gateway_id, mesh_from, relay_node,
       (gateway_id = '!' || lpad(to_hex(mesh_from), 8, '0')) AS own, count(*)::int AS n,
       min(hop_start - coalesce(hop_limit, 0)) FILTER (WHERE hop_start > 0 AND hop_start >= coalesce(hop_limit, 0) AND (hop_limit IS NOT NULL OR relay_node IS NOT NULL))::int AS hops
  FROM packet_obs
 WHERE day >= (($1::timestamptz) AT TIME ZONE 'UTC')::date AND first_ts >= $1 AND first_ts < $2
   AND via_mqtt IS NOT TRUE AND {scope}
 GROUP BY 1, 2, 3, 4, 5 LIMIT {limit}
"""


def silences(alive: list[int], hours: list[int]) -> list[list[int]]:
    """Мълчанията на възел: списъци от часове (само измежду `hours` — часовете, в които системата е слушала)."""
    if len(alive) < 2:
        return []
    pos = {h: i for i, h in enumerate(hours)}
    idx = [pos[h] for h in alive if h in pos]
    gaps = sorted(b - a for a, b in zip(idx, idx[1:]))
    if not gaps:
        return []
    usual = gaps[len(gaps) // 2]
    need = max(MIN_GAP_H, 2 * usual)
    return [hours[a + 1:b] for a, b in zip(idx, idx[1:]) if b - a - 1 >= need]


def tail_prob(ps: list[float], got: int) -> float:
    """P(чувания ≤ got), ако чуванията са независими с вероятности ps."""
    d = [1.0] + [0.0] * got
    for p in ps:
        for k in range(got, 0, -1):
            d[k] = d[k] * (1 - p) + d[k - 1] * p
        d[0] *= 1 - p
    return min(1.0, sum(d))


def analyze_rows(rows: Iterable[Mapping], roles: Mapping[int, int | None]) -> tuple[list[dict], dict]:
    """rows: h, gateway_id, mesh_from, relay_node, own, n, hops."""
    rows = list(rows)
    ears = [r for r in rows if not r["own"]]
    vol: dict[int, int] = defaultdict(int)
    gw_alive: dict[str, set[int]] = defaultdict(set)
    for r in rows:
        vol[r["h"]] += r["n"]
        gw_alive[r["gateway_id"]].add(r["h"])
    if not vol:
        return [], {"hours": 0}
    med = sorted(vol.values())[len(vol) // 2]
    hours = sorted(h for h, n in vol.items() if n >= 0.25 * med)     # часове, в които системата е слушала
    hset = set(hours)
    res = Resolver(((r["gateway_id"], r["mesh_from"]) for r in ears if r["hops"] == 0),
                   {r["mesh_from"] for r in ears}, roles)
    heard: dict[int, set[int]] = defaultdict(set)                    # подател → часове
    node_gw: dict[int, dict[str, set[int]]] = defaultdict(lambda: defaultdict(set))
    hops: dict[int, dict[int, int]] = defaultdict(dict)              # подател → час → най-къс път
    alive: dict[int, set[int]] = defaultdict(set)                    # X: свои + препредадени
    relays: dict[int, int] = defaultdict(int)
    through: dict[int, dict[int, int]] = defaultdict(lambda: defaultdict(int))   # X → подател → пакети
    for r in ears:
        h, s, g = r["h"], r["mesh_from"], r["gateway_id"]
        if h not in hset:
            continue
        heard[s].add(h)
        alive[s].add(h)
        node_gw[s][g].add(h)
        if r["hops"] is not None:
            hops[s][h] = min(hops[s].get(h, 99), r["hops"])
        if r["relay_node"] and r["hops"]:
            subj = res.subject(g, r["relay_node"])
            if not subj.startswith("byte:"):
                x = node_int(subj)
                if x != s:
                    alive[x].add(h)
                    node_gw[x][g].add(h)
                    relays[x] += r["n"]
                    through[x][s] += r["n"]

    def gw_up(n: int, need: float) -> set[int]:
        """Часовете, в които работят поне `need` от гейтовете, които обичайно чуват възела."""
        by = node_gw[n]
        top = max((len(v) for v in by.values()), default=0)
        usual = [g for g, v in by.items() if len(v) >= 0.2 * top]
        k = max(1, math.ceil(need * len(usual)))
        return {h for h in hours if sum(h in gw_alive[g] for g in usual) >= k}

    up_memo: dict[int, set[int]] = {}
    out = []
    subjects = set(relays) | {n for n in heard if roles.get(n) in ROUTER_ROLES}
    for x in subjects:
        role = roles.get(x)
        base = {"subject": node_hex(x), "role": role, "is_router": role in ROUTER_ROLES, "relayed": relays.get(x, 0),
                "carries": len(through.get(x, {})), "alive_share": round(len(alive[x]) / len(hours), 3)}
        ok = gw_up(x, 0.5)
        eps = []
        if base["alive_share"] >= MIN_ALIVE:
            for e in silences(sorted(alive[x]), hours):
                good = [h for h in e if h in ok]
                if len(good) >= MIN_GAP_H:
                    eps.append(good)
        down = {h for e in eps for h in e}
        base.update(episodes=len(eps), down_hours=len(down))
        if len(eps) < MIN_EPISODES:
            out.append({**base, "verdict": "few", "tested": 0, "lost": [], "longer": [], "together": 0, "kept": 0, "rank": 0.0})
            continue
        lost, longer, together, kept, tested = [], [], 0, 0, 0
        for s, hs in heard.items():
            if s == x:
                continue
            lo, hi = min(hs), max(hs)
            if s not in up_memo:
                up_memo[s] = gw_up(s, 0.0)
            sok = up_memo[s]
            up = [h for h in hours if lo <= h <= hi and h in sok and h in alive[x]]
            if len(up) < 24:
                continue
            rate = sum(h in hs for h in up) / len(up)
            if rate < 0.1:
                continue
            tot, hit = defaultdict(int), defaultdict(int)
            for h in up:
                tot[h % 24] += 1
                hit[h % 24] += h in hs
            p = {k: min(0.95, (hit[k] + 2 * rate) / (tot[k] + 2)) for k in range(24)}
            n_ep = n_lost = got = 0
            ps: list[float] = []
            for e in eps:
                hh = [h for h in e if lo < h < hi and h in sok]
                if sum(p[h % 24] for h in hh) < EXPECT:
                    continue
                n_ep += 1
                g = sum(h in hs for h in hh)
                got += g
                n_lost += g == 0
                ps += [p[h % 24] for h in hh]
            if n_ep < MIN_EPISODES:
                continue
            via = through.get(x, {}).get(s, 0)
            is_lost = n_lost >= MIN_LOST and n_lost / n_ep >= LOST_SHARE and tail_prob(ps, got) < P_MAX
            if is_lost and not via:
                together += 1
                continue
            if not via:
                continue
            tested += 1
            if is_lost:
                lost.append({"node": node_hex(s), "episodes": n_ep, "lost": n_lost, "via": via})
                continue
            a = [hops[s][h] for h in up if h in hops[s]]
            b = [hops[s][h] for h in down if h in hops[s]]
            if len(a) >= 5 and len(b) >= 5 and sum(b) / len(b) - sum(a) / len(a) >= LONGER:
                longer.append({"node": node_hex(s), "hops": round(sum(b) / len(b) - sum(a) / len(a), 1), "via": via})
            else:
                kept += 1
        lost.sort(key=lambda i: (-i["via"], i["node"]))
        longer.sort(key=lambda i: (-i["hops"], i["node"]))
        v = "key" if lost else "path" if longer else "safe" if tested else "few"
        out.append({**base, "verdict": v, "tested": tested, "lost": lost, "longer": longer, "together": together,
                    "kept": kept, "rank": len(lost) * 100.0 + len(longer) + (0.5 if v == "safe" else 0.0)})
    out.sort(key=lambda i: -i["rank"])
    return out, {"hours": len(hours), "days": round((hours[-1] - hours[0] + 1) / 24, 1), "nodes": len(heard)}


async def analyze(pool, since: dt.datetime, until: dt.datetime, test: bool = False) -> tuple[list[dict], dict]:
    rows = await fetch_limited(pool, SQL.format(scope=node_scope(test), limit=MAX_ROWS), since, until, timeout="300s")
    roles = await roles_of(pool)
    items, meta = await asyncio.to_thread(analyze_rows, rows, roles)
    return items, {**meta, "window_days": WINDOW.days, "min_episodes": MIN_EPISODES, "truncated": len(rows) >= MAX_ROWS}


async def compute(pool, now: dt.datetime | None = None) -> int:
    now = now or dt.datetime.now(dt.timezone.utc)
    items, meta = await analyze(pool, now - WINDOW, now)
    return await save(pool, "keystone", items, meta)
