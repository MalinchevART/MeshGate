"""Копие на средата на друг компютър: python -m app.transfer adopt [--bridges on|off] [--notify on|off]

Пуска се веднъж от инсталатора, след като базата и потребителите на брокера са внесени, преди да тръгне API-то.
Прави копието отделен сървър:
  · паролата на приемника в брокера става тази от новия deploy/.env
  · тайните в базата (мостове, известия, ключове, спасителен вход) се прекриптират с новия MESHGATE_SECRET_KEY;
    старият се подава само в средата (MESHGATE_OLD_SECRET_KEY) и не се записва никъде
  · всички влезли потребители излизат; старите пароли важат
  · мостовете и известията тръгват само ако човекът го е избрал — иначе двата сървъра пращат едно и също два пъти
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys

from cryptography.fernet import Fernet, InvalidToken

TOKEN = re.compile(rb"gAAAAA[A-Za-z0-9_\-]{60,}={0,2}")
# дневници и пакети: там няма тайни, а са милиони редове
SKIP = re.compile(r"^(packet|event|bridge_events|bridge_counters|filter_counters|zone_counters|gw_|node_|net_|heard|audit)")


def rekey_bytes(raw: bytes, old: Fernet, new: Fernet) -> tuple[bytes, int, int]:
    """(нов текст, сменени, нечетими) — всеки криптиран низ в текста поотделно."""
    done = bad = 0

    def sub(m: re.Match) -> bytes:
        nonlocal done, bad
        try:
            plain = old.decrypt(m.group(0))
        except InvalidToken:
            bad += 1
            return m.group(0)
        done += 1
        return new.encrypt(plain)

    return TOKEN.sub(sub, raw), done, bad


async def rekey(conn, old: Fernet, new: Fernet) -> dict:
    cols = await conn.fetch(
        "SELECT c.table_name, c.column_name, c.data_type FROM information_schema.columns c"
        " JOIN information_schema.tables t USING (table_schema, table_name)"
        " WHERE c.table_schema = 'public' AND t.table_type = 'BASE TABLE' AND c.data_type IN ('bytea', 'text', 'jsonb')")
    total = {"changed": 0, "unreadable": 0}
    for c in cols:
        t, col, typ = c["table_name"], c["column_name"], c["data_type"]
        if SKIP.match(t):
            continue
        q = f'"{col}"'
        expr = f"encode({q}, 'escape')" if typ == "bytea" else f"{q}::text"
        rows = await conn.fetch(f'SELECT ctid::text AS id, {expr} AS v FROM "{t}" WHERE {expr} LIKE \'%gAAAAA%\'')
        for r in rows:
            raw, n, bad = rekey_bytes(r["v"].encode("utf-8"), old, new)
            total["changed"] += n
            total["unreadable"] += bad
            if n:
                val = raw if typ == "bytea" else raw.decode("utf-8")
                await conn.execute(f'UPDATE "{t}" SET {q} = $1::{typ} WHERE ctid = $2::text::tid', val, r["id"])
    return total


async def adopt(conn, old_key: str, bridges: bool, notify: bool, instance: str) -> dict:
    from .channels import runtime
    from .channels.secrets import _fernet_for, fernet

    out: dict = {"instance": instance}
    async with conn.transaction():
        if old_key:
            rt = runtime.current()
            out["secrets"] = await rekey(conn, _fernet_for(old_key, rt.kdf_salt, rt.kdf_info), fernet())
        await conn.execute("DELETE FROM sessions")
        if not bridges:
            out["bridges_off"] = await conn.fetchval(
                "WITH u AS (UPDATE bridge_configs SET enabled = false WHERE enabled RETURNING 1) SELECT count(*) FROM u")
        if not notify:
            out["notify_off"] = await conn.fetchval(
                "WITH u AS (UPDATE notification_channels SET enabled = false WHERE enabled RETURNING 1) SELECT count(*) FROM u")
        await conn.execute(
            "INSERT INTO settings (key, value) VALUES ('transfer', $1::jsonb)"
            " ON CONFLICT (key) DO UPDATE SET value = $1::jsonb, updated_at = now()", json.dumps(out))
    return out


async def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="python -m app.transfer")
    ap.add_argument("cmd", choices=["adopt"])
    ap.add_argument("--bridges", choices=["on", "off"], default="off")
    ap.add_argument("--notify", choices=["on", "off"], default="off")
    a = ap.parse_args(argv)

    from . import channels_glue, db
    from .broker.adapter import EmqxAdapter
    from .config import settings
    from .security import audit
    s = settings()
    channels_glue.install()
    ad = EmqxAdapter()
    try:
        await ad.set_service_password(s.emqx_ingest_user, s.emqx_ingest_password)
    finally:
        await ad.close()
    pool = await db.connect()
    try:
        async with pool.acquire() as conn:
            out = await adopt(conn, os.environ.get("MESHGATE_OLD_SECRET_KEY", ""), a.bridges == "on", a.notify == "on", s.meshgate_instance)
        await audit(pool, None, "server.adopt", "system", s.meshgate_instance, out, reason="команда на самия компютър")
    finally:
        await pool.close()
    print("ADOPT " + json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))
