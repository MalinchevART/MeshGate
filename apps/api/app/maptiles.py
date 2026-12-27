"""Подложка за „Карта“: географски плочки през MeshGate, с кеш на диска (както в MeshControl).

Браузърът говори само с MeshGate; навън пита сървърът и пази полученото, затова картата е лека и видяното остава и без
интернет. Без интернет и без кеш се вижда вграденият контур на държавите."""
from __future__ import annotations

import asyncio
import logging
import os
import pathlib
import time

import httpx

log = logging.getLogger("meshgate.maptiles")

ESRI = "https://server.arcgisonline.com/ArcGIS/rest/services/"
SOURCES = {
    "street": ESRI + "World_Street_Map/MapServer/tile/{z}/{y}/{x}",
    "topo": ESRI + "World_Topo_Map/MapServer/tile/{z}/{y}/{x}",
    "satellite": ESRI + "World_Imagery/MapServer/tile/{z}/{y}/{x}",
}
MAX_Z = 18
KEEP_S = 60 * 86400
MAX_BYTES = 300 * 1024 * 1024
OFFLINE_S = 60.0


def valid(src: str, z: int, x: int, y: int) -> bool:
    return src in SOURCES and 0 <= z <= MAX_Z and 0 <= x < 2 ** z and 0 <= y < 2 ** z


def kind(data: bytes) -> str | None:
    """Само истинска картинка: страница с грешка вместо плочка не се кешира."""
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    return None


class Tiles:
    def __init__(self, root: str | None = None, fetch=None):
        self.root = pathlib.Path(root or os.environ.get("MESHGATE_TILE_DIR") or "/tmp/meshgate-tiles")
        self.fetch = fetch or self._http
        self.offline_until = 0.0
        self._sem = asyncio.Semaphore(8)
        self._client: httpx.AsyncClient | None = None
        self._writes = 0

    async def _http(self, url: str) -> bytes:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=8.0, headers={"User-Agent": "MeshGate"})
        r = await self._client.get(url)
        r.raise_for_status()
        return r.content

    async def get(self, src: str, z: int, x: int, y: int) -> tuple[bytes, str] | None:
        p = self.root / src / str(z) / str(x) / str(y)
        old = None
        try:
            old = p.read_bytes()
            if time.time() - p.stat().st_mtime < KEEP_S and kind(old):
                return old, kind(old)
        except OSError:
            pass
        if time.monotonic() >= self.offline_until:
            try:
                async with self._sem:
                    data = await self.fetch(SOURCES[src].format(z=z, x=x, y=y))
                ct = kind(data)
                if ct:
                    self._save(p, data)
                    return data, ct
            except httpx.HTTPStatusError as e:      # една липсваща плочка не е „няма интернет“
                if e.response.status_code >= 500 or e.response.status_code == 429:
                    self.offline_until = time.monotonic() + OFFLINE_S
            except Exception as e:      # noqa: BLE001 — без интернет: старото от кеша или контурът
                self.offline_until = time.monotonic() + OFFLINE_S
                log.info("карта: подложката не отговаря (%s), нов опит след %d s", type(e).__name__, OFFLINE_S)
        return (old, kind(old)) if old and kind(old) else None

    def _save(self, p: pathlib.Path, data: bytes) -> None:
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_suffix(".tmp")
            tmp.write_bytes(data)
            tmp.replace(p)
            self._writes += 1
            if self._writes % 500 == 0:
                self._trim()
        except OSError:
            log.debug("карта: кешът не се записа", exc_info=True)

    def _trim(self) -> None:
        files = sorted(((f.stat().st_mtime, f.stat().st_size, f) for f in self.root.rglob("*") if f.is_file()), key=lambda t: t[0])
        total = sum(f[1] for f in files)
        for _m, size, f in files:
            if total <= MAX_BYTES * 0.8:
                break
            f.unlink(missing_ok=True)
            total -= size


tiles = Tiles()
