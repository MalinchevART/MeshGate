"""№3: планиран бекъп от API — график (cron от automation/cron.py), ротация,
проверка на архива и пробно възстановяване.

Какво има в архива: `pg_dump -Fc` на цялата БД. Тайните на каналите/мостовете са
в БД КРИПТИРАНИ (Fernet, ключ от MESHGATE_SECRET_KEY) — ключът НЕ е в архива.
Без същия MESHGATE_SECRET_KEY при възстановяване тайните не се разшифроват
(трябва да се въведат наново). До всеки архив стои `.json` с отпечатък на ключа
(първите 8 hex на sha256) — да се познае дали ключът съвпада.

Проверка: винаги `pg_restore --list` (TOC трябва да съдържа таблици). Пробно
възстановяване (по избор, до `trial_max_mb`): във временна празна БД
`mg_restore_check_*` (pg_restore не може да пренасочи схема); ако ролята няма
CREATEDB → „skipped", не е грешка на бекъпа."""
from __future__ import annotations

import asyncio
import datetime as dt
import hashlib
import json
import logging
import os
import pathlib
import shutil
import time

from .automation import cron as cronlib
from .config import settings
from .security import get_setting

log = logging.getLogger("meshgate.backup")

SETTINGS_KEY = "backup"
STATE_KEY = "backup_state"
DEFAULTS = {"enabled": True, "cron": "30 3 * * *", "keep": 7,
            "trial_restore": True, "trial_max_mb": 2048}
SECRETS_WARNING = ("Тайните на каналите са в архива само криптирани; без същия "
                   "MESHGATE_SECRET_KEY при възстановяване не се разшифроват.")
PREFIX = "meshgate-auto-"        # само своите архиви: в същата папка са ръчните (meshgate-<дата>) и те не се трият сами
_lock = asyncio.Lock()


def backup_dir() -> pathlib.Path | None:
    d = os.environ.get("MESHGATE_BACKUP_DIR", "")
    return pathlib.Path(d) if d and shutil.which("pg_dump") else None


def key_fingerprint() -> str:
    return hashlib.sha256(settings().meshgate_secret_key.encode()).hexdigest()[:8]


def validate_config(body: dict) -> str | None:
    if "cron" in body:
        try:
            cronlib.parse_cron(str(body["cron"]))
        except cronlib.CronError as exc:
            return f"cron: {exc}"
    if "keep" in body and not (isinstance(body["keep"], int) and 1 <= body["keep"] <= 365):
        return "keep: 1..365"
    if "trial_max_mb" in body and not (isinstance(body["trial_max_mb"], int)
                                       and 1 <= body["trial_max_mb"] <= 1_000_000):
        return "trial_max_mb: 1..1000000"
    for k in ("enabled", "trial_restore"):
        if k in body and not isinstance(body[k], bool):
            return f"{k}: bool"
    unknown = set(body) - set(DEFAULTS)
    return f"непознати ключове: {', '.join(sorted(unknown))}" if unknown else None


def list_backups(d: pathlib.Path) -> list[dict]:
    out = []
    # старото име на автоматичните беше като на ръчните; познават се по описанието (.json) до тях
    mine = [p for p in d.glob("meshgate-*.dump") if p.name.startswith(PREFIX) or p.with_suffix(".json").exists()]
    for p in sorted(mine, key=lambda x: x.stat().st_mtime, reverse=True):
        st = p.stat()
        out.append({"file": p.name, "bytes": st.st_size,
                    "at": dt.datetime.fromtimestamp(st.st_mtime, dt.timezone.utc).isoformat()})
    return out


def rotate(d: pathlib.Path, keep: int) -> list[str]:
    removed = []
    for old in list_backups(d)[keep:]:
        for suffix in (".dump", ".json"):
            p = d / (old["file"][:-5] + suffix)
            try:
                p.unlink()
            except FileNotFoundError:
                continue
        removed.append(old["file"])
    return removed


def _env() -> dict:
    return {**os.environ, "PGPASSWORD": settings().pg_password}


def _conn_args() -> list[str]:
    s = settings()
    return ["-h", s.pg_host, "-p", str(s.pg_port), "-U", s.pg_user]


async def _run(*cmd: str, timeout: float = 1800) -> tuple[int, str, str]:
    proc = await asyncio.create_subprocess_exec(
        *cmd, env=_env(), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        return 124, "", "timeout"
    return proc.returncode, out.decode("utf-8", "replace"), err.decode("utf-8", "replace")


def count_toc_tables(toc: str) -> int:
    """Редове „… TABLE public <име> <собственик>" от `pg_restore --list`."""
    n = 0
    for line in toc.splitlines():
        if line.startswith(";"):
            continue
        parts = line.split()
        if "TABLE" in parts and "DATA" not in parts and "public" in parts:
            n += 1
    return n


async def verify_archive(path: pathlib.Path) -> dict:
    rc, out, err = await _run("pg_restore", "--list", str(path), timeout=300)
    if rc != 0:
        return {"ok": False, "error": err.strip()[:300] or f"rc={rc}"}
    tables = count_toc_tables(out)
    return {"ok": tables > 0, "tables": tables,
            **({} if tables > 0 else {"error": "архивът не съдържа таблици"})}


async def trial_restore(path: pathlib.Path) -> dict:
    """Пробно възстановяване във временна празна БД; винаги я трие след това."""
    s = settings()
    name = f"mg_restore_check_{int(time.time())}"
    rc, _o, err = await _run("createdb", *_conn_args(), name, timeout=60)
    if rc != 0:
        return {"status": "skipped", "detail": (err.strip()[:200] or "няма право CREATEDB")}
    try:
        rc, _o, err = await _run("pg_restore", *_conn_args(), "-d", name, "--no-owner",
                                 "--no-privileges", str(path))
        # предупрежденията (напр. липсващи разширения) не са фатални — броим таблиците
        rc2, out, err2 = await _run(
            "psql", *_conn_args(), "-d", name, "-At", "-c",
            "SELECT count(*) FROM information_schema.tables WHERE table_schema='public'",
            timeout=60)
        n = int(out.strip() or 0) if rc2 == 0 and out.strip().isdigit() else 0
        if n > 0:
            return {"status": "ok", "tables": n, **({"warnings": err.strip()[:200]} if rc else {})}
        return {"status": "failed", "detail": (err or err2).strip()[:300] or "0 таблици"}
    finally:
        await _run("dropdb", *_conn_args(), "--if-exists", name, timeout=60)


async def _save_state(pool, state: dict) -> None:
    await pool.execute(
        "INSERT INTO settings (key, value) VALUES ($1, $2::jsonb)"
        " ON CONFLICT (key) DO UPDATE SET value = $2::jsonb, updated_at = now()",
        STATE_KEY, json.dumps(state))


# известие при неуспешен бекъп: main.py слага automation.on_backup_failed
ON_FAIL = None


def _failed(err: str) -> None:
    try:
        if ON_FAIL is not None:
            ON_FAIL(err)
    except Exception:
        log.exception("backup: известието за провал не тръгна")


async def run_backup(pool, trigger: str = "manual") -> dict:
    """Един бекъп: dump → verify → (trial) → ротация → състояние в settings."""
    d = backup_dir()
    if d is None:
        raise RuntimeError("backup_unavailable")
    cfg = await get_setting(pool, SETTINGS_KEY, DEFAULTS)
    async with _lock:
        d.mkdir(parents=True, exist_ok=True)
        stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        path = d / f"{PREFIX}{stamp}.dump"
        t0 = time.time()
        rc, _o, err = await _run("pg_dump", "-Fc", *_conn_args(), "-f", str(path),
                                 settings().pg_database)
        now_iso = dt.datetime.now(dt.timezone.utc).isoformat()
        if rc != 0:
            path.unlink(missing_ok=True)
            st = {"last_run_at": now_iso, "last_ok_at": (await get_setting(pool, STATE_KEY, {})).get("last_ok_at"),
                  "last_error": (err.strip()[:300] or f"pg_dump rc={rc}"), "trigger": trigger}
            await _save_state(pool, st)
            _failed(st["last_error"])
            raise RuntimeError("backup_failed")
        size = path.stat().st_size
        verify = await verify_archive(path)
        trial = {"status": "disabled"}
        if verify["ok"] and cfg["trial_restore"]:
            if size > int(cfg["trial_max_mb"]) * 1024 * 1024:
                trial = {"status": "skipped", "detail": f"архивът е над {cfg['trial_max_mb']} MB — само --list"}
            else:
                trial = await trial_restore(path)
        meta = {"file": path.name, "bytes": size, "created_at": now_iso, "trigger": trigger,
                "secret_key_fingerprint": key_fingerprint(), "secrets": "encrypted-in-dump",
                "warning": SECRETS_WARNING, "verify": verify, "trial_restore": trial,
                "seconds": round(time.time() - t0, 1)}
        (d / f"{PREFIX}{stamp}.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1))
        bad = (not verify["ok"]) or trial.get("status") == "failed"
        removed = [] if bad else rotate(d, int(cfg["keep"]))   # лош архив не изтрива добрите
        st = {"last_run_at": now_iso, "trigger": trigger,
              "last_ok_at": (await get_setting(pool, STATE_KEY, {})).get("last_ok_at") if bad else now_iso,
              "last_error": (verify.get("error") or trial.get("detail") or "проверката пропадна") if bad else None,
              "last_file": path.name, "last_bytes": size}
        await _save_state(pool, st)
        if bad:
            _failed(st["last_error"])
        return {**meta, "ok": not bad, "rotated": removed}


def newest_backup_age_s(d: pathlib.Path | None) -> float | None:
    if d is None or not d.exists():
        return None
    files = list(d.glob("meshgate-*.dump"))      # за „колко е стар последният“ се броят и ръчните
    if not files:
        return None
    return max(0.0, time.time() - max(f.stat().st_mtime for f in files))


async def backup_loop(pool) -> None:
    """Проверява на всеки 30 s дали cron-ът е due (дедуп по минутен ключ)."""
    last_key = None
    while True:
        try:
            await asyncio.sleep(30)
            if backup_dir() is None:
                continue
            cfg = await get_setting(pool, SETTINGS_KEY, DEFAULTS)
            if not cfg["enabled"]:
                continue
            is_due, key = cronlib.due(str(cfg["cron"]), dt.datetime.now(dt.timezone.utc), last_key)
            if is_due:
                last_key = key
                log.info("backup: %s", {k: v for k, v in (await run_backup(pool, "schedule")).items()
                                       if k in ("file", "bytes", "ok", "rotated")})
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("backup: грешка")
