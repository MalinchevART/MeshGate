"""№11 API: авто-предложения. Четене (viewer), „Приеми“/„Скрий“ (operator) записват само решението —
действието (филтър, смяна на режим на защита) го прави човекът през собствения му екран и права."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request

from ..analytics.advisor import item_view
from ..security import CurrentUser, audit, require_admin, require_operator, require_viewer

router = APIRouter(prefix="/v1/advisor", tags=["advisor"])


@router.get("")
async def list_advice(request: Request, user: CurrentUser = Depends(require_viewer)):
    pool = request.app.state.pool
    rows = await pool.fetch(
        "SELECT * FROM advisor_items WHERE status = 'open' ORDER BY (severity = 'warn') DESC, last_seen DESC, id")
    adv = request.app.state.advisor
    items = [item_view(r) for r in rows]
    bn = {r["id"]: r["name"] for r in await pool.fetch("SELECT id::text AS id, name FROM bridge_configs")}
    for it in items:      # мостът е име, не uuid; гейтът се именува от резолвера в уеб слоя (EntityChip)
        if it["subject"] and it["subject"]["type"] == "bridge":
            it["subject"]["name"] = bn.get(it["subject"]["id"])
    return {"data": {"items": items, "count": len(rows),
                     "last_run_at": adv.last_run_at.isoformat() if adv.last_run_at else None}}


async def _decide(request: Request, item_id: int, status: str, user: CurrentUser):
    adv = request.app.state.advisor
    if not await adv.decide(item_id, status, user.username):
        raise HTTPException(404, "not_found: съветът не е отворен")
    await audit(request.app.state.pool, user, f"advisor.{status}", "advisor_item", str(item_id), {})
    return {"data": {"id": item_id, "status": status}}


@router.post("/{item_id}/accept")
async def accept(item_id: int, request: Request, user: CurrentUser = Depends(require_operator)):
    """Отбелязва, че човекът е приел съвета (действието е негово; тук само се записва решението)."""
    return await _decide(request, item_id, "accepted", user)


@router.post("/{item_id}/hide")
async def hide(item_id: int, request: Request, user: CurrentUser = Depends(require_operator)):
    return await _decide(request, item_id, "hidden", user)


@router.post("/run")
async def run_now(request: Request, user: CurrentUser = Depends(require_admin)):
    return {"data": await request.app.state.advisor.run_once()}
