"""Кратък кеш за тежките четения на таблата (24-часови обобщения, списъци със стотици редове).

Няколко отворени екрана питат едно и също на 10–30 s; без кеш всеки раздел пуска същите заявки наново и всички
останали чакат. Тук: един и същ въпрос се смята веднъж (single-flight), отговорът важи `ttl` секунди, а после до
`stale` секунди се връща старият веднага, докато новият се смята отзад. Промяна от потребител → drop(префикс).
Само в паметта на процеса; грешка не се кешира."""
from __future__ import annotations

import asyncio
import functools
import inspect
import logging
import time
from typing import Any, Awaitable, Callable

log = logging.getLogger("meshgate.readcache")
MAX_KEYS = 256


class ReadCache:
    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self._v: dict[str, tuple[float, Any]] = {}
        self._run: dict[str, asyncio.Task] = {}
        self._gen: dict[str, int] = {}
        self._clock = clock
        self.stats = {"hit": 0, "stale": 0, "miss": 0}

    async def get(self, key: str, ttl: float, make: Callable[[], Awaitable[Any]], stale: float = 0.0) -> Any:
        hit = self._v.get(key)
        if hit is not None:
            age = self._clock() - hit[0]
            if age < ttl:
                self.stats["hit"] += 1
                return hit[1]
            if age < ttl + stale:
                self.stats["stale"] += 1
                self._start(key, make)
                return hit[1]
        self.stats["miss"] += 1
        # shield: ако един клиент се откаже, смятането продължава за останалите
        return await asyncio.shield(self._start(key, make))

    def _start(self, key: str, make: Callable[[], Awaitable[Any]]) -> asyncio.Task:
        t = self._run.get(key)
        if t is None or t.done():
            t = self._run[key] = asyncio.create_task(self._fill(key, make), name=f"readcache:{key}")
            t.add_done_callback(_quiet)
        return t

    async def _fill(self, key: str, make: Callable[[], Awaitable[Any]]) -> Any:
        gen = self._gen.get(key, 0)
        try:
            v = await make()
            if self._gen.get(key, 0) == gen:          # drop() по време на смятането → резултатът вече е стар
                if len(self._v) >= MAX_KEYS and key not in self._v:
                    self._v.pop(min(self._v, key=lambda k: self._v[k][0]))
                self._v[key] = (self._clock(), v)
            return v
        finally:
            if self._run.get(key) is asyncio.current_task():
                self._run.pop(key, None)

    def drop(self, *prefixes: str) -> None:
        for d in (self._v, self._run):
            for k in [k for k in d if k.startswith(prefixes)]:
                self._gen[k] = self._gen.get(k, 0) + 1
                d.pop(k, None)
        if len(self._gen) > MAX_KEYS * 4:
            self._gen = {k: g for k, g in self._gen.items() if k in self._run or k in self._v}


def _quiet(t: asyncio.Task) -> None:
    if not t.cancelled() and t.exception() is not None:
        log.debug("readcache: %s: %r", t.get_name(), t.exception())


def cached_read(name: str, ttl: float, stale: float = 0.0):
    """Декоратор за GET маршрут: ключът са параметрите на заявката (без request и user — отговорът е еднакъв за
    всички с право да го четат; правата се проверяват от Depends ПРЕДИ тялото)."""
    def deco(fn):
        @functools.wraps(fn)
        async def wrap(*a, **kw):
            request = kw.get("request")          # пряко извикване от друг модул → без кеш
            cache = getattr(request.app.state, "readcache", None) if request is not None and not a else None
            if cache is None:
                return await fn(*a, **kw)
            args = ",".join(f"{k}={kw[k]!r}" for k in sorted(kw) if k not in ("request", "user"))
            return await cache.get(f"{name}:{args}", ttl, lambda: fn(*a, **kw), stale)
        # модул с „from __future__ import annotations“: типовете се разчитат тук, иначе FastAPI ги търси в този файл
        wrap.__signature__ = inspect.signature(fn, eval_str=True)
        return wrap
    return deco


def drop(app, *prefixes: str) -> None:
    c = getattr(app.state, "readcache", None)
    if c is not None:
        c.drop(*prefixes)
