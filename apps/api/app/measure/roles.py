"""Идея 6 — съдия на ролите: кой рутер пречи.

Рутерът препредава пръв и заглушава желанието на другите да препредадат. Ако е зле поставен, пакетът
спира при него. Мери се по самите пакети: за всеки ретранслатор X се сравняват пакетите на ЕДНИ И СЪЩИ
податели — минали през X срещу неминали през X:
  обхват   = брой различни гейтове, чули пакета (средно);
  скокове  = изминати скокове до един и същ гейт, през X срещу през друг ретранслатор;
  дял      = каква част от препредадените пакети на тези податели минават през X.
Тежестта на подател е min(пакети с X, пакети без X): подател само с едната страна не участва.

Приблизително, и то в полза на рутера: пакет, чут от повече гейтове, има по-голям шанс някое копие да е
през X, затова „пречи“ се казва по-рядко, отколкото е вярно, а не обратното.

Присъди: few (малко данни) · hurts (пречи) · helps (помага) · neutral (не променя обхвата).
Степен при hurts: suspect → likely → sure."""
from __future__ import annotations

import asyncio
import datetime as dt
import math
from collections import defaultdict
from typing import Iterable, Mapping

from .common import fetch_limited, node_hex, node_int
from .findings import node_scope, roles_of, save
from .relays import ROUTER_ROLES, Resolver

WINDOW = dt.timedelta(days=7)
MIN_PKTS = 50            # пакети през X
MIN_SPAN_H = 24.0        # между първия и последния пакет през X
MIN_SIDE = 5             # пакети с X и без X от един подател
MIN_SOURCES = 3
HURTS, HELPS = 0.8, 1.1  # обхват с X / обхват без X
AGREE = 0.7
Z = 2.5
MIN_SHARE = 0.1
DETOUR = 0.7             # толкова скока повече = заобиколен път
MAX_ROWS = 600_000

# едно ухо (гейт) на пакет: най-късият чут път. Липсващ hop_limit при известен ретранслатор = 0 (protobuf не
# праща нулите). Собственият пакет на гейта не е чуване.
SQL = """
SELECT DISTINCT ON (mesh_from, packet_id, gateway_id)
       mesh_from, packet_id, gateway_id, relay_node, extract(epoch FROM first_ts)::float8 AS ts,
       (hop_start - coalesce(hop_limit, CASE WHEN relay_node IS NOT NULL THEN 0 END))::int AS hops
  FROM packet_obs
 WHERE day >= (($1::timestamptz) AT TIME ZONE 'UTC')::date AND first_ts >= $1 AND first_ts < $2
   AND hop_start > 0 AND hop_start >= coalesce(hop_limit, 0) AND (hop_limit IS NOT NULL OR relay_node IS NOT NULL)
   AND via_mqtt IS NOT TRUE AND gateway_id <> '!' || lpad(to_hex(mesh_from), 8, '0') AND {scope}
 ORDER BY mesh_from, packet_id, gateway_id, hops
 LIMIT {limit}
"""


def _var(t) -> float:
    """Дисперсия от (брой, сума, сума от квадрати)."""
    n, s1, s2 = t
    return max(0.0, (s2 - s1 * s1 / n) / (n - 1)) if n > 1 else 0.0


def verdict(s: Mapping, min_span_h: float = MIN_SPAN_H) -> tuple[str, str | None]:
    """→ (присъда, степен). Чиста функция върху готовите числа."""
    if s["packets"] < MIN_PKTS or s["span_h"] < min_span_h or s["sources"] < MIN_SOURCES or s["ratio"] is None:
        return "few", None
    if s["ratio"] <= HURTS and s["agree"] >= AGREE and s["z"] <= -Z and s["share"] >= MIN_SHARE:
        if s["identified"] and s["sources"] >= 5 and s["weight"] >= 100:
            return "hurts", "sure"
        return "hurts", "likely" if s["identified"] else "suspect"
    if s["extra_hops"] is not None and s["extra_hops"] >= DETOUR and s["ratio"] < 1 and s["share"] >= MIN_SHARE:
        return "hurts", "suspect"
    if s["ratio"] >= HELPS and s["agree"] <= 1 - AGREE and s["z"] >= Z:
        return "helps", None
    return "neutral", None


def judge(ears: Iterable[Mapping], roles: Mapping[int, int | None], min_span_h: float = MIN_SPAN_H) -> list[dict]:
    """ears: mesh_from, packet_id, gateway_id, relay_node, hops, ts (едно ухо на пакет и гейт)."""
    ears = list(ears)
    res = Resolver(((e["gateway_id"], e["mesh_from"]) for e in ears if e["hops"] == 0),
                   {e["mesh_from"] for e in ears}, roles)
    reach: dict[tuple, int] = defaultdict(int)                       # пакет → гейтове
    via: dict[tuple, set[str]] = defaultdict(set)                    # пакет → ретранслатори
    relayed: set[tuple] = set()
    path: dict[tuple, dict[str, list[int]]] = defaultdict(lambda: defaultdict(list))   # (подател, гейт) → X → скокове
    first: dict[str, float] = {}
    last: dict[str, float] = {}
    gws: dict[str, set[str]] = defaultdict(set)
    for e in ears:
        pk = (e["mesh_from"], e["packet_id"])
        reach[pk] += 1
        if e["hops"] <= 0 or not e["relay_node"]:
            continue
        x = res.subject(e["gateway_id"], e["relay_node"])
        if x == node_hex(e["mesh_from"]):
            continue                                                 # собственият байт на подателя не е препредаване
        relayed.add(pk)
        via[pk].add(x)
        gws[x].add(e["gateway_id"])
        path[(e["mesh_from"], e["gateway_id"])][x].append(e["hops"])
        first[x] = min(first.get(x, e["ts"]), e["ts"])
        last[x] = max(last.get(x, e["ts"]), e["ts"])
    # сборове по подател и по (ретранслатор, подател); „без X“ = всичко минус „с X“ — всеки пакет се минава веднъж
    tot: dict[int, list[int]] = defaultdict(lambda: [0, 0, 0])       # брой, сума, сума от квадрати на обхвата
    n_relayed: dict[int, int] = defaultdict(int)
    for pk, n in reach.items():
        t = tot[pk[0]]
        t[0] += 1
        t[1] += n
        t[2] += n * n
        n_relayed[pk[0]] += pk in relayed
    withx: dict[str, dict[int, list[int]]] = defaultdict(lambda: defaultdict(lambda: [0, 0, 0]))
    for pk, xs in via.items():
        n = reach[pk]
        for x in xs:
            t = withx[x][pk[0]]
            t[0] += 1
            t[1] += n
            t[2] += n * n
    extra: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0])  # тежест, тежест × разлика в скоковете
    for xs in path.values():
        cnt, hsum = sum(len(h) for h in xs.values()), sum(sum(h) for h in xs.values())
        for x, hs in xs.items():
            rest = cnt - len(hs)
            if len(hs) >= 3 and rest >= 3:
                w = min(len(hs), rest)
                extra[x][0] += w
                extra[x][1] += w * (sum(hs) / len(hs) - (hsum - sum(hs)) / rest)

    out = []
    for x, sources in withx.items():
        w_sum = rw = rwo = agree = var = diff = 0.0
        n_src = n_pk = n_rel = 0
        for s, a in sources.items():
            b = [i - j for i, j in zip(tot[s], a)]
            n_pk += a[0]
            n_rel += n_relayed[s]
            if a[0] < MIN_SIDE or b[0] < MIN_SIDE:
                continue
            w, ma, mb = min(a[0], b[0]), a[1] / a[0], b[1] / b[0]
            n_src += 1
            w_sum += w
            rw += w * ma
            rwo += w * mb
            diff += w * (ma - mb)
            agree += w * (ma < mb)
            # подова дисперсия: еднакви стойности не правят разликата безкрайно сигурна
            var += w * w * (max(_var(a), 0.05) / a[0] + max(_var(b), 0.05) / b[0])
        hw, hd = extra.get(x, (0.0, 0.0))
        ident = not x.startswith("byte:")
        role = roles.get(node_int(x)) if ident else None
        st = {"subject": x, "identified": ident, "role": role, "is_router": role in ROUTER_ROLES,
              "candidates": [node_hex(n) for n in res.possible(x)] if not ident else [],
              "packets": n_pk, "sources": n_src, "all_sources": len(sources), "gateways": len(gws[x]),
              "span_h": round((last[x] - first[x]) / 3600, 2), "weight": int(w_sum),
              "share": round(n_pk / n_rel, 4) if n_rel else 0.0,
              "reach_with": round(rw / w_sum, 2) if w_sum else None,
              "reach_without": round(rwo / w_sum, 2) if w_sum else None,
              "ratio": round(rw / rwo, 3) if rwo else None,
              "agree": round(agree / w_sum, 3) if w_sum else 0.0,
              "z": round(diff / math.sqrt(var), 2) if var else 0.0,
              "extra_hops": round(hd / hw, 2) if hw >= 10 else None}
        st["verdict"], st["level"] = verdict(st, min_span_h)
        out.append(st)
    order = {"hurts": 3, "helps": 1, "neutral": 1, "few": 0}
    lvl = {"sure": 0.9, "likely": 0.6, "suspect": 0.3, None: 0.0}
    for s in out:
        s["rank"] = order[s["verdict"]] + lvl[s["level"]] + min(s["packets"], 99_999) / 1_000_000
    out.sort(key=lambda s: -s["rank"])
    return out


async def analyze(pool, since: dt.datetime, until: dt.datetime, test: bool = False,
                  min_span_h: float = MIN_SPAN_H) -> tuple[list[dict], dict]:
    rows = await fetch_limited(pool, SQL.format(scope=node_scope(test), limit=MAX_ROWS), since, until, timeout="300s")
    ears = rows
    roles = await roles_of(pool)
    items = await asyncio.to_thread(judge, ears, roles, min_span_h)
    known = sum(1 for e in ears if e["hops"] > 0 and e["relay_node"])
    rel = sum(1 for e in ears if e["hops"] > 0)
    return items, {"window_days": WINDOW.days, "heard": len(ears), "relayed": rel, "relay_known": known,
                   "truncated": len(ears) >= MAX_ROWS}


async def compute(pool, now: dt.datetime | None = None) -> int:
    now = now or dt.datetime.now(dt.timezone.utc)
    items, meta = await analyze(pool, now - WINDOW, now)
    return await save(pool, "roles", items, meta)
