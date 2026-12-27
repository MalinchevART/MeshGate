"""Ф4: PREVIEW на правило от packet_obs — „колко щеше да спре, кого засяга,
колко от това е единствено копие". Една SQL заявка върху ушите (≤48 ч, дяловете
по ден се режат по `day`)."""

from __future__ import annotations

from .match import MeshMatch

MAX_HOURS = 48
ZERO_UUID = "00000000-0000-0000-0000-000000000000"


def _hit_sql(m: MeshMatch, args: list) -> tuple[str, list[str]]:
    """MeshMatch → SQL условие върху packet_obs; args се допълва."""
    conds: list[str] = []
    ignored: list[str] = []

    def arg(v) -> str:
        args.append(v)
        return f"${len(args)}"

    if m.bridge_ids:
        conds.append(f"coalesce(bridge_id::text, 'direct') = ANY({arg(list(m.bridge_ids))}::text[])")
    if m.gateway_ids:
        conds.append(f"lower(gateway_id) = ANY({arg(list(m.gateway_ids))}::text[])")
    if m.channels:
        conds.append(f"channel = ANY({arg(list(m.channels))}::text[])")
    if m.channels_not:
        conds.append(f"channel IS NOT NULL AND NOT (channel = ANY({arg(list(m.channels_not))}::text[]))")
    if m.portnums:
        conds.append(f"portnum = ANY({arg(list(m.portnums))}::int[])")
    if m.from_nodes:
        conds.append(f"mesh_from = ANY({arg(list(m.from_nodes))}::bigint[])")
    hops = "(hop_start > 0 AND hop_limit IS NOT NULL AND hop_limit <= hop_start"
    if m.min_hops is not None:
        conds.append(f"{hops} AND hop_start - hop_limit >= {arg(m.min_hops)}::int)")
    if m.max_hops is not None:
        conds.append(f"{hops} AND hop_start - hop_limit <= {arg(m.max_hops)}::int)")
    if m.size_gt is not None:
        conds.append(f"size > {arg(m.size_gt)}::int")
    if m.gw_score_lt is not None:
        conds.append("gateway_id IN (SELECT subject FROM gw_scores WHERE subject_type = 'gateway'"
                     f" AND score IS NOT NULL AND score < {arg(m.gw_score_lt)}::int)")
    if m.gw_score_gt is not None:
        conds.append("gateway_id IN (SELECT subject FROM gw_scores WHERE subject_type = 'gateway'"
                     f" AND score IS NOT NULL AND score > {arg(m.gw_score_gt)}::int)")
    if m.source_kind == "direct":
        conds.append("bridge_id IS NULL")
    elif m.source_kind == "bridge":
        conds.append("bridge_id IS NOT NULL")
    elif m.source_kind == "iot":
        conds.append("false")
    if m.to is not None:
        ignored.append("to")
    if m.topics:
        ignored.append("topics")
    return (" AND ".join(conds) if conds else "true"), ignored


async def compute_preview(pool, m: MeshMatch, hours: int = 24) -> dict:
    """Числата за 1 ч и 24 ч (hours ≤ 48 е най-големият прозорец).

    - would_stop_*: съобщения (сума на copies) на съвпадащите уши, първи път
      чути в прозореца — същото, което ще брои `hits` на правилото;
    - unique_loss_*: пакети (подател,id), чиито ВСИЧКИ уши съвпадат — никое
      друго копие не би оцеляло;
    - гейтове/мостове/възли — разнообразието на съвпадащите уши (24 ч)."""
    args: list = []
    hit, ignored = _hit_sql(m, args)
    n = len(args)
    row = await pool.fetchrow(
        f"""
        WITH m AS (
          SELECT mesh_from, packet_id, gateway_id, bridge_id, channel, first_ts, copies,
                 ({hit}) AS hit
            FROM packet_obs
           WHERE day >= ((now() - interval '24 hours') AT TIME ZONE 'UTC')::date
             AND first_ts > now() - interval '24 hours'
        ), pk AS (
          SELECT mesh_from, packet_id, bool_and(hit) AS all_hit,
                 min(first_ts) FILTER (WHERE hit) AS hit_ts
            FROM m GROUP BY 1, 2
        )
        SELECT
          (SELECT coalesce(sum(copies) FILTER (WHERE hit AND first_ts > now() - interval '1 hour'), 0)::bigint FROM m) AS s1,
          (SELECT coalesce(sum(copies) FILTER (WHERE hit), 0)::bigint FROM m) AS s24,
          (SELECT count(*) FILTER (WHERE all_hit AND hit_ts > now() - interval '1 hour') FROM pk) AS u1,
          (SELECT count(*) FILTER (WHERE all_hit AND hit_ts IS NOT NULL) FROM pk) AS u24,
          (SELECT count(DISTINCT (mesh_from, packet_id)) FILTER (WHERE hit) FROM m) AS pk24,
          (SELECT coalesce(array_agg(DISTINCT gateway_id), '{{}}') FROM m WHERE hit) AS gws,
          (SELECT coalesce(array_agg(DISTINCT bridge_id::text) FILTER (WHERE bridge_id IS NOT NULL), '{{}}') FROM m WHERE hit) AS brs,
          (SELECT bool_or(bridge_id IS NULL) FROM m WHERE hit) AS has_direct,
          (SELECT count(DISTINCT mesh_from) FROM m WHERE hit) AS nodes,
          (SELECT coalesce(array_agg(DISTINCT channel) FILTER (WHERE channel IS NOT NULL), '{{}}') FROM m WHERE hit) AS chans
        """,
        *args,
    )
    gws = list(row["gws"])
    names: dict[str, str] = {}
    if gws:
        for r in await pool.fetch(
            "SELECT node_id, coalesce(short_name, long_name) AS nm FROM node_registry"
            " WHERE node_id = ANY($1::text[])", [g.lower() for g in gws]):
            if r["nm"]:
                names[r["node_id"]] = r["nm"]
    bnames: dict[str, str] = {}
    if row["brs"]:
        for r in await pool.fetch(
                "SELECT id::text AS id, name FROM bridge_configs WHERE id::text = ANY($1::text[])",
                list(row["brs"])):
            bnames[r["id"]] = r["name"]
    top_nodes = [
        {"node": f"!{r['mesh_from']:08x}", "messages": int(r["n"])}
        for r in await pool.fetch(
            f"""SELECT mesh_from, sum(copies)::bigint AS n FROM packet_obs
                 WHERE day >= ((now() - interval '24 hours') AT TIME ZONE 'UTC')::date
                   AND first_ts > now() - interval '24 hours' AND ({hit})
                 GROUP BY mesh_from ORDER BY n DESC LIMIT 10""", *args)
    ]
    return {
        "would_stop_1h": int(row["s1"]), "would_stop_24h": int(row["s24"]),
        "unique_loss_1h": int(row["u1"]), "unique_loss_24h": int(row["u24"]),
        "packets_24h": int(row["pk24"]),
        "gateways": [{"gateway_id": g, "name": names.get(g.lower())} for g in sorted(gws)],
        "bridges": [{"id": b, "name": bnames.get(b, b)} for b in row["brs"]]
                   + ([{"id": "direct", "name": "директно"}] if row["has_direct"] else []),
        "nodes": int(row["nodes"]), "top_nodes": top_nodes,
        "channels": sorted(row["chans"]),
        "ignored_fields": ignored,
        "basis": "packet_obs, последните 24 ч (съобщения = сума на copies; единствено копие = всички уши на пакета съвпадат)",
    }
