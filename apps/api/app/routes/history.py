"""№17: дълга история (24ч / 30д / 365д) — само четене от агрегатите, не от packet_obs."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from .. import history as H
from ..security import CurrentUser, require_viewer

router = APIRouter(prefix="/v1/history", tags=["history"])

Period = Query("24h", pattern="^(24h|30d|365d)$")


@router.get("/network")
async def network(request: Request, period: str = Period, user: CurrentUser = Depends(require_viewer)):
    return {"data": await H.network(request.app.state.pool, period)}


@router.get("/nodes/{node_id}")
async def node(node_id: str, request: Request, period: str = Period,
               user: CurrentUser = Depends(require_viewer)):
    num = H.node_num(node_id)
    if num is None:
        raise HTTPException(status_code=422, detail="bad_node_id")
    return {"data": await H.node(request.app.state.pool, num, period)}


@router.get("/gateways/{gw}")
async def gateway(gw: str, request: Request, period: str = Period,
                  user: CurrentUser = Depends(require_viewer)):
    return {"data": await H.gateway(request.app.state.pool, gw.strip().lower(), period)}
