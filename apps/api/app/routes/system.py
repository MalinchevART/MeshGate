from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from ..config import settings
from ..readcache import cached_read
from ..security import CurrentUser, audit, require_admin, require_viewer

router = APIRouter(prefix="/v1/system", tags=["system"])


@router.get("/health")
async def health(request: Request):
    state = request.app.state
    components = {}
    try:
        await state.pool.fetchval("SELECT 1")
        components["postgres"] = "ok"
    except Exception:
        components["postgres"] = "down"
    try:
        await state.adapter.status()
        components["broker"] = "ok"
    except Exception:
        components["broker"] = "down"
    components["ingestion"] = "ok" if state.ingest.healthy else "down"
    components["bridge"] = "ok" if state.bridge.healthy() else "down"
    data: dict = {"components": components}
    sh_status = "ok"
    try:  # №2: разширено здраве (числа и проверки; без тайни, безопасно за публичния /health)
        from .. import security as _sec, selfhealth
        m = await selfhealth.collect(state, getattr(state, "health_prev", None))
        checks = selfhealth.evaluate(m, await _sec.get_setting(state.pool, "selfhealth", {}))
        sh_status = selfhealth.overall(checks)
        data.update(checks=checks, metrics={
            "ingest_lag_s": m["ingest_lag_s"], "dropped_total": m["dropped_total"],
            "disk": m["disk"], "db_bytes": m["db_bytes"], "partitions": m["partitions"],
            "backup_age_s": m["backup"]["age_s"]})
    except Exception:
        data["checks"] = []
    overall = "ok" if all(v == "ok" for v in components.values()) and sh_status != "crit" else "degraded"
    data["status"] = overall
    return {"data": data}


@router.get("/name")
async def server_name():
    """Името на този сървър („DevOps“) — вижда се и преди входа, за да се знае къде влизаш. Празно = основният."""
    return {"data": {"name": settings().meshgate_server_name.strip()[:24]}}


@router.get("/openapi.json", include_in_schema=False)
async def openapi_json(request: Request, user: CurrentUser = Depends(require_admin)):
    return request.app.openapi()


@router.get("/status")
@cached_read("system-status", ttl=5, stale=5)
async def status(request: Request, user: CurrentUser = Depends(require_viewer)):
    state = request.app.state
    broker = None
    try:
        broker = await state.adapter.status()
    except Exception:
        pass
    packets_count = await state.pool.fetchval("SELECT count(*) FROM packets")
    devices_count = await state.pool.fetchval("SELECT count(*) FROM devices")
    return {
        "data": {
            "app": "meshgate",
            "phase": "0-mvp",
            "broker": broker,
            "packets_total": packets_count,
            "devices_total": devices_count,
            "bridges": state.bridge.summary(),
        }
    }


# ---------- Т36 срез 2 (ADR-007): PSK ключове по канал -----------------------

@router.get("/psk")
async def get_psk(request: Request, user: CurrentUser = Depends(require_admin)):
    """Списък на каналите с въведен ключ — БЕЗ самите ключове (само
    форма/дължина, за да личи какво е въведено). Стойностите не се показват."""
    pool = request.app.state.pool
    row = await pool.fetchrow("SELECT value FROM settings WHERE key='psk'")
    cfg: dict = {}
    if row is not None:
        import json as _json
        try:
            cfg = _json.loads(row["value"]) if isinstance(row["value"], str) else row["value"]
        except (ValueError, TypeError):
            cfg = {}
    channels = {
        ch: {"length": len(v or ""), "one_byte": isinstance(v, str) and len(v) <= 8}
        for ch, v in (cfg or {}).items() if isinstance(ch, str)
    }
    ingest = getattr(request.app.state, "ingest", None)
    return {"data": {"channels": channels,
                     "default_enabled": bool(getattr(ingest, "psk_default_enabled", True)),
                     "default_channels": list(getattr(ingest, "psk_defaults", []))}}


class PskIn(BaseModel):
    channels: dict[str, str | None] = {}
    default_enabled: bool | None = None   # П4: фабричен AQ== за стандартните пресети


@router.put("/psk")
async def put_psk(body: PskIn, request: Request,
                  user: CurrentUser = Depends(require_admin)):
    """Запис на PSK ключове по канал (base64; празно/None = премахни).
    Влизат в сила НА ЖИВО (ingest презарежда картата без рестарт).
    Стойностите не се връщат в отговора и не се логват."""
    import json as _json
    pool = request.app.state.pool
    row = await pool.fetchrow("SELECT value FROM settings WHERE key='psk'")
    cfg: dict = {}
    if row is not None:
        try:
            cfg = _json.loads(row["value"]) if isinstance(row["value"], str) else dict(row["value"])
        except (ValueError, TypeError):
            cfg = {}
    for ch, v in body.channels.items():
        if v is None or not v.strip():
            cfg.pop(ch, None)
        else:
            cfg[ch] = v.strip()
    await pool.execute(
        "INSERT INTO settings (key, value) VALUES ('psk', $1::jsonb)"
        " ON CONFLICT (key) DO UPDATE SET value = $1::jsonb",
        _json.dumps(cfg))
    if body.default_enabled is not None:
        await pool.execute(
            "INSERT INTO settings (key, value) VALUES ('psk_default_enabled', $1::jsonb)"
            " ON CONFLICT (key) DO UPDATE SET value = $1::jsonb", _json.dumps(body.default_enabled))
    ingest = getattr(request.app.state, "ingest", None)
    if ingest is not None:
        await ingest.load_psk_map(cfg, body.default_enabled)  # торбата се пресъбира
    await audit(pool, user, "system.psk", "settings", "psk",
                {"channels": sorted(cfg.keys())})
    return {"data": {"channels": sorted(cfg.keys())}}


# ---------- торба с ключове: свои PSK ключове (psk_extra) -----------------------

def _mask_key(b64: str) -> str:
    return (b64[:2] + "…") if b64 else ""


def _validate_extra_key(b64: str) -> int:
    """base64 → дължина в байтове; 1 (индекс) / 16 / 32 са допустими."""
    import base64 as _b64
    try:
        raw = _b64.b64decode(b64.strip(), validate=True)
    except Exception:
        raise HTTPException(422, "ключът не е валиден base64")
    if len(raw) not in (1, 16, 32):
        raise HTTPException(422, f"дължина {len(raw)} байта — допустими са 1, 16 или 32")
    return len(raw)


async def _read_json_setting(pool, key: str, default):
    import json as _json
    row = await pool.fetchrow("SELECT value FROM settings WHERE key=$1", key)
    if row is None:
        return default
    try:
        v = _json.loads(row["value"]) if isinstance(row["value"], str) else row["value"]
    except (ValueError, TypeError):
        return default
    return default if v is None else v


@router.get("/psk-keys")
async def get_psk_keys(request: Request, user: CurrentUser = Depends(require_admin)):
    """Свои ключове без чистия ключ (име, бележка, маска, дължина, колко
    пакета е отворил) + превключвател на фабричния + отчет на торбата."""
    pool = request.app.state.pool
    extra = await _read_json_setting(pool, "psk_extra", [])
    ingest = getattr(request.app.state, "ingest", None)
    bag = getattr(ingest, "key_bag", None)
    hits = dict(getattr(bag, "key_hits", {}) or {})
    keys = []
    for e in extra if isinstance(extra, list) else []:
        try:
            ln = _validate_extra_key(e["key"])
        except Exception:
            ln = 0
        keys.append({"name": e.get("name", ""), "note": e.get("note", ""),
                     "mask": _mask_key(e.get("key", "")), "length": ln,
                     "opened": hits.get(e.get("name", ""), 0)})
    channels = []
    if bag is not None:
        for ch, nm in bag.channel_key.items():
            channels.append({"channel": ch, "key": nm, "opened": bag.channel_hits.get(ch, 0)})
        channels.sort(key=lambda c: -c["opened"])
    return {"data": {
        "keys": keys, "channels": channels,
        "default_enabled": bool(getattr(ingest, "psk_default_enabled", True)),
        "stats": bag.stats() if bag is not None else {},
        "try_limit": await _read_json_setting(pool, "psk_try_limit", 8),
        "closed_minutes": await _read_json_setting(pool, "psk_closed_minutes", 30)}}


class PskExtraKey(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    key: str | None = None        # None/празно при PUT = запази стария ключ със същото име
    note: str = Field(default="", max_length=200)


class PskKeysIn(BaseModel):
    keys: list[PskExtraKey] = Field(default=[], max_length=50)
    default_enabled: bool | None = None
    try_limit: int | None = Field(default=None, ge=1, le=64)
    closed_minutes: int | None = Field(default=None, ge=0, le=1440)


@router.put("/psk-keys")
async def put_psk_keys(body: PskKeysIn, request: Request,
                       user: CurrentUser = Depends(require_admin)):
    """Замества целия списък свои ключове. Ключ без стойност запазва съхранения
    със същото име. Ключовете се пазят в settings като 'psk' (чист base64 в
    jsonb — като ключовете по канал); не се връщат и не се логват."""
    import json as _json
    pool = request.app.state.pool
    old = {e.get("name"): e.get("key") for e in
           (await _read_json_setting(pool, "psk_extra", [])) if isinstance(e, dict)}
    out, seen = [], set()
    for k in body.keys:
        if k.name in seen:
            raise HTTPException(422, f"повтарящо се име: {k.name}")
        seen.add(k.name)
        val = (k.key or "").strip() or old.get(k.name)
        if not val:
            raise HTTPException(422, f"ключ „{k.name}“ няма стойност")
        _validate_extra_key(val)
        out.append({"name": k.name, "key": val, "note": k.note})

    async def put(key, val):
        await pool.execute(
            "INSERT INTO settings (key, value) VALUES ($1, $2::jsonb)"
            " ON CONFLICT (key) DO UPDATE SET value = $2::jsonb", key, _json.dumps(val))
    await put("psk_extra", out)
    if body.default_enabled is not None:
        await put("psk_default_enabled", body.default_enabled)
    if body.try_limit is not None:
        await put("psk_try_limit", body.try_limit)
    if body.closed_minutes is not None:
        await put("psk_closed_minutes", body.closed_minutes)
    ingest = getattr(request.app.state, "ingest", None)
    if ingest is not None:
        await ingest.load_psk_map(None, body.default_enabled, out)
    await audit(pool, user, "system.psk_keys", "settings", "psk_extra",
                {"names": [k["name"] for k in out]})
    return {"data": {"names": [k["name"] for k in out]}}


# ---------- Т35 (ADR-008): геозони ------------------------------------------

@router.get("/geofence")
async def get_geofence(request: Request, user: CurrentUser = Depends(require_viewer)):
    pool = request.app.state.pool
    row = await pool.fetchrow("SELECT value FROM settings WHERE key='geofence'")
    zones: list = []
    if row is not None:
        import json as _json
        try:
            zones = _json.loads(row["value"]) if isinstance(row["value"], str) else row["value"]
        except (ValueError, TypeError):
            zones = []
    return {"data": {"zones": zones or []}}


class ZoneIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    node: str = "*"
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    radius_m: float = Field(gt=0, le=100_000)


class ZonesIn(BaseModel):
    zones: list[ZoneIn]


@router.put("/geofence")
async def put_geofence(body: ZonesIn, request: Request,
                       user: CurrentUser = Depends(require_admin)):
    """Записва целия списък зони; детекторът ги взема при следващия цикъл
    (evaluator-ът чете settings на всеки цикъл — без рестарт)."""
    import json as _json
    pool = request.app.state.pool
    zones = [z.model_dump() for z in body.zones]
    await pool.execute(
        "INSERT INTO settings (key, value) VALUES ('geofence', $1::jsonb)"
        " ON CONFLICT (key) DO UPDATE SET value = $1::jsonb",
        _json.dumps(zones))
    await audit(pool, user, "system.geofence", "settings", "geofence",
                {"zones": len(zones)})
    return {"data": {"zones": zones}}
