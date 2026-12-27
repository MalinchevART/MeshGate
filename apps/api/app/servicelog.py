"""Дневникът на самата програма, разделен по сервис — за „Свали лог“ в „Брокер“.

Пази в паметта последните редове от старта насам (в контейнера ги има и целите, с docker logs). Един ред отива при
сервиса, чийто модул го е написал. Пароли и ключове не се пишат в дневника по правило на проекта."""
from __future__ import annotations

import collections
import logging

KEEP = 4000
SERVICES = {
    "mqtt": ("meshgate.broker", "meshgate.emqx", "meshgate.zones", "aiomqtt", "mqtt"),
    "database": ("meshgate.db", "meshgate.readcache", "asyncpg", "meshgate.retention"),
    "ingest": ("meshgate.ingest", "meshgate.enrich", "meshgate.reread", "meshgate.obs"),
    "bridges": ("meshgate.bridge",),
    "queues": ("meshgate.automation", "meshgate.ext", "meshgate.outbound", "meshgate.routing", "meshgate.notify"),
    "backup": ("meshgate.backup",),
}


class Ring(logging.Handler):
    def __init__(self, keep: int = KEEP):
        super().__init__(logging.INFO)
        self.rows: collections.deque = collections.deque(maxlen=keep)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.rows.append((record.name, record.levelno, self.format(record)))
        except Exception:      # noqa: BLE001 — дневникът не бива да събаря нищо
            pass

    def lines(self, service: str | None = None, level: int = 0) -> list[str]:
        pre = SERVICES.get(service or "")
        return [t for n, lv, t in list(self.rows) if lv >= level and (pre is None or n.startswith(pre))]


ring = Ring()
ring.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))


def install() -> None:
    root = logging.getLogger()
    if ring not in root.handlers:
        root.addHandler(ring)
