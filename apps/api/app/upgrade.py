"""№18: обновяване без загуба — какво чака, пробно прилагане на миграциите (в транзакция, която се отменя),
бекъп преди обновяване и състояние на постоянната MQTT сесия на приемника.

Реалното обновяване прави `deploy/upgrade.sh` (бекъп → пробни миграции → нови образи → рестарт). Докато
приемникът е спрян, брокерът пази опашката (QoS 1, постоянна сесия); периодът се записва като „дупка“
(ingest/gaps.py) и се вижда като сива ивица. CLI: `python -m app.upgrade --dry-run` (изход 1 при грешка)."""
from __future__ import annotations

import asyncio
import json
import sys
import time

from . import backup as bk
from .db import MIGRATIONS_DIR


def migration_files() -> list[str]:
    return [p.name for p in sorted(MIGRATIONS_DIR.glob("*.sql"))]


async def applied(pool) -> set[str]:
    async with pool.acquire() as conn:
        await conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations ("
                           " name text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())")
        return {r["name"] for r in await conn.fetch("SELECT name FROM schema_migrations")}


async def pending(pool) -> list[str]:
    done = await applied(pool)
    return [n for n in migration_files() if n not in done]


class _Rollback(Exception):
    pass


async def dry_run(pool) -> list[dict]:
    """Прилага чакащите миграции една след друга в ЕДНА транзакция и я отменя — нищо не остава.
    Спира при първата грешка (следващите зависят от нея)."""
    out: list[dict] = []
    names = await pending(pool)
    if not names:
        return out
    async with pool.acquire() as conn:
        try:
            async with conn.transaction():
                for n in names:
                    t0 = time.monotonic()
                    try:
                        async with conn.transaction():          # savepoint: грешката е точно в този файл
                            await conn.execute((MIGRATIONS_DIR / n).read_text(encoding="utf-8"))
                        out.append({"name": n, "ok": True, "ms": round((time.monotonic() - t0) * 1000)})
                    except Exception as exc:
                        out.append({"name": n, "ok": False, "ms": round((time.monotonic() - t0) * 1000),
                                    "error": str(exc)[:400]})
                        break
                raise _Rollback()
        except _Rollback:
            pass
    return out


def dry_ok(rows: list[dict]) -> bool:
    return all(r["ok"] for r in rows)


async def status(pool, ingest=None) -> dict:
    d = bk.backup_dir()
    from .ingest import gaps
    import datetime as dt
    gl = await gaps.gaps_between(pool, dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=30))
    return {"pending": await pending(pool), "applied": len(await applied(pool)),
            "backup_age_s": bk.newest_backup_age_s(d), "backup_mode": "api" if d else "manual",
            "session": ingest.session_info() if ingest is not None else None,
            "receiver_healthy": bool(getattr(ingest, "healthy", False)),
            "gaps": gl[-5:], "gaps_30d": len(gl),
            "script": "bash deploy/upgrade.sh"}


async def prepare(pool) -> dict:
    """Бекъп (ако API-то може) + пробно прилагане на миграциите. ready=true само ако и двете са наред."""
    res: dict = {}
    if bk.backup_dir() is not None:
        try:
            b = await bk.run_backup(pool, "pre-upgrade")
            res["backup"] = {"mode": "api", "file": b["file"], "bytes": b["bytes"], "ok": b["ok"],
                             "trial_restore": b["trial_restore"].get("status")}
        except RuntimeError:
            res["backup"] = {"mode": "api", "ok": False, "error": "backup_failed"}
    else:
        res["backup"] = {"mode": "manual", "ok": None, "command": "bash deploy/backup.sh"}
    rows = await dry_run(pool)
    res["dry_run"] = rows
    res["pending"] = [r["name"] for r in rows] if rows else []
    res["ready"] = dry_ok(rows) and res["backup"].get("ok") is not False
    return res


async def _main(argv: list[str]) -> int:
    from .db import connect
    pool = await connect()
    try:
        rows = await dry_run(pool)
        print(json.dumps({"pending": [r["name"] for r in rows], "dry_run": rows, "ok": dry_ok(rows)},
                         ensure_ascii=False))
        return 0 if dry_ok(rows) else 1
    finally:
        await pool.close()


if __name__ == "__main__":
    sys.exit(asyncio.run(_main(sys.argv[1:])))
