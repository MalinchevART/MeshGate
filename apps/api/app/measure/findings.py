"""Общото на „досиетата“ (measure_findings): записване, четене, роли и обхват."""
from __future__ import annotations

import json
from typing import Mapping, Sequence

from ..names import ROLE_NAMES
from ..testnet.catalog import ID_PREFIX

_ROLE_NUM = {v: k for k, v in ROLE_NAMES.items()}
_LO = int(ID_PREFIX[1:].ljust(8, "0"), 16)
_HI = int(ID_PREFIX[1:].ljust(8, "f"), 16)


def node_scope(test: bool) -> str:
    """Тестовата мрежа (!7e57xxxx) никога не влиза в живите находки, и обратно."""
    if test:
        return f"(mesh_from BETWEEN {_LO} AND {_HI} AND gateway_id LIKE '{ID_PREFIX}%')"
    return f"(mesh_from NOT BETWEEN {_LO} AND {_HI} AND gateway_id NOT LIKE '{ID_PREFIX}%')"


def scope_gw(test: bool) -> str:
    """Само гейтът: за въпроси дали той изобщо праща."""
    return f"gateway_id {'' if test else 'NOT '}LIKE '{ID_PREFIX}%'"


def role_num(v) -> int | None:
    """Ролята в регистъра е число или името ѝ (JSON гейтове)."""
    if v is None or v == "":
        return None
    try:
        return int(v)
    except (TypeError, ValueError):
        return _ROLE_NUM.get(str(v).upper())


async def roles_of(pool) -> dict[int, int | None]:
    rows = await pool.fetch("SELECT node_id, role::text AS role FROM node_registry WHERE role IS NOT NULL")
    out = {}
    for r in rows:
        try:
            out[int(r["node_id"].lstrip("!"), 16)] = role_num(r["role"])
        except ValueError:
            continue
    return out


async def save(pool, kind: str, items: Sequence[Mapping], meta: Mapping) -> int:
    async with pool.acquire() as conn:
        async with conn.transaction():
            await conn.execute("DELETE FROM measure_findings WHERE kind = $1", kind)
            await conn.executemany(
                "INSERT INTO measure_findings (kind, subject, rank, data) VALUES ($1,$2,$3,$4::jsonb)",
                [(kind, i["subject"], float(i["rank"]), json.dumps(i, ensure_ascii=False)) for i in items])
            await conn.execute(
                "INSERT INTO measure_meta (kind, data) VALUES ($1,$2::jsonb)"
                " ON CONFLICT (kind) DO UPDATE SET data = EXCLUDED.data, computed_at = now()",
                kind, json.dumps(dict(meta), ensure_ascii=False))
    return len(items)


def _js(v):
    return json.loads(v) if isinstance(v, str) else v


async def load(pool, kind: str, subject: str | None = None, limit: int = 200) -> tuple[list[dict], dict | None, str | None]:
    rows = await pool.fetch(
        "SELECT data FROM measure_findings WHERE kind = $1 AND ($2::text IS NULL OR subject = $2)"
        " ORDER BY rank DESC, subject LIMIT $3", kind, subject, limit)
    m = await pool.fetchrow("SELECT data, computed_at FROM measure_meta WHERE kind = $1", kind)
    return [_js(r["data"]) for r in rows], (_js(m["data"]) if m else None), (m["computed_at"].isoformat() if m else None)
