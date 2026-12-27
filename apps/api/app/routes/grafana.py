"""Ф16b: вграден Grafana (по образеца на n8n). ОПЦИОНАЛЕН компонент (compose
профил `grafana`, изключен по подразбиране). MeshGate само показва дали
отговаря — никога 500, ако не работи."""
import httpx
from fastapi import APIRouter, Depends, Request

from ..readcache import cached_read
from ..config import settings
from ..security import CurrentUser, require_viewer

router = APIRouter(prefix="/v1/integrations/grafana", tags=["grafana"])
UI_URL = "/grafana/"


async def _probe(base: str) -> tuple[bool, str | None]:
    """(reachable, version) от публичния /grafana/api/health (подпапка)."""
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(2.0), verify=False) as c:
            r = await c.get(base + "/grafana/api/health")
            if r.status_code != 200:
                return False, None
            try:
                return True, (r.json().get("version") or None)
            except ValueError:
                return True, None
    except Exception:
        return False, None


@router.get("/status")
@cached_read("grafana-status", ttl=10, stale=60)
async def grafana_status(request: Request, user: CurrentUser = Depends(require_viewer)):   # само „работи ли“ и адрес — нищо тайно
    reachable, version = await _probe(settings().grafana_internal_url.rstrip("/"))
    return {"data": {"enabled": reachable, "reachable": reachable, "version": version,
                     "url": UI_URL, "state": "ok" if reachable else "disabled"}}
