"""Home Assistant адаптер (docs/13 §1): Meshtastic възлите стават сензори в
Home Assistant чрез MQTT discovery.

За всеки възел (!hex) се публикуват (retain) discovery конфигурации на
homeassistant/sensor/meshgate_<hex>/<сенз>/config и състояния на
meshgate/<възел>/<сенз> — батерия %, SNR dB и последно текстово съобщение.
Всички сензори на един възел се групират в едно HA устройство.

Публикациите минават през ingest.publish_local с origin marker „ha:meshgate“
(игнорира се от routing engine-а → няма цикъл). Състоянията се тротълват
минимум на MIN_STATE_INTERVAL_S, конфигурацията се праща веднъж на старт
(remain retained на брокера за рестарти на HA)."""

import asyncio
import json
import logging
import time

import asyncpg

log = logging.getLogger("meshgate.ha")

QUEUE_MAX = 500
MIN_STATE_INTERVAL_S = 20.0
NODE_PREFIXES = ("!",)  # Meshtastic възли


def _hex_id(node: str) -> str:
    return node.lstrip("!")


def discovery_config(node: str, entity: str, device_name: str | None = None) -> dict:
    """HA MQTT discovery конфиг за един сензор на възела. `device_name` е
    "{long_name} ({short_name})" от NameResolver; без него — "MeshGate !id"."""
    hex_id = _hex_id(node)
    common = {
        "unique_id": f"meshgate_{hex_id}_{entity}",
        "state_topic": f"meshgate/{node}/{entity}",
        "device": {
            "identifiers": [f"meshgate_{hex_id}"],
            "name": device_name or f"MeshGate {node}",
            "manufacturer": "MeshGate",
            "model": "Meshtastic възел",
        },
    }
    if entity == "battery":
        return {
            **common,
            "name": "Батерия",
            "device_class": "battery",
            "unit_of_measurement": "%",
            "state_class": "measurement",
        }
    if entity == "snr":
        return {
            **common,
            "name": "SNR",
            "unit_of_measurement": "dB",
            "state_class": "measurement",
        }
    if entity == "message":
        return {**common, "name": "Последно съобщение", "icon": "mdi:message-text"}
    if entity == "channel":
        # реалното групиране: в HA може да филтрираш/групираш възли по канал
        return {**common, "name": "Канал", "icon": "mdi:tag"}
    raise ValueError(f"непознат сензор {entity!r}")


# ---------------------------------------------------------------- №21: HA 2.0 — обекти на самия Гейт
GATE_INTERVAL_S = 60.0
TEST_NODE = "!test1234"
TEST_KEEP_S = 120           # пробният възел се маха сам: да не остане измислено устройство в истинския дом
GATE_DEVICE = {"identifiers": ["meshgate_gate"], "name": "MeshGate", "manufacturer": "MeshGate", "model": "Гейт"}
GATE_BASE = "meshgate/gate"
# ключ → (компонент, име, допълнителна конфигурация)
GATE_ENTITIES: dict[str, tuple[str, str, dict]] = {
    "gateways_online": ("sensor", "Гейтове на линия", {"state_class": "measurement", "icon": "mdi:access-point-network"}),
    "anomalies_open": ("sensor", "Отворени аномалии", {"state_class": "measurement", "icon": "mdi:alert-circle-outline"}),
    "quiet_gate": ("binary_sensor", "Тих гейт", {"device_class": "problem", "icon": "mdi:volume-off"}),
}


def gate_discovery(key: str, bridge_id: str | None = None, bridge_name: str | None = None) -> tuple[str, dict]:
    """(тема на конфигурацията, discovery payload). За мост: key='bridge' + bridge_id/bridge_name."""
    if key == "bridge":
        sid = f"bridge_{(bridge_id or '').replace('-', '')[:8]}"
        comp, name, extra = "binary_sensor", f"Мост {bridge_name or bridge_id}: проблем", {"device_class": "problem", "icon": "mdi:bridge"}
    else:
        sid = key
        comp, name, extra = GATE_ENTITIES[key]
    cfg = {"unique_id": f"meshgate_gate_{sid}", "name": name, "state_topic": f"{GATE_BASE}/{sid}/state",
           "device": GATE_DEVICE, **extra}
    if comp in ("binary_sensor", "switch"):
        cfg["payload_on"], cfg["payload_off"] = "ON", "OFF"
    if comp == "switch":
        cfg["command_topic"] = f"{GATE_BASE}/{sid}/set"
        cfg["optimistic"] = False
    return f"homeassistant/{comp}/meshgate_gate/{sid}/config", cfg


def gate_states(snap: dict) -> dict[str, str]:
    """snap: gateways_online, anomalies_open, tokens, airtime_pct, outbound_paused, bridges[{id,name,health}]. → {sid: state}."""
    out = {
        "gateways_online": str(int(snap.get("gateways_online") or 0)),
        "anomalies_open": str(int(snap.get("anomalies_open") or 0)),
        "quiet_gate": "ON" if int(snap.get("gateways_online") or 0) == 0 else "OFF",
    }
    for b in snap.get("bridges") or []:
        out[f"bridge_{str(b['id']).replace('-', '')[:8]}"] = "ON" if b.get("health") == "down" else "OFF"
    return out


def parse_switch(payload: bytes) -> bool | None:
    v = payload.decode("utf-8", "ignore").strip().upper()
    return True if v in ("ON", "1", "TRUE") else False if v in ("OFF", "0", "FALSE") else None


class HomeAssistantEngine:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool
        self.enabled = False
        self.ingest = None  # свързва се в main.py (публикация през ингест)
        self.names = None   # NameResolver (main.py)
        self._dev_names: dict[str, str] = {}
        self.entities: dict[str, list[str]] = {}  # възел → сензори (за статус)
        self._published_configs: set[tuple[str, str]] = set()
        self._last_state: dict[tuple[str, str], float] = {}
        self._queue: asyncio.Queue[tuple[str, dict]] = asyncio.Queue(QUEUE_MAX)
        self._stop = asyncio.Event()
        self._worker: asyncio.Task | None = None
        self.published = 0
        self.bridge = None       # BridgeEngine (main.py) — здраве на мостовете
        self.allow_resume = False
        self._gate_task: asyncio.Task | None = None
        self._gate_cfg_sent: set[str] = set()
        self.gate_last: dict[str, str] = {}
        self._test_task: asyncio.Task | None = None
        self._test_cleared = False

    async def load(self) -> None:
        row = await self.pool.fetchrow(
            "SELECT value FROM settings WHERE key = 'homeassistant'"
        )
        v = json.loads(row["value"]) if row else {}
        v = json.loads(v) if isinstance(v, str) else v
        self.enabled = bool(v.get("enabled"))
        self.allow_resume = bool(v.get("allow_resume"))
        log.info("home assistant: %s", "включен" if self.enabled else "изключен")

    def start(self) -> None:
        self._worker = asyncio.create_task(self._run(), name="ha-adapter")
        self._gate_task = asyncio.create_task(self._gate_loop(), name="ha-gate")

    async def stop(self) -> None:
        self._stop.set()
        if self._gate_task:
            self._gate_task.cancel()
        if self._test_task:
            self._test_task.cancel()
        if self._worker:
            self._worker.cancel()
            try:
                await self._worker
            except (asyncio.CancelledError, Exception):
                pass

    # --- входна точка от ingest (неблокиращо) ------------------------------

    def handle_local(self, topic: str, decoded: dict | None, origin: str) -> None:
        if not self.enabled or not decoded:
            return
        node = decoded.get("node")
        if not isinstance(node, str) or not node.startswith(NODE_PREFIXES):
            return
        try:
            self._queue.put_nowait((node, decoded))
        except asyncio.QueueFull:
            log.warning("home assistant: опашката е пълна — пропускам %s", node)

    async def _run(self) -> None:
        while not self._stop.is_set():
            try:
                node, decoded = await self._queue.get()
                await self._update(node, decoded)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("home assistant: грешка в работника")

    async def _publish(self, topic: str, payload: str, retain: bool) -> None:
        if self.ingest is None:
            return
        await self.ingest.publish_local(
            topic, payload.encode("utf-8"), "ha:meshgate", qos=1, retain=retain
        )
        self.published += 1

    async def _update(self, node: str, decoded: dict) -> None:
        now = time.monotonic()
        ents = self.entities.setdefault(node, [])
        dev_name = None
        if self.names is not None:
            try:
                info = await self.names.info(node)
                if info["origin"] in ("alias", "nodeinfo", "mapreport", "old", "external"):
                    dev_name = await self.names.display(node)
            except Exception:
                log.exception("home assistant: NameResolver пропадна")
        if dev_name and self._dev_names.get(node) != dev_name:
            # името се е променило (или е научено) -> discovery се праща пак
            self._dev_names[node] = dev_name
            self._published_configs = {k for k in self._published_configs if k[0] != node}
        for entity, value in (
            ("battery", decoded.get("battery")),
            ("snr", decoded.get("snr")),
            ("message", decoded.get("text")),
            ("channel", decoded.get("channel")),
        ):
            if value is None:
                continue
            if entity not in ents:
                ents.append(entity)
            # discovery конфигът се праща веднъж на процес (retain на брокера)
            if (node, entity) not in self._published_configs:
                cfg = discovery_config(node, entity, dev_name)
                await self._publish(
                    f"homeassistant/sensor/meshgate_{_hex_id(node)}/{entity}/config",
                    json.dumps(cfg, ensure_ascii=False),
                    retain=True,
                )
                self._published_configs.add((node, entity))
            # тротъл на състоянието
            key = (node, entity)
            if now - self._last_state.get(key, 0.0) < MIN_STATE_INTERVAL_S:
                continue
            self._last_state[key] = now
            # цели числа без десетични (55, не 55.0); дробните с 1 знак
            state = (format(float(value), "g")
                     if isinstance(value, (int, float)) else str(value))
            await self._publish(f"meshgate/{node}/{entity}", str(state), retain=True)

    async def clear_test(self) -> None:
        """Маха пробния възел от брокера и от Home Assistant (празно retained съобщение = изтрий)."""
        for entity in ("battery", "message"):
            await self._publish(f"homeassistant/sensor/meshgate_{_hex_id(TEST_NODE)}/{entity}/config", "", retain=True)
            await self._publish(f"meshgate/{TEST_NODE}/{entity}", "", retain=True)
        self.entities.pop(TEST_NODE, None)

    async def _clear_test_later(self) -> None:
        try:
            await asyncio.sleep(TEST_KEEP_S)
            await self.clear_test()
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("home assistant: чистене на пробния възел")

    async def publish_test(self) -> str:
        """Бутон „Тест“: изкуствен възел !test1234, за да се види в HA веднага."""
        node = TEST_NODE
        for entity, value in (("battery", 99), ("message", "тестово от MeshGate")):
            cfg = discovery_config(node, entity)
            await self._publish(
                f"homeassistant/sensor/meshgate_{_hex_id(node)}/{entity}/config",
                json.dumps(cfg, ensure_ascii=False), retain=True,
            )
            await self._publish(f"meshgate/{node}/{entity}", str(value), retain=True)
        self.entities.setdefault(node, ["battery", "message"])
        if self._test_task:
            self._test_task.cancel()
        self._test_task = asyncio.create_task(self._clear_test_later(), name="ha-test-clear")
        return node

    # --- №21: обекти на самия Гейт ----------------------------------------
    async def gate_snapshot(self) -> dict:
        pool = self.pool
        online = await pool.fetchval("SELECT count(*)::int FROM gateways WHERE last_heard > now() - interval '10 minutes'") or 0
        anomalies = await pool.fetchval("SELECT count(*)::int FROM net_anomalies WHERE status <> 'resolved'") or 0
        snap = {"gateways_online": online, "anomalies_open": anomalies, "tokens": 0.0, "airtime_pct": 0.0,
                "outbound_paused": False, "bridges": self.bridge.summary() if self.bridge is not None else []}
        return snap

    async def publish_gate(self) -> dict[str, str]:
        """Конфигурации (веднъж на сензор) + състояния на обектите на Гейта. Връща {sid: състояние}."""
        snap = await self.gate_snapshot()
        states = gate_states(snap)
        names = {f"bridge_{str(b['id']).replace('-', '')[:8]}": b for b in snap["bridges"]}
        for sid in states:
            if sid not in self._gate_cfg_sent:
                topic, cfg = gate_discovery("bridge", names[sid]["id"], names[sid]["name"]) if sid in names else gate_discovery(sid)
                await self._publish(topic, json.dumps(cfg, ensure_ascii=False), retain=True)
                self._gate_cfg_sent.add(sid)
            await self._publish(f"{GATE_BASE}/{sid}/state", states[sid], retain=True)
        self.gate_last = states
        return states

    async def _gate_loop(self) -> None:
        while not self._stop.is_set():
            try:
                if self.ingest is not None and not self._test_cleared:      # останал пробен възел от предишно пускане
                    await self.clear_test()
                    self._test_cleared = True
                if self.enabled and self.ingest is not None:
                    await self.publish_gate()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("home assistant: обекти на Гейта")
            await asyncio.sleep(GATE_INTERVAL_S)

    def published_view(self) -> dict:
        """„Какво публикуваме“: обекти на Гейта (последни състояния) за UI."""
        gate = []
        for sid, st in self.gate_last.items():
            comp = GATE_ENTITIES[sid][0] if sid in GATE_ENTITIES else "binary_sensor"
            name = GATE_ENTITIES[sid][1] if sid in GATE_ENTITIES else None
            gate.append({"id": sid, "component": comp, "name": name, "state": st, "topic": f"{GATE_BASE}/{sid}/state",
                         "command_topic": f"{GATE_BASE}/{sid}/set" if comp == "switch" else None})
        return {"gate": gate, "allow_resume": self.allow_resume,
                "node_sensors": ["battery", "snr", "message", "channel"]}

    def counters(self) -> dict:
        nodes = len(self.entities)
        return {
            "enabled": self.enabled,
            "nodes": nodes,
            "entities": sum(len(v) for v in self.entities.values()),
            "published": self.published,
        }
