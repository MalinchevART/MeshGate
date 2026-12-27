"""Bridge engine: управлява outbound връзките, прилага правилата, пише
журнал на решенията. Провал на външната връзка НЕ смущава локалния поток."""

import asyncio
import json
import logging
import time
from dataclasses import dataclass, field

import aiomqtt
import asyncpg
from paho.mqtt.packettypes import PacketTypes
from paho.mqtt.properties import Properties as PahoProps

from ..automation.events import safe_instance
from ..bus import bus
from ..config import settings
from ..ingest.mesh_decode import topic_parts
from ..ingest.obs_writer import ObsWriter, decode_mesh, obs_from_mesh
from ..mqtt_sub import subscribe as subscribe_checked
from ..ingest.origin import signed_props
from ..policy.downlink import radio_command_topic
from ..policy.match import PolicyCtx, hops_of
from ..zones.classify import namespace_zone
from .counters import FLUSH_SQL, BridgeStats, flush_rows
from .guards import (
    BLOCK, GUARD_NAMES, WOULD_BLOCK, GuardSet, Result, Shared, decode_ctx, legacy_config,
)
from .secret import unseal
from .tls import tls_context
from .rules import BridgePolicy, Decision, Rule
from ..testnet.catalog import BRIDGE_HOST as TEST_BRIDGE_HOST
from ..testnet.catalog import BRIDGE_NAME as TEST_BRIDGE_NAME
from ..testnet.catalog import TOPIC_PREFIX as TEST_TOPIC_PREFIX

FLUSH_EVERY_S = 60.0
WS_EVERY_S = 2.0
STATE_EVENT_MIN_GAP_S = 5.0

log = logging.getLogger("meshgate.bridge")


def client_id(kind: str, bid: str) -> str:
    """Име пред външния брокер. Копие на друг компютър (MESHGATE_INSTANCE) се представя с друго — иначе двата сървъра
    взаимно си затварят връзката: брокерът пуска само един клиент с едно име."""
    inst = safe_instance(settings().meshgate_instance)
    return f"meshgate-{kind}-{bid[:8]}" + ("" if inst == "main" else f"-{inst[:16]}")


@dataclass
class BridgeState:
    id: str
    name: str
    remote_host: str
    remote_port: int
    remote_username: str | None = None
    remote_password: str | None = None
    tls_mode: str = "plain"
    topic_map: list[dict] = field(default_factory=list)
    policy: BridgePolicy = field(default_factory=BridgePolicy)
    direction: str = "outbound"  # outbound | bidirectional | inbound
    health: str = "unknown"  # up | down | unknown
    last_error: str | None = None
    counters: dict = field(
        default_factory=lambda: {"forwarded": 0, "rejected": 0, "rate_limited": 0, "loop_blocked": 0}
    )
    connected_at: float | None = None
    role: str = "public_feed"
    region_filter: str | None = None

    def new_counters(self) -> None:
        if self.direction == "inbound":
            self.counters = {"received": 0, "published": 0, "deduped": 0, "echo_blocked": 0}


class BridgeEngine:
    # торбата с ключове (ingest.key_bag, закача се в main.py): Bulgaria, Sofia… са с фабричния ключ, но не са по име в psk_map
    key_bag_fn = staticmethod(lambda: None)

    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool
        self.bridges: dict[str, BridgeState] = {}
        self._clients: dict[str, aiomqtt.Client] = {}
        self._local_pub = None  # inbound: локален издател към нашия брокер
        # Ф2: защити на входящите мостове (guards.py). Общото състояние (кръстосан
        # дедуп) е в Shared; по мост — GuardSet (настройки + състояние) и
        # BridgeStats (броячи 1m/15m/24h, примери, flush към bridge_counters_1m)
        self.shared = Shared()
        self.guard_sets: dict[str, GuardSet] = {}
        self.stats: dict[str, BridgeStats] = {}
        # №27: входящите половини не тръгват, докато main.py не закачи obs/psk и не пусне ingest
        self.hold_inbound = False
        self._maint_task: asyncio.Task | None = None
        self._last_state_event: dict[str, float] = {}
        # Ф1 (N3): общ ObsWriter (main.py го закача) — копието, което дедупът
        # реже, се записва като ухо (мост, гейт) ПРЕДИ да бъде изхвърлено
        self.obs: ObsWriter | None = None
        self.analytics = None            # Ф7: AnalyticsCollector (копията, които кръстосаният дедуп реже)
        self.ext = None                  # Ф9: ExtHub (bridge.counters към /v1/ext/ws)
        # Ф4: policy runtime (main.py го закача) — edge етап преди републикуване
        self.policy = None
        self.zone_denied = 0   # ФZ: отказани от матрицата (изходящи към мост)
        self.on_identity = None   # П2: кука (mesh, topic, origin) за NODEINFO/MAP_REPORT, спрян от защита (main.py)
        self.psk_map_fn = lambda: {}  # ключовете за криптирани канали (ingest.psk_map)
        # по мост: до две половини — "out" (локално -> remote) и "in" (remote -> локално)
        self._tasks: dict[str, dict[str, asyncio.Task]] = {}
        # settings.bridge_outbound_enabled (профилите); липсващ ред = разрешено
        self.outbound_enabled: bool = True
        self._queues: dict[str, asyncio.Queue] = {}
        self._stop = asyncio.Event()

    # --- управление ---

    async def load(self) -> None:
        # №14: две едновременни load() не бива да създават по две задачи за една половина
        lock = self.__dict__.setdefault("_load_lock", asyncio.Lock())
        async with lock:
            await self._load_locked()

    async def _load_locked(self) -> None:
        rows = await self.pool.fetch(
            "SELECT id, name, remote_host, remote_port, direction, remote_username,"
            " remote_password, topic_map, rate_limit_per_min, role, region_filter, tls_mode"
            " FROM bridge_configs WHERE enabled"
        )
        existing = {str(r["id"]) for r in await self.pool.fetch("SELECT id FROM bridge_configs")}
        # сменен адрес, порт, потребител, парола или TLS → връзката се отваря наново, с новите данни
        for r in rows:
            b = self.bridges.get(str(r["id"]))
            if b is not None and (b.remote_host, b.remote_port, b.remote_username, b.remote_password, b.tls_mode,
                                  json.dumps(b.topic_map)) != (
                    r["remote_host"], r["remote_port"], r["remote_username"], unseal(r["remote_password"]),
                    r.get("tls_mode") or "plain", json.dumps(json.loads(r["topic_map"]))):
                await self._stop_bridge(str(r["id"]))
        for bid in set(self.stats) - existing:  # изтрит мост
            self.stats.pop(bid, None)
            self.guard_sets.pop(bid, None)
        raw = await self.pool.fetchval(
            "SELECT value FROM settings WHERE key = 'bridge_outbound_enabled'"
        )
        try:
            self.outbound_enabled = (json.loads(raw) if raw is not None else True) is not False
        except (TypeError, ValueError):
            self.outbound_enabled = True
        wanted = {str(r["id"]) for r in rows}
        for bid in set(self.bridges) - wanted:
            await self._stop_bridge(bid)
        for r in rows:
            bid = str(r["id"])
            rules_rows = await self.pool.fetch(
                "SELECT kind, topic_pattern, payload_type, priority, reason"
                " FROM bridge_rules WHERE bridge_id = $1",
                r["id"],
            )
            policy = BridgePolicy(
                rules=[
                    Rule(
                        kind=x["kind"],
                        topic_pattern=x["topic_pattern"],
                        payload_type=x["payload_type"],
                        priority=x["priority"],
                        reason=x["reason"] or "",
                    )
                    for x in rules_rows
                ],
                rate_limit_per_min=r["rate_limit_per_min"],
            )
            prev = self.bridges[bid].policy if bid in self.bridges else None
            if prev is not None:                     # №32: лимитът/дедупът не започват отначало при презареждане
                if prev.limiter is not None:
                    prev.limiter.per_minute = r["rate_limit_per_min"]
                    policy.limiter = prev.limiter
                if prev.dedupe is not None:
                    policy.dedupe = prev.dedupe
            await self._load_guards(bid, r["rate_limit_per_min"])
            await self.ensure_stats(bid)
            if bid in self.bridges:
                self.bridges[bid].role = r["role"]
                self.bridges[bid].region_filter = r["region_filter"]
                self.bridges[bid].policy = policy
                self.bridges[bid].topic_map = json.loads(r["topic_map"])
                self.bridges[bid].remote_username = r["remote_username"]
                self.bridges[bid].remote_password = unseal(r["remote_password"])
            else:
                self.bridges[bid] = BridgeState(
                    id=bid,
                    name=r["name"],
                    remote_host=r["remote_host"],
                    remote_port=r["remote_port"],
                    remote_username=r["remote_username"],
                    remote_password=unseal(r["remote_password"]),
                    tls_mode=r.get("tls_mode") or "plain",
                    topic_map=json.loads(r["topic_map"]),
                    policy=policy,
                    direction=r["direction"],
                    role=r["role"],
                    region_filter=r["region_filter"],
                )
                self.bridges[bid].new_counters()
                self._queues[bid] = asyncio.Queue(maxsize=1000)
            self.bridges[bid].direction = r["direction"]
            await self._sync_tasks(bid)
        log.info("bridge: заредени %d активни моста", len(self.bridges))

    # --- Ф2: защити и броячи ---

    async def _load_guards(self, bid: str, rate_limit_per_min: int) -> None:
        """Чете bridge_guards (липсващите редове се допълват с legacy стойности —
        нови защити/мостове, създадени извън API) и обновява GuardSet-а на място,
        за да се запази състоянието на дубликатите и лимитите."""
        defaults = legacy_config(rate_limit_per_min)
        have = {r["guard"] for r in await self.pool.fetch(
            "SELECT guard FROM bridge_guards WHERE bridge_id=$1", bid)}
        missing = [g for g in GUARD_NAMES if g not in have]
        if missing:
            await self.pool.executemany(
                "INSERT INTO bridge_guards (bridge_id, guard, enabled, mode, params)"
                " VALUES ($1,$2,true,$3,$4::jsonb) ON CONFLICT DO NOTHING",
                [(bid, g, defaults[g]["mode"], json.dumps(defaults[g]["params"])) for g in missing],
            )
        cfg = {}
        for r in await self.pool.fetch(
            "SELECT guard, enabled, mode, params FROM bridge_guards WHERE bridge_id=$1", bid
        ):
            if r["guard"] in GUARD_NAMES:
                p = r["params"]
                cfg[r["guard"]] = {"enabled": r["enabled"], "mode": r["mode"],
                                   "params": json.loads(p) if isinstance(p, str) else dict(p)}
        gs = self.guard_sets.get(bid)
        if gs is None:
            self.guard_sets[bid] = GuardSet(bid, self.shared, cfg)
        else:
            for name, c in cfg.items():
                gs.set(name, c)

    def apply_guard(self, bid: str, guard: str, cfg: dict) -> None:
        """Прилага промяна на защита веднага (без рестарт, ≤2 s по спецификация)."""
        gs = self.guard_sets.get(bid)
        if gs is not None and guard in GUARD_NAMES:
            gs.set(guard, cfg)

    async def ensure_stats(self, bid: str) -> BridgeStats:
        st = self.stats.get(bid)
        if st is None:
            rows = await self.pool.fetch(
                "SELECT guard, verdict, minute, n FROM bridge_counters_1m"
                " WHERE bridge_id=$1 AND minute > now() - interval '25 hours'", bid)
            st = self.stats.get(bid)
            if st is None:
                st = BridgeStats()
                st.warm((r["guard"], r["verdict"], r["minute"], r["n"]) for r in rows)
                self.stats[bid] = st
        return st

    def start(self) -> None:
        if self._maint_task is None:
            self._maint_task = asyncio.create_task(self._maintenance_loop(), name="bridge-counters")

    async def refresh_own_nodes(self) -> int:
        """№20: собствени нодове = чути през „own“ зона последните 7 дни (за защита `sample`)."""
        rows = await self.pool.fetch(
            "SELECT DISTINCT from_node FROM packets WHERE zone = 'own' AND from_node IS NOT NULL"
            " AND ts > now() - interval '7 days' LIMIT 20000")
        own = set()
        for r in rows:
            try:
                own.add(int(str(r["from_node"]).lstrip("!"), 16))
            except ValueError:
                pass
        self.shared.own_nodes = own
        return len(own)

    async def _maintenance_loop(self) -> None:
        last_flush = time.monotonic()
        last_own = -1e9
        while True:
            await asyncio.sleep(WS_EVERY_S)
            try:
                if time.monotonic() - last_own >= 300:
                    last_own = time.monotonic()
                    try:
                        await self.refresh_own_nodes()
                    except Exception:
                        log.exception("bridge: собствени нодове")
                ext = getattr(self, "ext", None)
                want_ext = ext is not None and ext.wants("bridge.counters")
                if bus.has_subscribers() or want_ext:
                    ev = self.counters_event()
                    bus.publish({"type": "bridge.counters", "data": ev})
                    if want_ext:
                        ext.emit("bridge.counters", ev, ev.get("ts"))
                if time.monotonic() - last_flush >= FLUSH_EVERY_S:
                    last_flush = time.monotonic()
                    await self.flush_counters()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("bridge: броячи (ws/flush)")

    def counters_event(self) -> dict:
        now = time.time()
        out = {}
        for bid, b in self.bridges.items():
            st = self.stats.get(bid)
            if st is not None:
                out[bid] = {"name": b.name, **st.snapshot(GUARD_NAMES, now)}
        return {"ts": now, "bridges": out}

    async def flush_counters(self) -> int:
        """Изпразва натрупаните делти в bridge_counters_1m (executemany, една транзакция)."""
        taken = {bid: st.take_pending() for bid, st in self.stats.items()}
        rows = [r for bid, p in taken.items() for r in flush_rows(bid, p)]
        if not rows:
            return 0
        try:
            async with self.pool.acquire() as conn:
                async with conn.transaction():
                    await conn.executemany(FLUSH_SQL, rows)
        except asyncio.CancelledError:                   # отмяна по време на запис → stop() ги записва
            for bid, p in taken.items():
                if bid in self.stats:
                    self.stats[bid].restore_pending(p)
            raise
        except Exception:
            # един лош ред не трябва да блокира останалите (№1/В): ред по ред
            ok = 0
            try:
                async with self.pool.acquire() as conn:
                    for r in rows:
                        try:
                            async with conn.transaction():
                                await conn.execute(FLUSH_SQL, *r)
                            ok += 1
                        except (asyncpg.exceptions.PostgresError, ValueError, TypeError,
                                OverflowError):
                            log.warning("bridge_counters_1m: изхвърлен лош ред")
            except Exception:
                ok = 0
            if ok == 0:
                for bid, p in taken.items():
                    if bid in self.stats:            # мостът може да е изтрит междувременно
                        self.stats[bid].restore_pending(p)
                log.exception("bridge_counters_1m: flush пропадна (ще се опита пак)")
                return 0
            return ok
        return len(rows)

    async def _guard_events(self, bid: str, res: Result, ctx, now: float) -> None:
        """bridge_events: най-много 1 пример/защита/мин (блок или would_block)."""
        st = self.stats[bid]
        for h in res.hits:
            if st.want_event_sample(h.guard, now):
                await self._record(
                    bid, Decision("guard_" + h.verdict, h.reason, None), ctx.topic,
                    {"guard": h.guard, "from": ctx.from_hex, "gateway": ctx.gateway_id},
                )

    async def _state_event(self, bid: str, old: str, new: str, reason: str = "") -> None:
        """bridge_events при смяна на състоянието (up/down), не при всеки опит."""
        if old == new:
            return
        await self._record(bid, Decision("state", f"{old} -> {new}" + (f": {reason}" if reason else "")), "")

    async def _sync_tasks(self, bid: str) -> None:
        """Старт/спиране на половините на моста според посоката и
        bridge_outbound_enabled (QA-B10, QA-B14)."""
        direction = self.bridges[bid].direction
        want = {
            "out": direction in ("outbound", "bidirectional") and self._out_allowed(self.bridges[bid]),
            "in": direction in ("inbound", "bidirectional") and not self.hold_inbound,
        }
        loops = {"out": self._bridge_loop, "in": self._inbound_loop}
        tasks = self._tasks.setdefault(bid, {})
        for half, wanted_half in want.items():
            t = tasks.get(half)
            if t is not None and (not wanted_half or t.done()):
                t.cancel()
                try:
                    await t
                except (asyncio.CancelledError, Exception):
                    pass
                tasks.pop(half, None)
                t = None
            if wanted_half and t is None:
                tasks[half] = asyncio.create_task(loops[half](bid))
        if not want["out"]:
            self._drain_queue(bid)

    async def release_inbound(self) -> None:
        self.hold_inbound = False
        for bid in list(self.bridges):
            await self._sync_tasks(bid)

    def _drain_queue(self, bid: str) -> None:
        q = self._queues.get(bid)
        while q is not None and not q.empty():
            q.get_nowait()

    @staticmethod
    def is_test_bridge(state) -> bool:
        """Тестовият мост на тестовата мрежа: точното име И вторият (тестов) брокер."""
        return state.name == TEST_BRIDGE_NAME and state.remote_host == TEST_BRIDGE_HOST

    def _out_allowed(self, state) -> bool:
        """Изходящата половина: ключът на профила (bridge_outbound_enabled), освен за тестовия
        мост. Той не зависи от ключа, защото handle_local му дава САМО msh/TEST/…, а живият
        трафик никога не стига до него — тестът не може да изпусне жив пакет навън."""
        return self.outbound_enabled or self.is_test_bridge(state)

    async def reload(self) -> None:
        await self.load()

    def healthy(self) -> bool:
        # брокерът на тестовия мост се гаси след всяка проверка — това не е повреда на гейта
        return all(b.health != "down" for b in self.bridges.values() if not self.is_test_bridge(b))

    def summary(self) -> list[dict]:
        return [
            {
                "id": b.id,
                "name": b.name,
                "health": b.health,
                "last_error": b.last_error,
                "counters": dict(b.counters),
            }
            for b in self.bridges.values()
        ]

    # --- входна точка от ingestion ---

    async def handle_local(self, topic: str, payload: bytes, payload_type: str, origin: str,
                           src_zone: str | None = None, channel: str | None = None,
                           test_net: bool = False) -> None:
        # list(): load() може да добави/махне мост по време на await (QA-B11)
        for bid, state in list(self.bridges.items()):
            # тестовата мрежа: msh/TEST/… отива САМО към тестовия мост (втория брокер), а живият
            # трафик никога не отива към тестовия мост
            if test_net != (state.name == TEST_BRIDGE_NAME):
                continue
            # inbound мостът няма изходяща половина/консуматор на опашката (QA-B10);
            # изключени изходящи (профил) — нищо не се препраща (QA-B14)
            if state.direction == "inbound" or not self._out_allowed(state):
                continue
            decision = state.policy.decide(topic, payload, payload_type, origin)
            # ФZ: матрицата между зоните за потока „зона на източника → bridge:<id>"
            # (само за съобщение, което иначе би било препратено; monitor не спира)
            if decision.action == "forward" and src_zone and self.policy is not None:
                zc = PolicyCtx(bridge_id=bid, channel=channel, topic=topic,
                               src_zone=src_zone, dst_zone=f"bridge:{bid}")
                if self.policy.apply_zone(zc, "egress").blocked:
                    self.zone_denied += 1
                    state.counters["zone_blocked"] = state.counters.get("zone_blocked", 0) + 1
                    decision = Decision("reject", f"зонова политика: {src_zone} → bridge:{bid[:8]} (канал {channel or '—'}) е забранено")
            # етап 2: филтрите на точката „навън“ (закачени за този мост) — само по канал
            if decision.action == "forward" and self.policy is not None and hasattr(self.policy, "apply_point_out"):
                # етап 5: филтър в ядрото „канал X от гейт Y → само към този мост“ — гейтът е последният сегмент на темата
                gw = topic.rsplit("/", 1)[-1].lower() if topic else None
                pc = PolicyCtx(bridge_id=bid, channel=channel, topic=topic, src_zone=src_zone, dst_zone=f"bridge:{bid}",
                               gateway_id=gw if gw and gw.startswith("!") else None)
                if self.policy.apply_point_out(pc).blocked:
                    state.counters["point_filter_blocked"] = state.counters.get("point_filter_blocked", 0) + 1
                    decision = Decision("reject", f"филтър на точката (навън): канал {channel or '—'} към bridge:{bid[:8]} е спрян")
            state.counters[decision.action] = state.counters.get(decision.action, 0) + 1
            # №B13: ред в bridge_events не за всеки пакет — най-много 1 пример/действие/мост на 5 s
            if self._want_decision_sample(bid, decision.action, time.monotonic()):
                await self._record(bid, decision, topic)
            if decision.action == "forward":
                ok, _ = self.enqueue(bid, topic, payload)
                if not ok:
                    await self._record(
                        bid,
                        Decision("reject", "изходна опашка пълна (бавен remote)"),
                        topic,
                    )

    def enqueue(
        self, bid: str, topic: str, payload: bytes, qos: int = 0, retain: bool = False
    ) -> tuple[bool, str | None]:
        """Публичен вход за routing engine-а: поставя съобщение в изходната
        опашка на активен мост. Връща (ok, причина при отказ)."""
        if bid not in self.bridges:
            return False, f"bridge {bid} не е активен"
        if self.bridges[bid].direction == "inbound":
            return False, f"bridge {bid} е само входящ"
        # ключът на профила; тестовият мост минава само с тема msh/TEST/… (и от рутирането)
        if not self.outbound_enabled and not (self.is_test_bridge(self.bridges[bid])
                                              and topic.startswith(TEST_TOPIC_PREFIX)):
            return False, "изходящите мостове са изключени (профил)"
        try:
            self._queues[bid].put_nowait((topic, payload, qos, retain))
            return True, None
        except asyncio.QueueFull:
            return False, "изходна опашка пълна (бавен remote)"

    def _want_decision_sample(self, bid: str, action: str, now: float) -> bool:
        last = self.__dict__.setdefault("_dec_sample", {})
        if now - last.get((bid, action), -1e9) >= 5.0:
            last[(bid, action)] = now
            return True
        return False

    async def _record(self, bridge_id: str, decision: Decision, topic: str,
                      extra: dict | None = None) -> None:
        try:
            async with self.pool.acquire() as conn:
                await conn.execute(
                    "INSERT INTO bridge_events (bridge_id, decision, topic, reason, detail)"
                    " SELECT b.id, $2::text, $3::text, $4::text, $5::jsonb"
                    " FROM bridge_configs b WHERE b.id = $1::uuid FOR KEY SHARE",
                    bridge_id,
                    decision.action,
                    topic,
                    decision.reason,
                    json.dumps({"rule_id": decision.rule_id, **(extra or {})}),
                )
        except Exception:
            log.exception("bridge_events: записът пропадна")

    # --- връзка към remote ---

    async def _bridge_loop(self, bid: str) -> None:
        state = self.bridges[bid]
        backoff = 1.0
        while not self._stop.is_set():
            try:
                async with aiomqtt.Client(
                    hostname=state.remote_host,
                    port=state.remote_port,
                    identifier=client_id("bridge", bid),
                    timeout=5.0,
                    # MQTT 5: публикуваме origin marker за защита срещу цикли
                    protocol=aiomqtt.ProtocolVersion.V5,
                    **self._auth_kwargs(state),
                ) as client:
                    await self._state_event(bid, state.health, "up")
                    if state.health != "up":
                        await self._set_health_db(bid, "up", None)      # иначе в базата остава старото „down/unknown“
                    state.health = "up"
                    state.connected_at = time.monotonic()
                    state.last_error = None
                    backoff = 1.0
                    log.info("bridge %s: свързан с %s:%s", state.name, state.remote_host, state.remote_port)
                    while not self._stop.is_set():
                        item = await self._queues[bid].get()
                        topic, payload, qos, retain = item
                        props = PahoProps(PacketTypes.PUBLISH)
                        props.UserProperty = [("mg_origin", f"bridge:{bid}")]
                        try:
                            await client.publish(
                                topic, payload=payload, qos=qos, retain=retain, properties=props
                            )
                        except BaseException:
                            # №B22: неизпратеното не се губи — връща се в опашката (и при отмяна)
                            try:
                                self._queues[bid].put_nowait(item)
                            except asyncio.QueueFull:
                                state.counters["queue_dropped"] = state.counters.get("queue_dropped", 0) + 1
                            raise
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                await self._state_event(bid, state.health, "down", str(exc))
                state.health = "down"
                state.last_error = str(exc)
                await self._set_health_db(bid, "down", str(exc))
                log.warning(
                    "bridge %s: remote недостъпен (%s), нов опит след %.1fs",
                    state.name,
                    exc,
                    backoff,
                )
                try:
                    await asyncio.wait_for(self._stop.wait(), timeout=backoff)
                    break
                except asyncio.TimeoutError:
                    pass
                backoff = min(backoff * 2, 30.0)

    async def _set_health_db(self, bid: str, health: str, error: str | None) -> None:
        try:
            async with self.pool.acquire() as conn:
                await conn.execute(
                    "UPDATE bridge_configs SET health=$1, last_error=$2,"
                    " last_error_at=CASE WHEN $2::text IS NULL THEN last_error_at ELSE now() END WHERE id=$3",
                    health,
                    error,
                    bid,
                )
        except Exception:
            log.exception("bridge: не можах да запиша health")

    # --- inbound: външен брокер -> локалният (R2, по подразбиране изключено) ---

    @staticmethod
    def _auth_kwargs(state: "BridgeState") -> dict:
        out: dict = {}
        if state.remote_username:
            out = {"username": state.remote_username, "password": state.remote_password or ""}
        ctx = tls_context(state.tls_mode)
        if ctx is not None:
            out["tls_context"] = ctx
        return out

    async def _local_client(self):
        """Мързелив локален издател — съобщенията влизат през нормалния
        ingestion поток (запис + правила), само с origin маркер."""
        if self._local_pub is None:
            s = settings()
            self._local_pub = aiomqtt.Client(
                hostname=s.emqx_host,
                port=1883,
                username=s.emqx_ingest_user,
                password=s.emqx_ingest_password,
                identifier="meshgate-bridge-local",
                protocol=aiomqtt.ProtocolVersion.V5,
            )
            await self._local_pub.__aenter__()
        return self._local_pub

    async def _publish_local(self, topic: str, payload: bytes, origin_marker: str) -> None:
        props = PahoProps(PacketTypes.PUBLISH)
        props.UserProperty = signed_props(origin_marker, topic, payload)      # №3
        try:
            client = await self._local_client()
            await client.publish(topic, payload=payload, qos=0, properties=props)
        except Exception:
            # затваряме счупената връзка и пробваме веднъж пак
            try:
                if self._local_pub is not None:
                    await self._local_pub.__aexit__(None, None, None)
            except Exception:
                pass
            self._local_pub = None
            client = await self._local_client()
            await client.publish(topic, payload=payload, qos=0, properties=props)

    async def _inbound_loop(self, bid: str) -> None:
        """Абонира се за външния брокер и републикува локално. Защити:
        - ехо: съобщение, носещо чужд mg_origin (напр. наш ехо от remote), се
         .drop-ва — така цикълът distant -> local -> remote -> local се къса;
        - дедупликация (тема, payload) — публичните брокери републикуват едно
          и също от много gateway-и;
        - rate limit (съобщения/мин)."""
        state = self.bridges[bid]
        stats = await self.ensure_stats(bid)
        backoff = 1.0
        # какво слушаме отвън: от first topic_map entry (from_prefix), иначе '#'
        sub_pattern = "#"
        for m in state.topic_map:
            frm = (m.get("from_prefix") or "").strip("/")
            if frm:
                sub_pattern = frm + "/#"
                break
        while not self._stop.is_set():
            try:
                async with aiomqtt.Client(
                    hostname=state.remote_host,
                    port=state.remote_port,
                    identifier=client_id("in", bid),
                    timeout=5.0,
                    protocol=aiomqtt.ProtocolVersion.V5,
                    **self._auth_kwargs(state),
                ) as client:
                    # първо абонаментът: „up“ само ако отсрещният брокер го е приел
                    await subscribe_checked(client, sub_pattern)
                    await self._state_event(bid, state.health, "up")
                    if state.health != "up":
                        await self._set_health_db(bid, "up", None)      # иначе в базата остава старото „down/unknown“
                    state.health = "up"
                    state.connected_at = time.monotonic()
                    state.last_error = None
                    backoff = 1.0
                    log.info(
                        "bridge %s (inbound): слушам %s:%s %s",
                        state.name, state.remote_host, state.remote_port, sub_pattern,
                    )
                    async for message in client.messages:
                        try:
                            state.counters["received"] = state.counters.get("received", 0) + 1
                            topic = str(message.topic)
                            if topic.startswith("mg/stamped/"):
                                # копията с mg_user на отсрещен MeshGate (EMQX 5.8) не са трафик — оригиналът
                                # идва под msh/; иначе пакетът влиза два пъти и маскира спряло локално правило
                                state.counters["stamped_skipped"] = state.counters.get("stamped_skipped", 0) + 1
                                continue
                            local_topic = topic
                            if radio_command_topic(topic) or radio_command_topic(local_topic):
                                # външен брокер не командва радиото ни: …/2/json/mqtt/!гейт със sendtext би
                                # излязло в ефира покрай изхода (бюджет, пауза, simulate) — спира се винаги
                                state.counters["downlink_blocked"] = state.counters.get("downlink_blocked", 0) + 1
                                stats.note("downlink")
                                if stats.want_event_sample("_downlink", time.time()):
                                    await self._record(bid, Decision(
                                        "reject", "команда към радиото (…/2/json/mqtt/…) от външен брокер"), topic)
                                continue
                            payload = bytes(message.payload)
                            props = getattr(message, "properties", None)
                            user_props = getattr(props, "UserProperty", None) or []
                            mg_origin = next((v for k, v in user_props if k == "mg_origin"), None)
                            # Ф2: защитите на моста (фиксиран ред; първата enforce-блокада
                            # спира съобщението ПРЕДИ републикуване в EMQX)
                            now = time.time()
                            ctx = decode_ctx(topic, payload, bid, now, mg_origin,
                                             self.psk_map_fn(), state.region_filter, key_bag=self.key_bag_fn())
                            res = self.guard_sets[bid].evaluate(ctx, commit=False)
                            stats.record(res, ctx, now)
                            if res.hits:
                                await self._guard_events(bid, res, ctx, now)
                            if res.blocked:
                                self._legacy_counter(state, res.blocked_by)
                                self._identity(ctx, topic, payload, bid)   # П2
                                if res.blocked_by in ("same_bridge_dup", "cross_bridge_dup"):
                                    self._record_ear(bid, topic, payload)  # N3
                                continue
                            # Ф4: edge етап на филтрите — отказаното НЕ влиза в EMQX;
                            # ухото (атрибуцията) се записва винаги
                            if self.policy is not None:
                                dec = self.policy.apply(self._policy_ctx(ctx, bid, now), "edge")
                                if dec.blocked:
                                    zb = any(h.rule.id.startswith("zone:") for h in dec.hits)
                                    ck = "zone_blocked" if zb else "filter_blocked"
                                    state.counters[ck] = state.counters.get(ck, 0) + 1
                                    self._record_ear(bid, topic, payload, count_gw=True)
                                    self._identity(ctx, topic, payload, bid)   # П2
                                    stats.note("filtered")
                                    continue
                            self.guard_sets[bid].commit(ctx)
                            try:
                                await self._publish_local(local_topic, payload, f"bridge:{bid}")
                                state.counters["published"] = state.counters.get("published", 0) + 1
                            except Exception as exc:
                                state.last_error = f"local publish: {exc}"
                                state.counters["publish_error"] = state.counters.get("publish_error", 0) + 1
                                stats.note("publish_error")
                                log.warning("bridge %s inbound: %s", state.name, exc)
                                if stats.want_event_sample("_error", now):
                                    await self._record(bid, Decision("error", f"local publish: {exc}"), topic)
                        except Exception as exc:
                            # №5: лошо съобщение не е паднала връзка — броим и продължаваме
                            state.counters["error"] = state.counters.get("error", 0) + 1
                            state.last_error = f"message: {exc}"[:200]
                            log.warning("bridge %s inbound: съобщение пропуснато (%s)", state.name, exc)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                await self._state_event(bid, state.health, "down", str(exc))
                state.health = "down"
                state.last_error = str(exc)
                await self._set_health_db(bid, "down", str(exc))
                log.warning(
                    "bridge %s (inbound): remote недостъпен (%s), нов опит след %.1fs",
                    state.name, exc, backoff,
                )
                try:
                    await asyncio.wait_for(self._stop.wait(), timeout=backoff)
                    break
                except asyncio.TimeoutError:
                    pass
                backoff = min(backoff * 2, 30.0)

    @staticmethod
    def _legacy_counter(state: "BridgeState", guard: str | None) -> None:
        """Старите броячи на моста (echo_blocked/deduped/rate_limited) — за
        обратна съвместимост на /v1/bridges и теста на системата."""
        key = {"echo": "echo_blocked", "same_bridge_dup": "deduped", "cross_bridge_dup": "deduped",
               "rate_bridge": "rate_limited", "rate_gateway": "rate_limited",
               "rate_node": "rate_limited"}.get(guard or "", "guard_blocked")
        state.counters[key] = state.counters.get(key, 0) + 1

    @staticmethod
    def _policy_ctx(ctx, bid: str, now: float) -> PolicyCtx:
        return PolicyCtx(
            bridge_id=bid, gateway_id=ctx.gateway_id, channel=ctx.channel,
            portnum=ctx.portnum, from_node=ctx.from_id, to=ctx.to_id,
            hops=hops_of(ctx.hop_start, ctx.hop_limit), size=ctx.size,
            source_kind="bridge", topic=ctx.topic, now=now, packet_id=ctx.packet_id,
            src_zone=f"bridge:{bid}", dst_zone=namespace_zone(ctx.topic))

    def _identity(self, ctx, topic: str, payload: bytes, bid: str) -> None:
        """П2: спрян от защита/филтър пакет, носещ самоличност (NODEINFO 4 / MAP_REPORT 73),
        пак учи името през куката. Само за тези портове, никога не хвърля."""
        if self.on_identity is None or ctx.portnum not in (4, 73):
            return
        try:
            mesh = decode_mesh(topic, payload, self.psk_map_fn(), self.key_bag_fn())
            if mesh:
                self.on_identity(mesh, topic, f"bridge:{bid}")
        except Exception:
            log.exception("bridge: on_identity")

    def _record_ear(self, bid: str, topic: str, payload: bytes, count_gw: bool = False) -> None:
        """N3: „чут и през този мост" — записва ухото за копие, което
        кръстосаният дедуп режe. Републикуването остава потиснато. Грешка тук
        никога не спира входящия поток."""
        if self.obs is None:
            return
        try:
            origin = f"bridge:{bid}"
            mesh = decode_mesh(topic, payload, self.psk_map_fn(), self.key_bag_fn())
            o = obs_from_mesh(mesh, topic, origin, zone=origin)
            self.obs.record(o)
            if self.analytics is not None and mesh:
                parts = topic_parts(topic)
                self.analytics.observe(mesh, parts["region"], parts["channel"], origin)
            if count_gw and o is not None:
                self.obs.count_gateway(o.gateway_id, o.channel)
        except Exception:
            log.exception("bridge obs: ухото не се записа")

    async def _stop_bridge(self, bid: str) -> None:
        for task in self._tasks.pop(bid, {}).values():
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
        self.bridges.pop(bid, None)
        self._queues.pop(bid, None)

    async def stop(self) -> None:
        self._stop.set()
        if self._maint_task is not None:
            self._maint_task.cancel()
            try:
                await self._maint_task
            except (asyncio.CancelledError, Exception):
                pass
            self._maint_task = None
        await self.flush_counters()
        for bid in list(self._tasks):
            await self._stop_bridge(bid)
        if self._local_pub is not None:
            try:
                await self._local_pub.__aexit__(None, None, None)
            except Exception:
                pass
            self._local_pub = None
