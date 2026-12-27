"""POST /v1/ext/notify — друг продукт от комплекта праща известие, Гейтът го доставя през своите
канали. Логиката е тук (без FastAPI), за да се тества с подменени `pool`/`notify`.

Правила:
  * цел: `channel` (id или име на настроен канал) ИЛИ `kind` (всички ВКЛЮЧЕНИ канали от този вид);
  * изключен канал, посочен по име → резултат „пропуснат“ (не се праща);
  * праща се веднага: без филтри по важност/тихи часове на канала (викащият сам решава);
  * всяка доставка се записва в журнала на известията (source='ext') — същия, който ползва „Проба“."""
from __future__ import annotations

import asyncio
import re
import time
import uuid
from typing import Any

from ..channels import adapters
from ..notify import center

SEND_TIMEOUT_S = 20
MAX_TARGETS = 20
SEVERITIES = ("info", "important", "critical")
LINK_RE = re.compile(r"^https?://\S{1,480}$", re.I)


class NotifyError(Exception):
    def __init__(self, status: int, code: str):
        super().__init__(code)
        self.status, self.code = status, code


def _check_link(link: str | None) -> str | None:
    if not link:
        return None
    if not LINK_RE.match(link.strip()):
        raise NotifyError(422, "link: само http(s) адрес до 500 знака")
    return link.strip()


async def resolve_targets(pool, channel: str | None, kind: str | None) -> list[dict]:
    if not channel and not kind:
        raise NotifyError(422, "нужно е channel или kind")
    if channel:
        try:
            uuid.UUID(channel)
            rows = await pool.fetch("SELECT * FROM notification_channels WHERE id = $1::uuid", channel)
        except ValueError:
            rows = await pool.fetch("SELECT * FROM notification_channels WHERE lower(name) = lower($1)", channel)
        if kind:
            rows = [r for r in rows if r["kind"] == kind]
    else:
        if kind not in adapters.KINDS:
            raise NotifyError(422, f"непознат вид „{kind}“")
        rows = await pool.fetch(
            "SELECT * FROM notification_channels WHERE kind = $1 AND enabled ORDER BY name LIMIT $2", kind, MAX_TARGETS)
    if not rows:
        raise NotifyError(404, "channel_not_found")
    return [dict(r) for r in rows][:MAX_TARGETS]


async def send(pool, notify, *, channel: str | None, kind: str | None, title: str | None, text: str,
               severity: str, link: str | None, token_name: str, full=None) -> dict:
    """Доставя и записва; връща {ok, delivered, failed, results:[{channel, kind, ok, ms, error}]}.
    `full(row)` слива тайните на канала (по подразбиране — routes.notifications._full)."""
    if severity not in SEVERITIES:
        raise NotifyError(422, f"severity: {'|'.join(SEVERITIES)}")
    link = _check_link(link)
    if full is None:
        from ..routes.notifications import _full as full
    targets = await resolve_targets(pool, channel, kind)
    out = adapters.Outgoing(message=text, topic=f"ext/{token_name}", severity=severity,
                            title=(title or None), link=link)
    topic = f"ext/{token_name}"[:200]

    async def one(row: dict) -> dict:
        res: dict[str, Any] = {"channel": row["name"], "kind": row["kind"], "ok": False, "ms": 0, "error": None}
        if not row.get("enabled"):
            res.update(skipped=True, error="каналът е изключен")
            return res
        ch = full(row)
        t0 = time.monotonic()
        try:
            if ch.get("config_error"):
                raise ValueError(ch["config_error"])
            await asyncio.wait_for(adapters.deliver(notify._client, ch["kind"], ch["config"] or {}, out),
                                   timeout=SEND_TIMEOUT_S)
            res["ok"] = True
        except Exception as exc:
            raw = str(exc)[:300] or type(exc).__name__
            res["error"] = center.humanize_error(raw)
            res["_raw"] = raw
        res["ms"] = int((time.monotonic() - t0) * 1000)
        await notify._log(ch, topic, (f"{title}\n{text}" if title else text), "sent" if res["ok"] else "failed",
                          res.get("_raw"), source="ext", latency_ms=res["ms"],
                          event_ref=f"ext:{token_name}"[:200], reason=f"външен продукт: {token_name}")
        res.pop("_raw", None)
        return res

    results = await asyncio.gather(*(one(r) for r in targets))
    delivered = sum(1 for r in results if r["ok"])
    return {"ok": delivered > 0, "delivered": delivered, "failed": sum(1 for r in results if not r["ok"] and not r.get("skipped")),
            "results": results}
