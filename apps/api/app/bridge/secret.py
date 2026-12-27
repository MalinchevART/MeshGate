"""Паролата към външен брокер в базата: „enc:“ + Fernet (същият ключ като тайните на каналите, MESHGATE_SECRET_KEY).
Стари записи в явен вид се четат и се заключват при старт (seal_existing)."""
from __future__ import annotations

import logging

from ..channels.secrets import SecretError, fernet

log = logging.getLogger("meshgate.bridge")
PREFIX = "enc:"


def seal(password: str | None) -> str | None:
    if password is None or password.startswith(PREFIX):
        return password
    try:
        return PREFIX + fernet().encrypt(password.encode("utf-8")).decode("ascii")
    except SecretError:
        log.warning("bridge: няма MESHGATE_SECRET_KEY — паролата на моста остава незаключена")
        return password


def unseal(stored: str | None) -> str | None:
    if stored is None or not stored.startswith(PREFIX):
        return stored
    try:
        return fernet().decrypt(stored[len(PREFIX):].encode("ascii")).decode("utf-8")
    except Exception:      # noqa: BLE001 — сменен ключ: връзката пада с „грешна парола“, а не api-то
        log.error("bridge: паролата не се разчита (сменен MESHGATE_SECRET_KEY?) — въведи я отново")
        return ""


async def seal_existing(pool) -> int:
    n = 0
    for r in await pool.fetch("SELECT id, remote_password FROM bridge_configs WHERE remote_password IS NOT NULL"
                              " AND remote_password NOT LIKE 'enc:%'"):
        s = seal(r["remote_password"])
        if s != r["remote_password"]:
            await pool.execute("UPDATE bridge_configs SET remote_password = $2 WHERE id = $1", r["id"], s)
            n += 1
    if n:
        log.info("bridge: заключени %d пароли", n)
    return n
