"""П3: „Имена от картата" — отделен абонамент само за темата на картата
(msh/<регион>/2/map/#). MAP_REPORT носи име, модел, роля, фърмуер и груба позиция
за целия регион. Получените съобщения отиват САМО в обогатяването — не в
packet_obs, не в пакетите, не в статистиките и не през мостовете (това не е
трафик). Изключено по подразбиране (settings.map_names.enabled=false).

Отделен клиент вместо тема в моста: мостът смесва абонамента с защити, дедуп и
републикуване в EMQX — тук трябва точно обратното."""

import asyncio
import json
import logging

import aiomqtt

from ..ingest.obs_writer import decode_mesh
from ..mqtt_sub import subscribe as subscribe_checked
from .observations import extract

log = logging.getLogger("meshgate.mapnames")

DEFAULTS = {"enabled": False, "host": "mqtt.meshtastic.org", "port": 1883,
            "region": "EU_868", "username": "meshdev", "password": "large4cats"}
ORIGIN = "map-names"
MAP_CONF_CAP = 0.9    # равно на mapreport; име от картата не бие NODEINFO


def validate(body: dict) -> list[str]:
    errs = []
    for k, v in body.items():
        if k not in DEFAULTS:
            errs.append(f"unknown:{k}")
        elif k == "enabled" and not isinstance(v, bool):
            errs.append("enabled:bool")
        elif k == "port" and not (isinstance(v, int) and not isinstance(v, bool) and 1 <= v <= 65535):
            errs.append("port:1-65535")
        elif k in ("host", "region", "username", "password") and not isinstance(v, str):
            errs.append(f"{k}:str")
    if isinstance(body.get("region"), str) and ("/" in body["region"] or "#" in body["region"]
                                                or "+" in body["region"] or not body["region"].strip()):
        errs.append("region:bad")
    if isinstance(body.get("host"), str) and not body["host"].strip():
        errs.append("host:empty")
    return errs


class MapNamesService:
    def __init__(self, pool, enricher):
        self.pool = pool
        self.enricher = enricher
        self.cfg = dict(DEFAULTS)
        self.counters = {"received": 0, "new_names": 0, "errors": 0}
        self.state = "off"       # off | connecting | up | error
        self.last_error: str | None = None
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()
        self._changed = asyncio.Event()

    # ---- настройки ----
    async def load(self) -> dict:
        v = await self.pool.fetchval("SELECT value FROM settings WHERE key='map_names'")
        if isinstance(v, str):
            v = json.loads(v)
        self.cfg = {**DEFAULTS, **{k: x for k, x in (v or {}).items() if k in DEFAULTS}}
        return self.cfg

    async def save(self, patch: dict) -> dict:
        await self.load()
        self.cfg.update(patch)
        await self.pool.execute(
            "INSERT INTO settings (key, value) VALUES ('map_names', $1::jsonb)"
            " ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value", json.dumps(self.cfg))
        self._changed.set()
        return self.public()

    def public(self) -> dict:
        return {**{k: v for k, v in self.cfg.items() if k != "password"},
                "password_set": bool(self.cfg.get("password"))}

    # ---- вход: само към обогатяването ----
    def handle(self, topic: str, payload: bytes) -> bool:
        self.counters["received"] += 1
        mesh = decode_mesh(topic, payload, None)
        if not mesh or mesh.get("packet_type") != "meshtastic-map":
            return False
        sender = (mesh.get("node_id") or "").lower() or None
        gateway = (mesh.get("gateway_id") or "").lower() or None
        obs, _ = extract(mesh, sender, gateway, None, None, 0.0)
        if any(o.attr == "long_name" and o.key() not in self.enricher._attrs for o in obs):
            self.counters["new_names"] += 1
        self.enricher.collect(mesh, sender, gateway, ORIGIN, None, conf_cap=MAP_CONF_CAP)
        return True

    # ---- жизнен цикъл ----
    def start(self) -> None:
        if self._task is None:
            self._stop.clear()
            self._task = asyncio.create_task(self._loop(), name="map-names")

    async def stop(self) -> None:
        self._stop.set()
        self._changed.set()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass
            self._task = None

    async def _wait(self, timeout: float) -> None:
        try:
            await asyncio.wait_for(self._changed.wait(), timeout)
        except asyncio.TimeoutError:
            pass
        self._changed.clear()

    async def _loop(self) -> None:
        backoff = 5.0
        while not self._stop.is_set():
            try:
                await self.load()
                if not self.cfg["enabled"]:
                    self.state = "off"
                    await self._wait(15)
                    continue
                self.state = "connecting"
                c = self.cfg
                async with aiomqtt.Client(
                        hostname=c["host"], port=c["port"], identifier="meshgate-mapnames",
                        timeout=10.0, username=c["username"] or None,
                        password=c["password"] or None) as client:
                    await subscribe_checked(client, f"msh/{c['region']}/2/map/#")
                    self.state, self.last_error, backoff = "up", None, 5.0
                    log.info("map-names: абонамент msh/%s/2/map/# на %s", c["region"], c["host"])
                    async for m in client.messages:
                        if self._changed.is_set():
                            break           # настройките се промениха → нов цикъл
                        try:
                            self.handle(str(m.topic), bytes(m.payload))
                        except Exception:
                            self.counters["errors"] += 1
                self._changed.clear()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.state, self.last_error = "error", str(exc)[:200]
                log.warning("map-names: %s, нов опит след %.0fs", exc, backoff)
                await self._wait(backoff)
                backoff = min(backoff * 2, 300.0)
