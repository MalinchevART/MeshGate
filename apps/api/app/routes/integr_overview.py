"""Интеграции на един поглед: всичко, което може да се свърже с MeshGate, и дали наистина е свързано.

Състояния (само по живи данни, никога по „включено е в настройките“):
  ok — работи · wait — настроено е, но другата страна още не се е обадила · bad — беше настроено и не работи
  off — не е настроено · plan — предстои (второ ядро, втори сървър): вижда се като заготовка, без бутон."""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from .. import modules
from ..endpoints.local_bridge import PRODUCTS
from ..readcache import cached_read
from ..security import CurrentUser, audit, require_perm, require_viewer, uses_default_password
from .center import _control, _control_row
from .endpoints import _connected_users
from .grafana import grafana_status
from .ha import ha_connected
from .n8n import N8N_TOKEN_NAME, n8n_status

router = APIRouter(prefix="/v1/integrations/overview", tags=["integrations"])


def state_of(total: int, alive: int) -> str:
    """Нищо → не е настроено; поне едно работи → работи; има, но мълчи → чака."""
    return "off" if not total else "ok" if alive else "wait"


@router.get("")
@cached_read("integr-overview", ttl=5, stale=30)
async def overview(request: Request, user: CurrentUser = Depends(require_viewer)):
    st = request.app.state
    pool = st.pool

    async def broker():
        try:
            return await st.adapter.status()
        except Exception:
            return None

    brk, users, ha_on, n8, gf = await asyncio.gather(
        broker(), _connected_users(request), ha_connected(request), n8n_status(request, user), grafana_status(request, user))
    n8, gf = n8["data"], gf["data"]
    f = await pool.fetchrow(
        "SELECT (SELECT count(*) FROM gateways WHERE trust = 'trusted') AS own,"
        " (SELECT count(*) FROM gateways WHERE trust = 'trusted' AND last_heard > now() - interval '1 hour') AS own_live,"
        " (SELECT count(*) FROM bridge_configs WHERE role IS DISTINCT FROM 'peer') AS br,"
        " (SELECT count(*) FROM bridge_configs WHERE role IS DISTINCT FROM 'peer' AND enabled AND health = 'up') AS br_up,"
        " (SELECT count(*) FROM bridge_configs WHERE role = 'peer') AS peer,"
        " (SELECT count(*) FROM bridge_configs WHERE role = 'peer' AND enabled AND health = 'up') AS peer_up,"
        " (SELECT count(*) FROM notification_channels) AS ch, (SELECT count(*) FROM notification_channels WHERE enabled) AS ch_on,"
        " (SELECT array_agg(DISTINCT kind) FROM notification_channels WHERE enabled) AS ch_kinds,"
        " (SELECT count(*) FROM notification_channels WHERE kind = 'telegram') AS tg,"
        " (SELECT count(*) FROM notification_channels WHERE kind = 'telegram' AND enabled) AS tg_on,"
        " (SELECT count(*) FROM users WHERE kind = 'human' AND NOT disabled) AS people,"
        " (SELECT count(*) FROM super_admin) AS super,"
        " (SELECT count(*) FROM api_tokens WHERE name = $1) AS n8t,"
        " (SELECT count(*) FROM packets WHERE ts > now() - interval '1 hour') AS pk", N8N_TOKEN_NAME)
    suite: dict[str, list[str]] = {}
    for r in await pool.fetch("SELECT product, username FROM mqtt_credentials WHERE kind = 'suite' AND username IS NOT NULL"):
        suite.setdefault(r["product"], []).append(r["username"])

    items: list[dict] = []

    def add(iid: str, state: str, n: int | None = None, of: int | None = None, **more) -> None:
        items.append({"id": iid, "state": state, "n": n, "of": of, **more})

    add("gateway", state_of(f["own"], f["own_live"]), f["own_live"], f["own"])
    for p in PRODUCTS:
        mine = suite.get(p, [])
        live = [u for u in mine if users is not None and u in users]
        add(p, state_of(len(mine), len(live)), len(live), len(mine))
    add("meshgate", state_of(f["peer"], f["peer_up"]), f["peer_up"], f["peer"])
    nm = _control(await _control_row(pool))
    add("nm", "off" if not nm else "ok" if nm["online"] else "bad")
    add("bridge", state_of(f["br"], f["br_up"]), f["br_up"], f["br"])
    ha = st.ha
    add("ha", ("ok" if ha_on else "wait") if ha.enabled else "off", len(ha.entities) if ha.enabled else None)
    add("n8n", {"ok": "ok" if f["n8t"] else "wait", "unreachable": "bad"}.get(n8["state"], "off"), url=n8["url"] if n8["reachable"] else None)
    add("grafana", "ok" if gf["reachable"] else "off", url=gf["url"] if gf["reachable"] else None)
    add("telegram", state_of(f["tg"], f["tg_on"]), f["tg_on"], f["tg"])
    add("notify", state_of(f["ch"], f["ch_on"]), f["ch_on"], f["ch"], kinds=list(f["ch_kinds"] or []))
    add("password", "wait" if await uses_default_password(pool) else "ok")
    add("users", "ok" if f["people"] > 1 else "off", f["people"])
    add("super", "ok" if f["super"] else "off")
    return {"data": {
        "core": {"up": bool(brk and brk.get("node_up")), "clients": (brk or {}).get("connections"), "rate": (brk or {}).get("received_msg_rate"), "packets_1h": f["pk"]},
        "items": items, "planned": ["core2", "link", "web2"]}}


class ModuleIn(BaseModel):
    on: bool


@router.put("/modules/{mid}")
async def put_module(mid: str, body: ModuleIn, request: Request, user: CurrentUser = Depends(require_perm("integrations", "configure"))):
    """Отметката „ползвам го“: показва или скрива програмата в менютата и в хъба. Самата програма не се пипа."""
    if mid not in modules.MODULES:
        raise HTTPException(status_code=404, detail="unknown_module")
    pool = request.app.state.pool
    before = mid in await modules.current(pool)
    now = await modules.set_module(pool, mid, body.on)
    await audit(pool, user, "integration.module", "module", mid, {"before": before, "after": body.on})
    return {"data": {"modules": now}}
