"""№2: разширено здраве на самия Гейт — закъснение на приема, изхвърлени от опашките
(automation / ext / obs), диск, размер на БД, дялове на packet_obs, възраст на последния бекъп.

`collect` събира числата (I/O), `evaluate` е чиста функция → списък проверки със статус
ok | warn | crit | unknown. Критичното събитие `system:<проверка>` се вдига от CriticalEngine."""
from __future__ import annotations

import json
import os
import shutil
import time
from typing import Any

from . import backup as bk

DEFAULTS = {
    "ingest_lag_warn_s": 300, "ingest_lag_crit_s": 900,
    "disk_free_warn_pct": 15, "disk_free_crit_pct": 5,
    "backup_age_warn_h": 36, "backup_age_crit_h": 72,
}
QUEUES = ("automation", "ext", "obs")


async def collect(state, prev: dict | None = None) -> dict[str, Any]:
    """Числата от работещото приложение. `prev` (изменяем) пази последните броячи на
    изхвърлените → дава „нови от предишната проверка"."""
    pool = state.pool
    m: dict[str, Any] = {}
    # без нито едно съобщение от старта се брои от свързването: „свързан, но глух“ да не стои като „неизвестно“
    last = getattr(state.ingest, "last_message_at", None) or getattr(state.ingest, "connected_mono", None)
    m["ingest_lag_s"] = round(time.monotonic() - last, 1) if last is not None else None
    m["ingest_connected"] = bool(getattr(state.ingest, "healthy", False))
    totals = {
        "automation": int(state.automation.bus.stats().get("dropped", 0)),
        "ext": int(state.ext_hub.stats().get("dropped", 0)),
        "obs": int(state.obs.stats().get("dropped_overflow", 0)),
    }
    m["dropped_total"] = totals
    p = prev if prev is not None else {}
    m["dropped_new"] = {q: max(0, totals[q] - p.get(q, totals[q])) for q in QUEUES}
    p.update(totals)
    d = bk.backup_dir()
    du = shutil.disk_usage(d if d is not None and d.exists() else "/")
    m["disk"] = {"free_bytes": du.free, "total_bytes": du.total,
                 "free_pct": round(du.free * 100 / du.total, 1) if du.total else None}
    m["db_bytes"] = int(await pool.fetchval("SELECT pg_database_size(current_database())"))
    m["partitions"] = int(await pool.fetchval(
        "SELECT count(*) FROM pg_inherits i JOIN pg_class c ON c.oid=i.inhparent"
        " WHERE c.relname='packet_obs'"))
    st = await pool.fetchval("SELECT value FROM settings WHERE key=$1", bk.STATE_KEY)
    st = json.loads(st) if isinstance(st, str) else (st if isinstance(st, dict) else {})
    m["backup"] = {"enabled": d is not None, "age_s": bk.newest_backup_age_s(d),
                   "last_error": st.get("last_error"),
                   # MESHGATE_BACKUP_DIR е зададена, но не става (липсва pg_dump) → предупреждение, не тишина
                   "scheduled": bool(os.environ.get("MESHGATE_BACKUP_DIR"))}
    return m


def _lvl(v, warn, crit, low_is_bad=False) -> str:
    if v is None:
        return "unknown"
    if low_is_bad:
        return "crit" if v <= crit else "warn" if v <= warn else "ok"
    return "crit" if v >= crit else "warn" if v >= warn else "ok"


def evaluate(m: dict, th: dict | None = None) -> list[dict]:
    t = {**DEFAULTS, **(th or {})}
    out: list[dict] = []

    def add(name, status, value, detail=""):
        out.append({"check": name, "status": status, "value": value, "detail": detail})

    lag = m.get("ingest_lag_s")
    # тишина в мрежата не е авария, ако приемникът е разкачен — това го казва компонентът ingestion
    st = _lvl(lag, t["ingest_lag_warn_s"], t["ingest_lag_crit_s"]) if m.get("ingest_connected") else "unknown"
    add("ingest_lag", st, lag, "секунди от последното прието съобщение")
    for q in QUEUES:
        n = (m.get("dropped_new") or {}).get(q, 0)
        add(f"queue_{q}", "crit" if n > 0 else "ok", n,
            f"изхвърлени от опашка {q} от предишната проверка (общо {(m.get('dropped_total') or {}).get(q, 0)})")
    free = (m.get("disk") or {}).get("free_pct")
    add("disk", _lvl(free, t["disk_free_warn_pct"], t["disk_free_crit_pct"], low_is_bad=True), free,
        "свободно място, %")
    add("db_size", "ok", m.get("db_bytes"), "размер на базата, байтове")
    add("partitions", "ok", m.get("partitions"), "дялове на packet_obs")
    b = m.get("backup") or {}
    if b.get("last_error"):
        add("backup", "crit", b.get("age_s"), f"последният бекъп е неуспешен: {b['last_error']}")
    elif b.get("scheduled") and not b.get("enabled"):
        add("backup", "warn", None, "бекъпът по график не може да работи: в образа липсва pg_dump или няма папка за архивите")
    elif not b.get("enabled") or b.get("age_s") is None:
        add("backup", "unknown", None, "няма бекъп от API (ръчен режим или още не е правен)")
    else:
        h = b["age_s"] / 3600
        add("backup", _lvl(h, t["backup_age_warn_h"], t["backup_age_crit_h"]), round(h, 1),
            "възраст на последния бекъп, часове")
    return out


def overall(checks: list[dict]) -> str:
    s = {c["status"] for c in checks}
    return "crit" if "crit" in s else "warn" if "warn" in s else "ok"
