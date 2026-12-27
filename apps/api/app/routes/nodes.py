"""Ф0b: /v1/nodes/{id}/… — имена и локален прякор (alias) на един възел."""

import re

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from ..names import normalize_name, resolve_entry, truncate_graphemes
from ..security import CurrentUser, audit, require_operator, require_viewer

router = APIRouter(prefix="/v1/nodes", tags=["nodes"])

NODE_RE = re.compile(r"^![0-9a-f]{1,8}$")
ALIAS_MAX_BYTES = 48


def _node(node_id: str) -> str:
    nid = node_id.strip().lower()
    if not NODE_RE.match(nid):
        raise HTTPException(status_code=422, detail="bad_node_id")
    return nid


@router.get("/{node_id}/names")
async def node_names_detail(node_id: str, request: Request,
                            user: CurrentUser = Depends(require_viewer)):
    """Текущо име (с качество/източник/алиас) + цялата история със суровите
    имена, гейта и броя наблюдения."""
    nid = _node(node_id)
    pool = request.app.state.pool
    reg = await pool.fetchrow("SELECT * FROM node_registry WHERE node_id = $1", nid)
    hist = await pool.fetch(
        "SELECT long_name, short_name, long_raw, short_raw, valid_from, valid_to,"
        " source, gateway_id, hw_model, role, seen_count, last_seen, pubkey_fp"
        " FROM node_names_history WHERE node_id = $1 ORDER BY valid_from DESC, id DESC"
        " LIMIT 200", nid)
    cur = resolve_entry(nid, dict(reg) if reg else None)
    cur.update({
        "name_source": reg["name_source"] if reg else None,
        "long_name_bytes": reg["long_name_bytes"] if reg else None,
        "last_name_at": reg["last_name_at"].isoformat() if reg and reg["last_name_at"] else None,
        "hw_model": reg["hw_model"] if reg else None,
        "role": reg["role"] if reg else None,
        "pubkey_fp": reg["pubkey_fp"] if reg else None,
    })
    return {"data": {
        "node": nid, "current": cur,
        "history": [
            {"long_name": h["long_name"], "short_name": h["short_name"],
             "long_raw": h["long_raw"], "short_raw": h["short_raw"],
             "valid_from": h["valid_from"].isoformat(),
             "valid_to": h["valid_to"].isoformat() if h["valid_to"] else None,
             "source": h["source"], "gateway_id": h["gateway_id"],
             "hw_model": h["hw_model"], "role": h["role"],
             "seen_count": h["seen_count"],
             "last_seen": h["last_seen"].isoformat() if h["last_seen"] else None,
             "pubkey_fp": h["pubkey_fp"]}
            for h in hist
        ],
    }}


class AliasIn(BaseModel):
    alias: str | None = None


@router.put("/{node_id}/alias")
async def set_alias(node_id: str, body: AliasIn, request: Request,
                    user: CurrentUser = Depends(require_operator)):
    """Локален прякор. Никога не отива в mesh. Празно/null го изтрива."""
    nid = _node(node_id)
    alias, _dirty = normalize_name(body.alias)
    if alias is not None:
        alias = truncate_graphemes(alias, ALIAS_MAX_BYTES)
    pool = request.app.state.pool
    await pool.execute(
        "INSERT INTO node_registry (node_id, alias) VALUES ($1, $2)"
        " ON CONFLICT (node_id) DO UPDATE SET alias = EXCLUDED.alias, updated_at = now()",
        nid, alias)
    await audit(pool, user, "node.alias", "node", nid, {"alias": alias})
    names = getattr(request.app.state, "names", None)
    if names is not None:
        names.invalidate()
    return {"data": {"node": nid, "alias": alias}}
