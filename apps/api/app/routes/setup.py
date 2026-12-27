"""Журнал на настройката: кои базови стъпки са направени, кога и от кого, и кои остават.

Състоянието се чете от истинските данни, не от отметка на човек. Докато остава базова стъпка, администраторът вижда
списъка при всяко отваряне. Стъпка, която не му трябва, се отлага изрично и това също се записва."""
from __future__ import annotations

import datetime as dt
import json
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from ..security import CurrentUser, audit, get_setting, require_perm, uses_default_password

router = APIRouter(prefix="/v1/setup", tags=["setup"])
KEY = "setup_journal"
BASE = ("password", "source", "packet", "whose", "channels", "notify", "backup")
EXTRA = ("operator", "rescue")
ORDER = BASE + EXTRA


async def facts(request: Request) -> dict[str, bool]:
    """Стъпка → направена ли е. Тестовата мрежа не се брои за настройка."""
    pool = request.app.state.pool
    r = await pool.fetchrow(
        "SELECT EXISTS(SELECT 1 FROM mqtt_credentials WHERE kind IN ('gateway', 'suite') AND username !~* '^tst-' AND username NOT LIKE '%-test')"
        "    OR EXISTS(SELECT 1 FROM bridge_configs WHERE enabled AND remote_host <> 'remote-broker') AS source,"
        " EXISTS(SELECT 1 FROM packets WHERE gateway_node IS NOT NULL AND topic NOT LIKE 'msh/TEST/%' AND topic LIKE 'msh/%') AS packet,"
        " EXISTS(SELECT 1 FROM gateways WHERE owner IS NOT NULL)"
        "    OR EXISTS(SELECT 1 FROM mqtt_credentials WHERE owner IS NOT NULL AND username !~* '^tst-') AS whose,"
        " EXISTS(SELECT 1 FROM known_channels WHERE list_no = 1 AND channel NOT LIKE 'Test%') AS channels,"
        " EXISTS(SELECT 1 FROM notification_channels WHERE enabled AND name NOT LIKE 'TST-%') AS notify,"
        " (SELECT count(*) FROM users WHERE kind = 'human' AND NOT disabled AND role_id <> 'admin') > 0 AS operator,"
        " EXISTS(SELECT 1 FROM super_admin) AS rescue")
    out = {k: bool(v) for k, v in dict(r).items()}
    out["password"] = not await uses_default_password(pool)
    from .. import backup as bk
    d = bk.backup_dir()
    out["backup"] = bool(d and bk.list_backups(d))
    return out


async def journal(request: Request, user: CurrentUser) -> dict:
    pool = request.app.state.pool
    done = await facts(request)
    j = await get_setting(pool, KEY, {})
    seen, skip, log = dict(j.get("seen") or {}), dict(j.get("skip") or {}), list(j.get("log") or [])
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    changed = False
    for k in ORDER:
        if done[k] and k not in seen:
            seen[k] = now
            skip.pop(k, None)
            log.append({"at": now, "step": k, "what": "done", "by": user.username})
            changed = True
        elif not done[k] and k in seen:      # върнала се е назад: паролата е пак начална, каналът е изтрит…
            seen.pop(k)
            log.append({"at": now, "step": k, "what": "undone", "by": None})
            changed = True
    if changed:
        await save(pool, seen, skip, log)
    steps = [{"id": k, "base": k in BASE, "done": done[k], "at": seen.get(k), "skipped": skip.get(k)} for k in ORDER]
    left = [s["id"] for s in steps if s["base"] and not s["done"] and not s["skipped"]]
    return {"steps": steps, "left": left, "log": log[::-1][:60]}


async def save(pool, seen: dict, skip: dict, log: list) -> None:
    await pool.execute("INSERT INTO settings (key, value) VALUES ($1, $2::jsonb)"
                       " ON CONFLICT (key) DO UPDATE SET value = $2::jsonb, updated_at = now()",
                       KEY, json.dumps({"seen": seen, "skip": skip, "log": log[-200:]}))


@router.get("")
async def get_setup(request: Request, user: CurrentUser = Depends(require_perm("admin", "configure"))):
    return {"data": await journal(request, user)}


class StepIn(BaseModel):
    action: Literal["skip", "remind"]


@router.post("/{step}")
async def put_step(step: str, body: StepIn, request: Request, user: CurrentUser = Depends(require_perm("admin", "configure"))):
    """„Не ми трябва“ спира напомнянето за стъпката, „Напомняй“ го връща. Паролата не може да се отложи."""
    if step not in ORDER:
        raise HTTPException(status_code=404, detail="not_found: няма такава стъпка")
    if step == "password" and body.action == "skip":
        raise HTTPException(status_code=409, detail="conflict: началната парола трябва да се смени")
    pool = request.app.state.pool
    j = await get_setting(pool, KEY, {})
    seen, skip, log = dict(j.get("seen") or {}), dict(j.get("skip") or {}), list(j.get("log") or [])
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    if body.action == "skip":
        skip[step] = {"at": now, "by": user.username}
    else:
        skip.pop(step, None)
    log.append({"at": now, "step": step, "what": body.action, "by": user.username})
    await save(pool, seen, skip, log)
    await audit(pool, user, "setup.step", "setup", step, {"action": body.action})
    return {"data": await journal(request, user)}
