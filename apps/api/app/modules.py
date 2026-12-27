"""Модули: програмите около MeshGate, които се виждат само ако се ползват (отметка в „Интеграции → Съветници“).

Изборът е общ за всички потребители (settings.modules = {id: true|false}). Без изричен избор модулът е включен,
щом вече е настроен — така нищо работещо не изчезва само. Скриването НЕ спира програмата."""
from __future__ import annotations

import json

from .endpoints.local_bridge import PRODUCTS

MODULES: tuple[str, ...] = (*PRODUCTS, "nm", "meshgate", "ha", "n8n", "grafana")


def enabled(saved: dict | None, configured: set[str]) -> list[str]:
    """Чиста: изричният избор печели; без избор — каквото вече е настроено."""
    s = saved if isinstance(saved, dict) else {}
    return [m for m in MODULES if (s[m] if isinstance(s.get(m), bool) else m in configured)]


async def configured(pool) -> set[str]:
    from .center import control as NC
    from .routes.n8n import N8N_TOKEN_NAME
    r = await pool.fetchrow(
        "SELECT (SELECT array_agg(DISTINCT product) FROM mqtt_credentials WHERE kind = 'suite') AS suite,"
        " EXISTS (SELECT 1 FROM center_services WHERE product = $1 AND source = 'connect') AS nm,"
        " EXISTS (SELECT 1 FROM bridge_configs WHERE role = 'peer') AS meshgate,"
        " EXISTS (SELECT 1 FROM api_tokens WHERE name = $2) AS n8n,"
        " COALESCE((SELECT value->>'enabled' = 'true' FROM settings WHERE key = 'homeassistant'), false) AS ha",
        NC.PRODUCT, N8N_TOKEN_NAME)
    return {p for p in (r["suite"] or [])} | {k for k in ("nm", "meshgate", "n8n", "ha") if r[k]}


async def saved(pool) -> dict:
    v = await pool.fetchval("SELECT value FROM settings WHERE key = 'modules'")
    v = json.loads(v) if isinstance(v, str) else v
    return v if isinstance(v, dict) else {}


async def current(pool) -> list[str]:
    return enabled(await saved(pool), await configured(pool))


async def set_module(pool, mid: str, on: bool) -> list[str]:
    await pool.execute(
        "INSERT INTO settings (key, value) VALUES ('modules', jsonb_build_object($1::text, $2::boolean))"
        " ON CONFLICT (key) DO UPDATE SET value = settings.value || jsonb_build_object($1::text, $2::boolean), updated_at = now()", mid, on)
    return await current(pool)
