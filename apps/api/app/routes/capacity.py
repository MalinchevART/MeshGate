"""№30: /v1/admin/capacity — „Запас“ (диск, памет, дни история) и профил на хоста (рестартираща част е в deploy/)."""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from .. import capacity, security
from ..config import HOST_PROFILES, settings
from ..security import CurrentUser, audit, require_perm

router = APIRouter(prefix="/v1/admin/capacity", tags=["capacity"])


@router.get("")
async def get_capacity(request: Request, user: CurrentUser = Depends(require_perm("admin", "view"))):
    pool = request.app.state.pool
    cur = await security.get_setting(pool, "retention", {})
    s = settings()
    days = int(cur["packets_days"]) if str(cur.get("packets_days", "")).isdigit() else s.retention_packets
    snap = await capacity.snapshot(pool, days)
    prof = s.meshgate_profile if s.meshgate_profile in HOST_PROFILES else "standard"
    return {"data": {**snap, "profile": prof, "profile_label": HOST_PROFILES[prof]["label"],
                     "profiles": {k: {"label": v["label"], "retention": v["retention"], "docker": v["docker"]} for k, v in HOST_PROFILES.items()}}}


class ApplyBody(BaseModel):
    profile: str


@router.post("/apply-retention")
async def apply_retention(body: ApplyBody, request: Request, user: CurrentUser = Depends(require_perm("admin", "configure"))):
    if body.profile not in HOST_PROFILES:
        raise HTTPException(status_code=422, detail="validation_failed: непознат профил")
    vals = HOST_PROFILES[body.profile]["retention"]
    pool = request.app.state.pool
    cur = await security.get_setting(pool, "retention", {})
    if body.profile == "standard":
        for k in HOST_PROFILES["rpi5"]["retention"]:
            cur.pop(k, None)                                   # връщане към стойностите по подразбиране
    cur.update(vals)
    await pool.execute("INSERT INTO settings (key, value) VALUES ('retention', $1::jsonb)"
                       " ON CONFLICT (key) DO UPDATE SET value = $1::jsonb, updated_at = now()", json.dumps(cur))
    await audit(pool, user, "capacity.apply_retention", "settings", "retention", {"profile": body.profile, "retention": vals})
    return {"data": {"applied": body.profile, "retention": vals}}
