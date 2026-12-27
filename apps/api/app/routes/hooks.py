"""Входящ HTTP тригер (A15): POST /v1/hooks/{id}. Без сесия — HMAC-SHA256 подпис:
  X-MeshGate-Timestamp: <unix секунди>   (±5 мин срещу повторно пускане)
  X-MeshGate-Signature: sha256=<hex HMAC(secret, "<timestamp>.<тяло>")>
Грешен/липсващ подпис → 401; над 10 валидни заявки/мин на hook → 429."""
import json
import time
from collections import defaultdict, deque

from fastapi import APIRouter, HTTPException, Request

from ..channels.adapters import SIGNATURE_HEADER, TIMESTAMP_HEADER, TOLERANCE_S, normalize_signature, verify_signature
from ..channels.secrets import SecretError, decrypt
from ..security import audit

router = APIRouter(prefix="/v1/hooks", tags=["hooks"])

RATE_PER_MIN = 10
MAX_BODY = 64 * 1024
_hits: dict[str, deque] = defaultdict(deque)
_bad_at: dict[str, float] = {}


_sigs: dict[str, float] = {}
REPLAY_TTL_S = 2 * TOLERANCE_S + 10.0      # час „напред“ с 5 мин остава валиден до 10 мин


def replayed(hook_id: str, sig: str, now: float | None = None) -> bool:
    """№24: един и същ подпис не се приема втори път, докато времето му е валидно — и записан
    по друг начин (без „sha256=“, с главни букви, с интервали)."""
    t = time.monotonic() if now is None else now
    if len(_sigs) > 5000:
        for k in [k for k, v in _sigs.items() if t - v > REPLAY_TTL_S]:
            del _sigs[k]
    key = f"{hook_id}|{normalize_signature(sig)}"
    if t - _sigs.get(key, -1e9) <= REPLAY_TTL_S:
        return True
    _sigs[key] = t
    return False


async def read_body(request: Request, limit: int = MAX_BODY) -> bytes:
    """№24: тялото на порции — и без Content-Length спира при първия байт над тавана."""
    buf = bytearray()
    async for chunk in request.stream():
        buf += chunk
        if len(buf) > limit:
            raise HTTPException(status_code=413, detail="payload_too_large")
    return bytes(buf)


def rate_limited(hook_id: str, now: float | None = None) -> bool:
    t = time.monotonic() if now is None else now
    dq = _hits[hook_id]
    while dq and t - dq[0] > 60:
        dq.popleft()
    if len(dq) >= RATE_PER_MIN:
        return True
    dq.append(t)
    return False


@router.post("/{hook_id}", status_code=202)
async def incoming(hook_id: str, request: Request):
    try:                                   # №24: не четем огромно тяло в паметта
        if int(request.headers.get("content-length") or 0) > MAX_BODY:
            raise HTTPException(status_code=413, detail="payload_too_large")
    except ValueError:
        raise HTTPException(status_code=400, detail="bad_content_length")
    body = await read_body(request)
    row = await request.app.state.pool.fetchrow(
        "SELECT secret_enc, enabled FROM automation_hooks WHERE id=$1", hook_id)
    # еднакъв отговор за „няма такъв hook“, „изключен“ и „грешен подпис“ (без изброяване)
    ok = False
    if row is not None and row["enabled"]:
        try:
            secret = decrypt(row["secret_enc"]).get("secret", "")
            ok = bool(secret) and verify_signature(
                secret, request.headers.get(TIMESTAMP_HEADER, ""), body,
                request.headers.get(SIGNATURE_HEADER, ""))
        except SecretError:
            ok = False
    pool = request.app.state.pool
    if not ok:
        # №15: одит само за съществуващ hook и най-много веднъж/мин (без наводняване от чужди заявки)
        if row is not None and time.monotonic() - _bad_at.get(hook_id, -999.0) > 60:
            _bad_at[hook_id] = time.monotonic()
            await audit(pool, None, "hook.call", "hook", hook_id, {"result": "bad_signature"})
        raise HTTPException(status_code=401, detail="bad_signature")
    if replayed(hook_id, request.headers.get(SIGNATURE_HEADER, "")):
        raise HTTPException(status_code=409, detail="replayed_signature")
    if rate_limited(hook_id):
        await audit(pool, None, "hook.call", "hook", hook_id, {"result": "rate_limited"})
        raise HTTPException(status_code=429, detail="rate_limited")
    payload: dict = {}
    if body.strip():
        try:
            doc = json.loads(body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise HTTPException(status_code=422, detail="body_must_be_json")
        payload = doc if isinstance(doc, dict) else {"text": str(doc)[:500]}
    request.app.state.automation.fire_hook(hook_id, payload)
    await audit(pool, None, "hook.call", "hook", hook_id, {"result": "accepted", "keys": sorted(payload)[:10]})
    return {"data": {"accepted": True}}
