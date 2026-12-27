"""Втори слушател в процеса на API-то, само за спасителния вход. Портът се публикува единствено на 127.0.0.1."""
from __future__ import annotations

import contextlib
import logging
import os

import uvicorn

from .app import app

log = logging.getLogger("meshgate.rescue")


class _Server(uvicorn.Server):
    @contextlib.contextmanager
    def capture_signals(self):          # сигналите са на главния сървър
        yield


async def serve(pool) -> None:
    port = int(os.environ.get("MESHGATE_RESCUE_PORT", "8977") or 0)
    if not port:
        return
    app.state.pool = pool
    # извън контейнер слуша само на самия компютър; в контейнера това го прави публикуваният порт
    host = os.environ.get("MESHGATE_RESCUE_BIND", "127.0.0.1")
    try:
        await _Server(uvicorn.Config(app, host=host, port=port, log_level="warning", access_log=False, lifespan="off")).serve()
    except (OSError, SystemExit) as exc:   # зает порт не бива да спре гейта
        log.error("спасителният вход не тръгна на порт %s: %s", port, exc)
