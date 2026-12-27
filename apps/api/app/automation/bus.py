"""AutomationBus — ограничена опашка между ingest и двигателя: put_nowait, при
препълване изхвърля НАЙ-СТАРОТО (брояч). Ingest никога не чака."""

from __future__ import annotations

import asyncio
from collections import deque

from .events import AutoEvent


class AutomationBus:
    def __init__(self, maxsize: int = 5000):
        self.maxsize = maxsize
        self._q: deque[AutoEvent] = deque()
        self._ev = asyncio.Event()
        self.published = 0
        self.dropped = 0

    def publish(self, ev: AutoEvent) -> None:
        """Неблокиращо. O(1)."""
        q = self._q
        if len(q) >= self.maxsize:
            q.popleft()
            self.dropped += 1
        q.append(ev)
        self.published += 1
        if not self._ev.is_set():
            self._ev.set()

    def publish_many(self, evs) -> None:
        for e in evs:
            self.publish(e)

    async def get(self) -> AutoEvent:
        while not self._q:
            self._ev.clear()
            await self._ev.wait()
        return self._q.popleft()

    def get_nowait(self) -> AutoEvent | None:
        return self._q.popleft() if self._q else None

    def __len__(self) -> int:
        return len(self._q)

    def stats(self) -> dict:
        return {"queued": len(self._q), "published": self.published, "dropped": self.dropped,
                "maxsize": self.maxsize}
