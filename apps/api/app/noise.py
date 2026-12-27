"""Кой шуми: възли, гейтове и bridges, подредени по товар — предложения за филтри. Решава човекът.

Норма = медианата на останалите от същия вид за същия период. Предлага се, когато е над MULT пъти нормата
и над MIN пакета на денонощие; най-шумният е най-отгоре. Bridge се сравнява сам със себе си: последното
денонощие срещу обичайното (медианата на предишните 7 дни)."""
from __future__ import annotations

import json
from statistics import median

MULT = 3.0
MIN = {"node": 60, "gateway": 150, "bridge": 500}
PER = 25          # най-много предложения от вид

NODES_SQL = """
SELECT '!' || lpad(to_hex(mesh_from), 8, '0') AS id, count(DISTINCT packet_id)::int AS n,
       mode() WITHIN GROUP (ORDER BY channel) AS channel, mode() WITHIN GROUP (ORDER BY portnum) AS port,
       count(DISTINCT packet_id) FILTER (WHERE first_ts > now() - interval '1 hour')::int AS hour
  FROM packet_obs WHERE first_ts > now() - interval '24 hours' AND mesh_from > 0 GROUP BY mesh_from"""
GWS_SQL = """
SELECT lower(gateway_id) AS id, count(*)::int AS n, mode() WITHIN GROUP (ORDER BY channel) AS channel,
       mode() WITHIN GROUP (ORDER BY portnum) AS port, count(*) FILTER (WHERE first_ts > now() - interval '1 hour')::int AS hour
  FROM packet_obs WHERE first_ts > now() - interval '24 hours' AND gateway_id ~ '^![0-9a-fA-F]{8}$' GROUP BY 1"""
BRS_SQL = """
SELECT b.id::text AS id, b.name,
       coalesce(sum(h.packets) FILTER (WHERE h.hour > now() - interval '24 hours'), 0)::int AS n,
       (coalesce(sum(h.packets) FILTER (WHERE h.hour <= now() - interval '24 hours'), 0) / 7.0)::float AS usual
  FROM bridge_configs b LEFT JOIN gw_bridge_1h h ON h.bridge_id = b.id AND h.hour > now() - interval '8 days'
 GROUP BY b.id, b.name"""


def rank(kind: str, rows: list[dict], ignored: set[str]) -> list[dict]:
    """Чисто: кои са над нормата, най-шумният отгоре. rows: {id, n, …, usual?}."""
    ns = [r["n"] for r in rows if r["n"] > 0]
    if not ns:
        return []
    norm = median(ns)
    out = []
    for r in rows:
        base = r["usual"] if kind == "bridge" else norm
        if r["id"] in ignored or r["n"] < MIN[kind] or base <= 0 or r["n"] < MULT * base:
            continue
        out.append({**r, "kind": kind, "norm": round(base), "times": round(r["n"] / base, 1)})
    out.sort(key=lambda x: -x["n"])
    return out[:PER]


async def suggestions(pool, names) -> dict:
    ign: dict[str, set] = {"node": set(), "gateway": set(), "bridge": set()}
    muted = []
    for r in await pool.fetch("SELECT kind, ref_id, until, by_user FROM noise_ignores WHERE until IS NULL OR until > now()"):
        ign[r["kind"]].add(r["ref_id"])
        muted.append({"kind": r["kind"], "id": r["ref_id"], "until": r["until"].isoformat() if r["until"] else None, "by": r["by_user"]})
    from .testnet.catalog import is_test_id
    out: list[dict] = []
    for kind, sql in (("node", NODES_SQL), ("gateway", GWS_SQL), ("bridge", BRS_SQL)):
        rows = [dict(r) for r in await pool.fetch(sql) if kind == "bridge" or not is_test_id(r["id"])]
        out += rank(kind, rows, ign[kind])
    # вече има филтър, който го спира или брои
    active: dict[tuple, dict] = {}
    for f in await pool.fetch("SELECT id::text AS id, mode, match FROM filter_rules WHERE enabled AND factory_key IS NULL"
                              " AND (expires_at IS NULL OR expires_at > now()) AND origin_context ? 'noise'"):
        m = json.loads(f["match"]) if isinstance(f["match"], str) else f["match"]
        for n in m.get("from_nodes") or []:
            active[("node", f"!{int(n):08x}")] = {"id": f["id"], "mode": f["mode"]}
        for g in m.get("gateway_ids") or []:
            active[("gateway", g.lower())] = {"id": f["id"], "mode": f["mode"]}
        for b in m.get("bridge_ids") or []:
            active[("bridge", b)] = {"id": f["id"], "mode": f["mode"]}
    ids = list({x["id"] for x in out if x["kind"] != "bridge"} | {m["id"] for m in muted if m["kind"] != "bridge"})
    nm = await names.many(ids) if ids else {}
    for x in out:
        x["name"] = x.get("name") or (nm.get(x["id"]) or {}).get("title") or x["id"]
        x["filter"] = active.get((x["kind"], x["id"]))
        x.pop("usual", None)
    for m in muted:
        m["name"] = (nm.get(m["id"]) or {}).get("title") or m["id"]
    return {"items": out, "muted": muted, "rule": {"times": MULT, "min": MIN}}


async def make_filter(pool, kind: str, ref: str, action: str, title: str, by: str, *, per_min: int | None = None,
                      channel: str | None = None, portnum: int | None = None, hours: int | None = None) -> str:
    """stop = спира · rate = до N в минута · watch = само брои. Възелът се спира сам, не гейтът, който го чува."""
    m: dict = {"from_nodes": [int(ref[1:], 16)]} if kind == "node" else {"gateway_ids": [ref.lower()]} if kind == "gateway" else {"bridge_ids": [ref]}
    if channel:
        m["channels"] = [channel]
    if portnum is not None:
        m["portnums"] = [portnum]
    word = {"stop": "Спри", "watch": "Брои", "rate": f"До {per_min}/мин"}[action]
    return await pool.fetchval(
        "INSERT INTO filter_rules (name, enabled, mode, stage, priority, match, action, params, origin_context, created_by, expires_at)"
        " VALUES ($1, true, $2, $3, 100, $4::jsonb, $5, $6::jsonb, $7::jsonb, $8, CASE WHEN $9::int IS NULL THEN NULL ELSE now() + make_interval(hours => $9) END)"
        " RETURNING id::text", (f"{word}: {title}" + (f" · {channel}" if channel else ""))[:120],
        "dry_run" if action == "watch" else "enforce", "edge" if kind == "bridge" else "core", json.dumps(m),
        "rate" if action == "rate" else "deny", json.dumps({"per_min": per_min} if action == "rate" else {}),
        json.dumps({"noise": {"kind": kind, "id": ref}}), by, hours)
