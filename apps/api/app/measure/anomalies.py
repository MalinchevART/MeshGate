"""Аномалии на измервателния уред (kind gateway_deaf). Свой жизнен цикъл върху net_anomalies —
AnalyticsEngine затваря само своите видове (виж D.KINDS), така че тук не се бърка с него."""
from __future__ import annotations

import json
import logging
import time
from typing import Callable

from ..analytics import detectors as D

log = logging.getLogger("meshgate.measure.anomalies")

KINDS = ("gateway_deaf",)
TH = {"quiet_s": 6 * 3600, "resolve_cooldown_s": 6 * 3600}


async def apply(pool, findings: list[D.Finding], on_transition: Callable | None = None, kinds=KINDS) -> dict:
    opened, resolved = [], []
    now = time.time()
    async with pool.acquire() as conn:
        async with conn.transaction():
            act = await conn.fetch(
                "SELECT id, kind, subject, status, extract(epoch FROM last_ts) AS lt FROM net_anomalies"
                " WHERE status <> 'resolved' AND kind = ANY($1::text[])", list(kinds))
            active = {(r["kind"], r["subject"]): {"id": r["id"], "status": r["status"]} for r in act}
            last = {(r["kind"], r["subject"]): float(r["lt"]) for r in act}
            manual = {(r["kind"], r["subject"]) for r in await conn.fetch(
                "SELECT kind, subject FROM net_anomalies WHERE status = 'resolved' AND resolved_by IS NOT NULL"
                " AND kind = ANY($2::text[]) AND resolved_at > now() - make_interval(secs => $1::float)",
                float(TH["resolve_cooldown_s"]), list(kinds))}
            plan = D.plan_anomalies(active, findings, manual, last, now, TH)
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
                    "UPDATE net_anomalies SET score=$2, window_s=$3, details=$4::jsonb, explain=$5, culprit=$6::jsonb,"
                    " last_ts=now() WHERE id=$1", rid, f.score, f.window_s,
                    json.dumps(f.details, ensure_ascii=False, default=str), f.explain, json.dumps(f.culprit, ensure_ascii=False))
            if plan["resolve"]:
                rows = await conn.fetch(
                    "UPDATE net_anomalies SET status='resolved', resolved_at=now(), resolved_by=NULL"
                    " WHERE id = ANY($1::bigint[]) AND status <> 'resolved'"
                    " RETURNING id, kind, subject, score, explain, status, culprit", plan["resolve"])
                for r in rows:
                    cul = r["culprit"]
                    resolved.append({"id": r["id"], "kind": r["kind"], "subject": r["subject"], "score": float(r["score"]),
                                     "explain": r["explain"], "status": r["status"],
                                     "culprit": json.loads(cul) if isinstance(cul, str) else cul})
    if on_transition is not None and (opened or resolved):
        try:
            on_transition(opened, resolved)
        except Exception:
            log.exception("measure: on_transition")
    return {"opened": len(opened), "resolved": len(resolved)}
