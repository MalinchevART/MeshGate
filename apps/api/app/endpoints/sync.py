"""Поддържа таблицата endpoints в крак със съществуващите таблици.

Източникът на истината остава в gateways / bridge_configs / mqtt_credentials;
тук само се отразява. Нивото на доверие се пренаписва с предложението на
системата само докато администраторът не го е сменил (trust_set_by IS NULL).
Точки, чийто източник е изтрит, се махат."""

from __future__ import annotations

import asyncio
import logging
import time

import asyncpg

from .factory import sync_factory
from .model import default_trust

log = logging.getLogger("meshgate.endpoints")

SYNC_EVERY_S = 60.0
MIN_GAP_S = 10.0          # синхронизация „при поискване" не по-често от това

UPSERT_SQL = (
    "INSERT INTO endpoints (kind, ref_id, name, trust_default, trust_level, credential_id)"
    " VALUES ($1, $2, $3, $4, $4, $5)"
    " ON CONFLICT (kind, ref_id) DO UPDATE SET"
    "   name = EXCLUDED.name,"
    "   credential_id = EXCLUDED.credential_id,"
    "   trust_default = EXCLUDED.trust_default,"
    "   trust_level = CASE WHEN endpoints.trust_set_by IS NULL"
    "                      THEN EXCLUDED.trust_default ELSE endpoints.trust_level END,"
    "   updated_at = CASE WHEN endpoints.name IS DISTINCT FROM EXCLUDED.name"
    "                       OR endpoints.credential_id IS DISTINCT FROM EXCLUDED.credential_id"
    "                       OR endpoints.trust_default <> EXCLUDED.trust_default"
    "                     THEN now() ELSE endpoints.updated_at END"
)

# Е1: радио зад собствения MeshControl — последното му качване е с личния акаунт на локален мост,
# а с друг акаунт не е качвало 7 дни. Не е отделна точка: минава в зоната на моста, без опознаване.
# Важи само докато EMQX казва кой акаунт качва (mg_user) — без това радиото пак е обикновена точка.
BEHIND_LB_SQL = ("(g.via_suite IS NOT NULL AND g.via_suite_at IS NOT NULL"
                 " AND g.via_suite_at > coalesce(g.other_user_at, '-infinity'::timestamptz)"
                 " AND (g.other_user_at IS NULL OR g.other_user_at < now() - interval '7 days'))")
identity_active = None      # callable → bool; слага го main (zones.stamp_active)


def behind_sql() -> str:
    try:
        on = bool(identity_active()) if identity_active is not None else False
    except Exception:      # noqa: BLE001
        on = False
    return BEHIND_LB_SQL if on else "(false)"


_last_sync = 0.0
_lock = asyncio.Lock()


def source_rows(gateways, bridges, suites) -> list[tuple]:
    """Чисто: редовете от трите източника → (kind, ref_id, name, trust_default, credential_id)."""
    out: list[tuple] = []
    for g in gateways:
        out.append(("gateway", g["gateway_id"], g["name"],
                    default_trust("gateway", gateway_trust=g["trust"],
                                  has_credential=g["credential_id"] is not None, owner=g.get("owner")),
                    g["credential_id"]))
    for b in bridges:
        out.append(("remote_bridge", str(b["id"]), b["name"],
                    default_trust("remote_bridge", bridge_role=b["role"], owner=b.get("owner")), None))
    for s in suites:
        out.append(("local_bridge", str(s["id"]), s["product"] or s["username"],
                    default_trust("local_bridge", product=s["product"], owner=s.get("owner")), s["id"]))
    return out


async def sync_endpoints(pool: asyncpg.Pool) -> int:
    """Една синхронизация. Връща броя точки след нея."""
    global _last_sync
    async with _lock:
        gws = await pool.fetch(
            "SELECT g.gateway_id, g.trust, g.credential_id,"
            # акаунтът: привързаният към гейта, иначе този, с който качва в момента (последните 7 дни)
            "       coalesce(g.owner, (SELECT c.owner FROM mqtt_credentials c WHERE c.id = g.credential_id OR (g.credential_id IS NULL"
            "          AND c.username = g.last_user AND c.kind = 'client' AND g.last_user_at > now() - interval '7 days')"
            "         ORDER BY (c.id = g.credential_id) DESC NULLS LAST LIMIT 1)) AS owner,"
            "       coalesce(r.long_name, r.short_name) AS name"
            "  FROM gateways g LEFT JOIN node_registry r ON r.node_id = lower(g.gateway_id)"
            f" WHERE g.kind = 'mqtt' AND NOT {behind_sql()}")
        brs = await pool.fetch("SELECT id, name, role, owner FROM bridge_configs")
        sts = await pool.fetch("SELECT id, username, product, owner FROM mqtt_credentials WHERE kind = 'suite'")
        rows = source_rows(gws, brs, sts)
        async with pool.acquire() as conn:
            async with conn.transaction():
                if rows:
                    await conn.executemany(UPSERT_SQL, rows)
                # източникът е изтрит → точката си отива
                await conn.execute(
                    "DELETE FROM endpoints e WHERE"
                    " (e.kind = 'gateway' AND NOT EXISTS (SELECT 1 FROM gateways g"
                    f"    WHERE g.gateway_id = e.ref_id AND g.kind = 'mqtt' AND NOT {behind_sql()}))"
                    " OR (e.kind = 'remote_bridge' AND NOT EXISTS (SELECT 1 FROM bridge_configs b"
                    "    WHERE b.id::text = e.ref_id))"
                    " OR (e.kind = 'local_bridge' AND NOT EXISTS (SELECT 1 FROM mqtt_credentials c"
                    "    WHERE c.id::text = e.ref_id AND c.kind = 'suite'))")
                # етап 3: фабричните правила следват нивата на точките
                await sync_factory(conn)
        _last_sync = time.monotonic()
        return len(rows)


async def sync_if_stale(pool: asyncpg.Pool) -> None:
    """При поискване (напр. от API-то), но не по-често от MIN_GAP_S."""
    if time.monotonic() - _last_sync >= MIN_GAP_S:
        try:
            await sync_endpoints(pool)
        except Exception:      # noqa: BLE001 — API-то показва последното синхронизирано
            log.exception("endpoints: синхронизацията пропадна")


_soon: asyncio.Task | None = None


async def _sync_safe(pool: asyncpg.Pool) -> None:
    try:
        await sync_endpoints(pool)
    except Exception:      # noqa: BLE001
        log.exception("endpoints: синхронизацията при нов гейт пропадна")


async def _later(pool: asyncpg.Pool, wait_s: float) -> None:
    await asyncio.sleep(max(0.0, wait_s))
    await _sync_safe(pool)


def sync_soon(pool: asyncpg.Pool) -> None:
    """Етап 7: нов гейт — точката и правилото „само слуша“ още при първото записване на ушите му
    (~2 с), не до 60 с след това. Едно изпълнение наведнъж; policy се презарежда сама (≤ 1 с)."""
    global _soon
    if _soon is not None and not _soon.done():
        return
    if time.monotonic() - _last_sync < MIN_GAP_S:
        # поток от нови (може и подправени) gateway ID не бива да върти пълна синхронизация на всеки 2 с;
        # следващата идва най-късно след MIN_GAP_S (отложено), не след 60 с
        _soon = asyncio.get_running_loop().create_task(_later(pool, MIN_GAP_S - (time.monotonic() - _last_sync)))
        return
    _soon = asyncio.get_running_loop().create_task(_sync_safe(pool), name="endpoints-sync-soon")


async def sync_loop(pool: asyncpg.Pool) -> None:
    while True:
        try:
            await sync_endpoints(pool)
        except asyncio.CancelledError:
            raise
        except Exception:      # noqa: BLE001
            log.exception("endpoints: синхронизацията пропадна (ще се опита пак)")
        await asyncio.sleep(SYNC_EVERY_S)


async def apply_factory(pool: asyncpg.Pool) -> dict:
    """След смяна на ниво, режим на ниво или познати канали — веднага, не след минута."""
    async with _lock:
        async with pool.acquire() as conn:
            async with conn.transaction():
                return await sync_factory(conn)
