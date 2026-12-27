"""№30: „Запас“ — диск, памет и колко дни история ще се поберат (оценка). Чиста функция + четене на хоста."""
from __future__ import annotations

import shutil

DISK_RESERVE = 0.15      # не планираме последните 15 % от диска
MIN_OBSERVED_DAYS = 0.5


def meminfo() -> dict:
    out = {}
    try:
        with open("/proc/meminfo") as f:
            for ln in f:
                k, _, v = ln.partition(":")
                if k in ("MemTotal", "MemAvailable"):
                    out[k] = int(v.split()[0]) * 1024
    except Exception:
        pass
    return out


def estimate(disk_total: int, disk_free: int, db_bytes: int, observed_days: float, retention_days: int,
             ram_total: int | None, ram_avail: int | None) -> dict:
    """Оценка: дневен прираст ≈ размер на БД / наблюдавани дни (горна граница — включва и фиксирани таблици);
    дни, които се побират = (свободно място без резерва) / дневен прираст + дните, които вече са в БД."""
    obs = max(float(observed_days or 0), MIN_OBSERVED_DAYS)
    per_day = db_bytes / obs if db_bytes else 0
    usable = max(0, disk_free - int(disk_total * DISK_RESERVE))
    fit = None if per_day <= 0 else int(usable / per_day + min(obs, retention_days))
    if fit is None:
        state = "unknown"
    elif fit >= retention_days:
        state = "ok"
    elif fit >= retention_days * 0.6:
        state = "warn"
    else:
        state = "bad"
    ram_state = "unknown"
    if ram_total and ram_avail is not None:
        r = ram_avail / ram_total
        ram_state = "ok" if r >= 0.25 else "warn" if r >= 0.1 else "bad"
    return {"disk": {"total": disk_total, "free": disk_free, "used_pct": round(100 * (1 - disk_free / disk_total), 1) if disk_total else None},
            "db_bytes": db_bytes, "growth_per_day": int(per_day), "observed_days": round(obs, 1),
            "retention_days": retention_days, "days_fit": fit, "state": state,
            "ram": {"total": ram_total, "available": ram_avail, "state": ram_state}}


async def snapshot(pool, retention_days: int, path: str = "/") -> dict:
    du = shutil.disk_usage(path)
    db = int(await pool.fetchval("SELECT pg_database_size(current_database())") or 0)
    obs = float(await pool.fetchval("SELECT COALESCE(EXTRACT(EPOCH FROM (now() - min(ts))) / 86400.0, 0) FROM packets") or 0)
    m = meminfo()
    return estimate(du.total, du.free, db, obs, retention_days, m.get("MemTotal"), m.get("MemAvailable"))
