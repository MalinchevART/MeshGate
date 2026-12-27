"""Ingestion: wildcard subscriber към EMQX -> packets/events/devices + live bus."""

import asyncio
import hashlib
import json
import logging
import secrets
import time

import aiomqtt
import asyncpg

from ..bus import bus
from ..bridge.engine import BridgeEngine
from ..bridge.rules import DedupeCache
from ..cleanjson import clean_json, clean_str
from ..config import settings
from ..policy.match import PolicyCtx, hops_of
from .origin import signed_props
from .origin import verified as verified_origin
from ..mqtt_sub import subscribe as subscribe_checked
from ..names import learn_user
from ..enrich.observations import IDENTITY_TYPES, STOPPED_CONF_CAP
from .obs_writer import ObsWriter, _bridge_uuid, obs_from_mesh
from .mesh_decode import decode_envelope_protobuf, envelope_info, is_meshtastic_topic, topic_parts
from ..testnet.catalog import TOPIC_PREFIX as TEST_TOPIC_PREFIX

log = logging.getLogger("meshgate.ingest")

RECONNECT_MIN = 1.0
RECONNECT_MAX = 30.0

# №18: постоянна MQTT сесия на приемника. Преди това клиентът беше с „чиста“ сесия (всеки нов Client = clean start,
# без Session Expiry) и абонамент с QoS 0 → всичко, пратено докато приемникът е спрян (обновяване, рестарт), се губеше.
# Сега: clean_start=False + Session Expiry + абонамент QoS 1 → брокерът пази опашка и я връща след свързване.
CLIENT_ID = "meshgate-ingest"
SESSION_EXPIRY_S = 24 * 3600     # колко брокерът пази сесията след прекъсване (брокерът може да го ограничи)
SUB_QOS = 1
# Собствен пулс: приемникът праща на себе си и чака да го чуе. Ако за PING_EVERY_S + PING_WAIT_S не е дошло НИЩО
# (нито пулсът), връзката е „жива“, но абонаментът — не → ново свързване.
PING_TOPIC = "mg/ingest/ping"
PING_EVERY_S = 60.0
PING_WAIT_S = 30.0


def session_properties(expiry_s: int = SESSION_EXPIRY_S):
    from paho.mqtt.packettypes import PacketTypes
    from paho.mqtt.properties import Properties
    p = Properties(PacketTypes.CONNECT)
    p.SessionExpiryInterval = int(expiry_s)
    return p


def client_kwargs(host: str, username: str | None = None, password: str | None = None,
                  identifier: str = CLIENT_ID, port: int = 1883) -> dict:
    """Параметрите на постоянния клиент — единствено място (ползва ги и run(), и тестът)."""
    return dict(hostname=host, port=port, username=username, password=password, identifier=identifier,
                protocol=aiomqtt.ProtocolVersion.V5,   # MQTT 5: user properties (origin marker за цикли)
                clean_start=False, properties=session_properties())


def decode_generic(payload: bytes) -> dict:
    """Общ декодер: JSON / текст / бинарно. Грешка в декодирането не хвърля —
    връща статус + причина, суровият payload се пази."""
    try:
        text = payload.decode("utf-8")
    except UnicodeDecodeError:
        return {
            "packet_type": "binary",
            "payload_text": None,
            "decoder_id": None,
            "decode_status": "not_attempted",
            "decode_error": "binary payload: няма регистриран декодер",
        }
    stripped = text.lstrip()
    if stripped[:1] in ("{", "["):
        try:
            data = json.loads(text)
            return {
                "packet_type": "json",
                "payload_text": text,
                "decoder_id": "generic-json",
                "decode_status": "decoded",
                "decode_error": None,
                # _handle очаква dict (.get/**): JSON масив/скалар се обгръща
                "decoded": data if isinstance(data, dict) else {"value": data},
            }
        except json.JSONDecodeError as exc:
            return {
                "packet_type": "text",
                "payload_text": text,
                "decoder_id": "generic-text",
                "decode_status": "partial",
                "decode_error": f"прилича на JSON, но не се парсва: {exc}",
            }
    return {
        "packet_type": "text",
        "payload_text": text,
        "decoder_id": "generic-text",
        "decode_status": "decoded",
        "decode_error": None,
    }


# П4: имена на стандартните пресети на Meshtastic (фабричен ключ AQ==)
DEFAULT_PRESET_CHANNELS = ("LongFast", "LongSlow", "MediumFast", "MediumSlow", "ShortFast",
                           "ShortSlow", "ShortTurbo", "VeryLongSlow")


class IngestService:
    def __init__(self, pool: asyncpg.Pool, bridge: BridgeEngine):
        self.subscribed = asyncio.Event()          # №27: входящите мостове чакат абонамента
        self.pool = pool
        self.bridge = bridge
        self.psk_map: dict[str, bytes] = {}  # Т36: channel_id → expand-нат ключ
        self.psk_default_enabled = True      # П4: фабричен AQ== за стандартните пресети
        self.psk_defaults: list[str] = []    # П4: каналите, ползващи подразбиращия се ключ
        from .mesh_decode import KeyBag
        self.key_bag = KeyBag()              # торба с всички известни ключове
        self.routing = None  # RoutingEngine — свързва се в main.py
        self.notify = None   # NotificationEngine — свързва се в main.py
        self.ha = None       # HomeAssistantEngine — свързва се в main.py
        self.enrich = None   # Ф6: NodeEnricher (main.py)
        self.analytics = None   # Ф7: AnalyticsCollector (main.py)
        self.names = None    # NameResolver — свързва се в main.py (кеш за имена)
        self.policy = None   # Ф4: PolicyRuntime — core етап на филтрите
        self.automation = None  # Ф11: AutomationService — on_ingest/on_name_change
        self.pki_opaque = 0     # №27: лични PKI пакети — броят се като непрозрачни
        self.clean = None       # №7: CleanStream (mg/clean/…), main.py
        self.ext = None         # Ф9: ExtHub — живият поток /v1/ext/ws (main.py)
        self.self_echo = 0
        self.test_isolated = 0     # тестовата мрежа: записани, но спрени преди мостове/рутиране/известия
        self.reread = None      # Rereader (main.py): препрочита старите заключени пакети
        self.zones = None       # ФZ: ZoneRuntime — класификация по зони (main.py)
        self.zone_spoofed = 0   # доверен гейт id от друг креденшъл (→ external)
        self.policy_denied = 0
        # Ф1: общ ObsWriter (ухо преди дедупа); без main.py се създава локален
        self.obs: ObsWriter = ObsWriter(pool)
        self.healthy = False
        self.session_present: bool | None = None   # №18: брокерът върна ли стара (постоянна) сесия
        self.connected_at: float | None = None
        self.last_message_at: float | None = None
        self.last_rx_at: float | None = None       # последното получено нещо, вкл. собствения пулс
        self.connected_mono: float | None = None   # откога е тази връзка
        # дедупликация по Meshtastic packet id (docs/10 3b): едно и също
        # съобщение, донесено от два моста/брокера, се обработва веднъж
        self._mesh_seen = DedupeCache(ttl_s=180.0, max_size=16384)
        self.mesh_deduped = 0
        self._learn_seen = DedupeCache(ttl_s=180.0, max_size=16384)   # П2: вече научено (възел, пакет, гейт, мост)
        self._last_mesh_key: str | None = None
        self._ear_tr: dict[tuple, tuple[str, float]] = {}   # №8: ухо → (транспорт e|json, ts)
        self.muted_dropped = 0
        self.name_id_mismatch = 0
        self._client = None
        self._stop = asyncio.Event()
        # routing доставките (retry/backoff/HTTP таймаут) тичат на заден план,
        # иначе един мъртъв endpoint замразява целия ingest (QA-B05)
        self._bg: set[asyncio.Task] = set()

    def mesh_duplicate(self, origin: str, mesh: dict | None) -> bool:
        """True → пропускаме пакета: същият (възел, packet id) вече мина.

        Важи само за чисти входящи публикации (local) и копията от входящите
        мостове (bridge:*) — там повторът е истинско дубликат от mesh мрежата.
        Препращанията на собствените правила (routing:*) са легитимни нови
        публикации и НЕ се режат."""
        if not mesh or not mesh.get("packet_id"):
            return False
        if origin.startswith("routing:"):
            return False
        node = mesh.get("node_id") or "?"
        key = f"msh-pkt:{node}:{mesh['packet_id']}"
        if self._mesh_seen.seen_recently(key):
            self.mesh_deduped += 1
            return True
        self._mesh_seen.add(key)
        self._last_mesh_key = key
        return False

    @staticmethod
    def _learn_key(mesh, gateway, origin) -> str:
        return f"{(mesh.get('node_id') or '?')}:{mesh.get('packet_id')}:{gateway}:{origin}"

    def _learn_mark(self, mesh, gateway, origin) -> None:
        if mesh.get("packet_type") in IDENTITY_TYPES and mesh.get("packet_id"):
            self._learn_seen.add(self._learn_key(mesh, gateway, origin))

    def _learn_stopped(self, mesh, parts, origin, zone) -> None:
        """П2: NODEINFO/MAP_REPORT, спрян от core филтър или дедуп, пак учи името
        (доверие ≤ STOPPED_CONF_CAP). Никога не хвърля и не се повтаря за същия пакет."""
        if not mesh or self.enrich is None or mesh.get("packet_type") not in IDENTITY_TYPES:
            return
        try:
            sender = (mesh.get("node_id") or "").lower() or None
            gateway = (mesh.get("gateway_id") or parts["node"] or "").lower() or None
            if mesh.get("packet_id"):
                key = self._learn_key(mesh, gateway, origin)
                if self._learn_seen.seen_recently(key):
                    return
                self._learn_seen.add(key)
            self.enrich.collect_stopped(mesh, sender, gateway, origin, zone)
        except Exception:
            log.exception("enrich: collect_stopped")

    def _same_ear_other_transport(self, o, topic: str) -> bool:
        """№8: един гейт публикува пакета и в /e/ (protobuf), и в /json/ — това е
        ЕДНО ухо. True, ако същото ухо вече е видяло пакета по другия транспорт."""
        if o is None:
            return False
        tr = "json" if "/json/" in topic else "e"
        now = time.monotonic()
        k = (o.mesh_from, o.packet_id, o.gateway_id, o.bridge_id)
        cur = self._ear_tr.get(k)
        if cur is not None and now - cur[1] < 120.0:
            return cur[0] != tr
        if len(self._ear_tr) > 20000:
            self._ear_tr = {a: b for a, b in self._ear_tr.items() if now - b[1] < 120.0}
        self._ear_tr[k] = (tr, now)
        return False

    async def _load_setting(self, key: str, default):
        try:
            v = await self.pool.fetchval("SELECT value FROM settings WHERE key=$1", key)
            if isinstance(v, str):
                v = json.loads(v)
            return default if v is None else v
        except Exception:
            return default

    async def load_psk_map(self, psk_cfg: dict | None = None,
                           default_enabled: bool | None = None,
                           extra: list | None = None) -> None:
        """Т36 срез 2 (ADR-007): ключовете на каналите от settings ('psk' —
        JSON {канал: base64}). 1-байтови PSK (AQ== и пр.) се разширяват
        тук; грешните записи се прескачат тихо (partial остава честен).
        П4: за канал без зададен ключ и с име на стандартен пресет се пробва
        фабричният AQ== (настройка 'psk_default_enabled', по подразбиране вкл.;
        ръчно зададеният ключ никога не се презаписва).
        Живо обновяване: PUT /v1/system/psk вика това без рестарт."""
        import base64 as _b64
        from .mesh_decode import expand_psk
        if self.pool is not None:
            if psk_cfg is None:
                row = await self.pool.fetchrow("SELECT value FROM settings WHERE key='psk'")
                psk_cfg = {}
                if row is not None:
                    try:
                        psk_cfg = json.loads(row["value"]) if isinstance(row["value"], str) else row["value"]
                    except (json.JSONDecodeError, TypeError):
                        psk_cfg = {}
            if default_enabled is None:
                v = await self.pool.fetchval("SELECT value FROM settings WHERE key='psk_default_enabled'")
                if isinstance(v, str):
                    try:
                        v = json.loads(v)
                    except ValueError:
                        v = None
                if isinstance(v, bool):
                    self.psk_default_enabled = v
        if default_enabled is not None:
            self.psk_default_enabled = bool(default_enabled)
        out: dict[str, bytes] = {}
        for ch, b64 in (psk_cfg or {}).items():
            if not isinstance(b64, str) or not b64:
                continue
            try:
                key = expand_psk(_b64.b64decode(b64))
                if key:
                    out[ch] = key
            except Exception:
                continue  # лош запис — без ключ за този канал
        manual = {c.lower() for c in out}
        defaults: list[str] = []
        if self.psk_default_enabled:
            dk = expand_psk(b"\x01")
            for name in DEFAULT_PRESET_CHANNELS:
                if name.lower() in manual:
                    continue
                out[name] = out[name.lower()] = dk
                defaults.append(name)
        self.psk_defaults = defaults
        self.psk_map = out
        # торба: фабричен (ако е вкл.) + ключове по канали + свои (psk_extra)
        if extra is None and self.pool is not None:
            extra = await self._load_setting("psk_extra", [])
        bag_keys: list[tuple[str, bytes]] = []
        if self.psk_default_enabled:
            bag_keys.append(("фабричен AQ==", expand_psk(b"\x01")))
        for ch, b64 in (psk_cfg or {}).items():
            try:
                k = expand_psk(_b64.b64decode(b64))
                if k:
                    bag_keys.append((f"канал {ch}", k))
            except Exception:
                continue
        for e in (extra or []):
            try:
                k = expand_psk(_b64.b64decode(e["key"]))
                if k:
                    bag_keys.append((str(e.get("name") or "свой"), k))
            except Exception:
                continue
        if self.pool is not None:
            lim = await self._load_setting("psk_try_limit", 8)
            ttl = await self._load_setting("psk_closed_minutes", 30)
            try:
                self.key_bag.limit = max(1, int(lim))
                self.key_bag.closed_ttl = max(0.0, float(ttl)) * 60
            except (TypeError, ValueError):
                pass
        self.key_bag.set_keys(bag_keys)   # изчиства научената карта и „не се отваря"
        if self.reread is not None and self.subscribed.is_set():
            self.reread.kick()            # сменен ключ → запазените заключени пакети се пробват пак
        log.info("psk: заредени ключове за %d канала (ръчни %d, подразбиращи се %s)",
                 len(out), len(manual), defaults)

    def _watch_session(self, cl) -> None:
        """Пази дали брокерът е върнал стара сесия (session_present) — за страницата „Обновяване“ и маркера на дупката."""
        try:
            orig = cl._client.on_connect

            def hook(client, userdata, flags, reason_code, properties=None):
                try:
                    self.session_present = bool(getattr(flags, "session_present", False))
                    self.connected_at = time.time()
                except Exception:
                    pass
                return orig(client, userdata, flags, reason_code, properties)
            cl._client.on_connect = hook
        except Exception:
            log.debug("ingest: няма достъп до CONNACK флаговете", exc_info=True)

    def session_info(self) -> dict:
        return {"persistent": True, "qos": SUB_QOS, "expiry_s": SESSION_EXPIRY_S, "client_id": CLIENT_ID,
                "session_present": self.session_present, "connected_at": self.connected_at}

    async def run(self) -> None:
        s = settings()
        backoff = RECONNECT_MIN
        while not self._stop.is_set():
            try:
                cl = aiomqtt.Client(**client_kwargs(s.emqx_host, s.emqx_ingest_user, s.emqx_ingest_password))
                self._watch_session(cl)
                async with cl as client:
                    self._client = client
                    await subscribe_checked(client, "#", qos=SUB_QOS)
                    self.subscribed.set()
                    self.healthy = True
                    self.connected_mono = self.last_rx_at = time.monotonic()
                    backoff = RECONNECT_MIN
                    log.info("ingest: свързан с брокера")
                    await self._pump(client)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.healthy = False
                self._client = None
                log.warning("ingest: връзката падна (%s), нов опит след %.1fs", exc, backoff)
                try:
                    await asyncio.wait_for(self._stop.wait(), timeout=backoff)
                except asyncio.TimeoutError:
                    pass
                backoff = min(backoff * 2, RECONNECT_MAX)
            finally:
                self._client = None

    async def _pump(self, client) -> None:
        """Приема, докато връзката е жива; пулсът я прекъсва, ако абонаментът е замлъкнал."""
        tasks = [asyncio.create_task(self._consume(client), name="ingest-consume"),
                 asyncio.create_task(self._pulse(client), name="ingest-pulse")]
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for t in done:
                t.result()
        finally:
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _consume(self, client) -> None:
        async for message in client.messages:
            self.last_rx_at = time.monotonic()
            if str(message.topic) == PING_TOPIC:      # само пулс — не е трафик
                continue
            self.last_message_at = self.last_rx_at
            try:
                await self._handle(client, message)
            except Exception:
                log.exception("ingest: грешка при обработка на пакет")

    async def _pulse(self, client) -> None:
        while True:
            await asyncio.sleep(PING_EVERY_S)
            sent = time.monotonic()
            await client.publish(PING_TOPIC, secrets.token_hex(4), qos=0)
            await asyncio.sleep(PING_WAIT_S)
            if self.last_rx_at is None or self.last_rx_at < sent:
                raise RuntimeError("абонаментът мълчи: собственият пулс не се върна")

    STAMP_PREFIX = "mg/stamped/"
    STAMP_FALLBACK_ORIG = 200      # толкова оригинала без нито едно копие …
    STAMP_FALLBACK_S = 120.0       # … и поне толкова секунди → правилото в EMQX не работи

    def _stamp_gate(self, topic: str, retained: bool = False) -> str | None:
        """→ темата за обработка или None (съобщението се пропуска).
        Режим „rule“: копието mg/stamped/msh/… → msh/…; оригиналът msh/… → None.
        Ако правилото в EMQX спре (няма копия, а оригиналите идват), ingest не ослепява:
        връща се към оригиналите и класификацията по гейт id (както без EMQX)."""
        z = self.zones
        mode = getattr(z, "stamp_mode", None) if z is not None else None
        stamped = topic.startswith(self.STAMP_PREFIX)
        if mode != "rule":
            if stamped and not retained and getattr(self, "_stamp_fell_back", False) and z is not None:
                # правилото в EMQX тръгна пак (копията идват) → обратно към копията с mg_user
                log.warning("ingest: копията под %s идват пак — обратно към mg_user", self.STAMP_PREFIX)
                self._stamp_fell_back = False
                z.stamp_mode = "rule"
                z.stamp_active = True
                self._stamp_last = time.monotonic()
                self._stamp_orig = 0
                return topic[len(self.STAMP_PREFIX):]
            if stamped:          # останали копия (напр. след смяна на режима) — не са трафик
                if z is not None:
                    z.count("internal", "core", "allow")
                return None
            return topic
        now = time.monotonic()
        if stamped:
            if not retained:     # пазено копие (при повторно свързване) не доказва, че правилото работи сега
                self._stamp_last = now
                self._stamp_orig = 0
            return topic[len(self.STAMP_PREFIX):]
        if topic.startswith("msh/"):
            self._stamp_orig = getattr(self, "_stamp_orig", 0) + 1
            last = getattr(self, "_stamp_last", None)
            if last is None:
                last = self._stamp_last = now          # отброяването започва от първия оригинал
            if self._stamp_orig >= self.STAMP_FALLBACK_ORIG and now - last >= self.STAMP_FALLBACK_S:
                log.error("ingest: %d съобщения под msh/ за %.0f s без копие под %s — правилото "
                          "mg_identity_stamp в EMQX не работи; обратно към оригиналите (без mg_user)",
                          self._stamp_orig, now - last, self.STAMP_PREFIX)
                z.stamp_mode = None
                z.stamp_active = False
                self._stamp_fell_back = True
                return topic
            return None
        return topic

    async def _handle(self, client, message) -> None:
        """№17: дедуп ключът се маха, ако записът на пакета пропадне — копията от другите гейтове не се губят."""
        self._last_mesh_key = None
        try:
            await self._handle_inner(client, message)
        except BaseException:                    # и при отмяна (паднала връзка, спиране)
            k = self._last_mesh_key
            if k is not None:
                self._mesh_seen.discard(k)
            raise

    async def _denied(self, payload: bytes) -> None:
        """Отказан опит за вход (правилото mg_auth_denied в EMQX). До 60 записа в минута — флуд не пълни базата."""
        now = time.monotonic()
        w = self.__dict__.setdefault("_denied_win", [now, 0])
        if now - w[0] > 60:
            w[0], w[1] = now, 0
        w[1] += 1
        if w[1] > 60 or self.pool is None:
            return
        try:
            d = json.loads(payload)
            clean = lambda v, n: None if v in (None, "", "undefined") else str(v).replace("\x00", "")[:n]      # noqa: E731
            await self.pool.execute("INSERT INTO mqtt_denied (username, client_id, ip, reason) VALUES ($1, $2, $3, $4)",
                                    clean(d.get("user"), 128), clean(d.get("client"), 128),
                                    clean(str(d.get("peer") or "").rsplit(":", 1)[0], 64), clean(d.get("reason"), 64))
            if w[1] == 1:
                await self.pool.execute("DELETE FROM mqtt_denied WHERE ts < now() - interval '30 days'")
        except Exception:      # noqa: BLE001
            log.debug("отказан вход: нечетимо съобщение")

    async def _handle_inner(self, client, message) -> None:
        topic = str(message.topic)
        payload: bytes = bytes(message.payload)
        # ФZ, EMQX 5.8 („rule“): правилото праща копие на всяко msh/… под mg/stamped/<тема>
        # със свойство mg_user. Обработва се КОПИЕТО (с истинската тема); оригиналът се пропуска.
        if topic == "mg/denied":
            await self._denied(payload)
            return
        stamped = topic.startswith(self.STAMP_PREFIX)
        topic = self._stamp_gate(topic, bool(getattr(message, "retain", False)))
        if topic is None:
            return
        # ФZ: потребителят на публикуващия (user property mg_user, слага го EMQX)
        props0 = getattr(message, "properties", None)
        up0 = getattr(props0, "UserProperty", None) or []
        username = self.zones.username_of(up0) if self.zones is not None else None
        # №3: в режим „rule“ (EMQX 5.8) mg_user е от EMQX само в копията под mg/stamped/; на другите теми
        # го е сложил самият клиент → не се вярва
        if not stamped and getattr(self.zones, "stamp_mode", None) == "rule":
            username = None
        # homeassistant/ discovery темите са чиста интеграционна водопроводия —
        # висок churn, нулева стойност за журнала; не се записват изобщо
        # mg/events/… и nm/meshgate/… са собствените ни събития навън (A16) —
        # не се връщат като пакети (само се броят като поток към core)
        if topic.startswith("meshgate/gate/"):        # №21: обекти на Гейта за HA (състояния + команда на kill switch)
            if topic.endswith("/set") and self.ha is not None:
                self.ha.handle_command(topic, payload)
            if self.zones is not None:
                self.zones.count("ha", "core", "allow")
            return
        # mg/testnet/… — изходът на тестовата мрежа (MQTT канал за известия, mqtt.publish на правило „TST-…“):
        # не се връща като жив пакет към известия, правила, мостове и рутиране
        if topic.startswith(("homeassistant/", "mg/events/", "mg/clean/", "nm/meshgate/", "mg/testnet/")):
            if self.zones is not None:
                self.zones.count("ha" if topic.startswith("homeassistant/") else "internal",
                                 "core", "allow")
            return
        decoded = decode_generic(payload)

        origin = "local"
        props = getattr(message, "properties", None)
        # paho Properties пази свойствата в .UserProperty (списък от кортежи)
        user_props = getattr(props, "UserProperty", None) or []
        for key, val in user_props:
            if key == "mg_origin":
                origin = val
                break
        # пазено (retain) преиграване на наш изход: живата доставка вече го записа (виж по-долу); тук, защото
        # съобщенията отпреди подписа нямат mg_sig и иначе биха влезли пак при всеки рестарт
        if getattr(message, "retain", False) and origin.startswith("routing:"):
            return
        # №3: mg_origin се вярва само на самата платформа: служебният потребител, сложен от EMQX, или
        # подпис върху (произход, тема, тяло). Чужд клиент не може да си сложи routing:/out:/bridge:
        # и да мине покрай firewall-а — и на теми извън msh/, и когато EMQX не слага mg_user
        if (origin != "local" and self.zones is not None
                and not (username is not None and username == settings().emqx_ingest_user)
                and not verified_origin(origin, topic, payload, user_props)):
            log.warning("mg_origin %r от %r на %s отхвърлен (не е от платформата)",
                        str(origin)[:60], username, topic[:80])
            origin = "local"

        # Ф12: собствените предавания на OutboundGateway (mg_origin=out:<източник>) — това е
        # журналът на изхода, не входящ трафик; не се записват и не се рутират
        if origin.startswith("out:"):
            if self.zones is not None:
                self.zones.count("internal", "core", "allow")
            return

        # RETAINED преиграване на собствените ни изходи (deadletter/…,
        # alerts/…): брокерът връща пазените retain съобщения на ВЕЧЕН
        # абонат при повторно свързване — живата доставка вече ги записа,
        # преигравката е дубликат (retain=1 е само при replay; живите
        # доставки идват с retain=0 дори публикувани с retain=True).
        # Установено на живо: всеки рестарт на api дублира мъртвите букви. (Проверката е горе, преди подписа.)

        # Meshtastic разпознаване (docs/10): устройство = възелът (!hex), не темата
        mesh = None
        self_echo = None   # Ф12: OwnTx ако това е ехо на наше предаване
        zone = None   # ФZ: зона на източника
        sender = gateway = None  # N1: подател / гейт (само за msh теми)
        parts = None  # topic_parts само за msh теми (Т37: по-долу ползва None-guard)
        if is_meshtastic_topic(topic):
            # JSON envelope първо; ако payload-ът е бинарен protobuf — 3b
            # декодерът вади тип/източник/текст/батерия/позиция/SNR/RSSI
            mesh = envelope_info(decoded.get("payload_text") or "")
            if mesh is None:
                mesh = decode_envelope_protobuf(payload, self.psk_map, self.key_bag)
            # Ф1 (N2): ухото се записва ПРЕДИ дедупа — дедуп ключът е (подател,
            # packet_id) и реже копието от ДРУГИ гейт/мост, а „кой чу" е точно
            # това. Ухо = (подател, packet_id, гейт, мост, ден); повторенията
            # само увеличават copies. Записът е в паметта (ObsWriter, flush 2 s).
            parts = topic_parts(topic)
            gw_zone = ((mesh or {}).get("gateway_id") or parts["node"] or "").lower() or None
            cls = self._classify(topic, username, origin, gw_zone)
            zone = cls.zone
            if not origin.startswith("routing:"):
                _obs = obs_from_mesh(mesh, topic, origin, zone=zone)
                _dup_ear = self._same_ear_other_transport(_obs, topic)
                if not _dup_ear:
                    self.obs.record(_obs)
                if self.analytics is not None and mesh and not _dup_ear:       # Ф7: O(1), без I/O, никога не хвърля
                    self.analytics.observe(mesh, parts["region"], parts["channel"], origin)
                # „Кога го чухме" е факт от ефира: пише се ПРЕДИ филтрите и дедупа,
                # иначе филтриран нод изглежда офлайн, макар да се чува (15.11).
                if mesh and mesh.get("node_id"):
                    self.obs.mark_heard("meshtastic", (mesh.get("node_id") or "").lower())
                if self.ext is not None and mesh:             # Ф9: „чут от“ за heard_by_count (преди дедупа)
                    self.ext.ear(((mesh.get("node_id") or "").lower() or None), mesh.get("packet_id"), gw_zone)
            # брояч гейт×канал + регистър на гейтовете — също преди дедупа
            gw_cnt = ((mesh or {}).get("gateway_id") or parts["node"] or "").lower()
            if not gw_cnt:  # непознат формат без гейт → префиксът на темата
                t0 = topic.split("/")
                gw_cnt = f"{t0[0]}/{t0[1]}" if len(t0) > 1 else topic
            if not topic.startswith(("meshgate/", "deadletter/")):
                self.obs.count_gateway(gw_cnt, parts["channel"])
                # Е1: с кой акаунт е качен гейтът — радиото зад собствения MeshControl (личният акаунт
                # на локалния мост) минава в зоната на моста, без опознаване и без отделна точка.
                # Само пряко качване от клиент (не мост/рутиране, не служебният потребител).
                if (username and origin == "local" and topic.startswith("msh/")
                        and username != settings().emqx_ingest_user):
                    self.obs.gateway_user(gw_cnt, username)
            # Ф4: core етап на филтрите — СЛЕД ухото/броячите (атрибуцията е
            # винаги пълна), ПРЕДИ дедупа (отказ от гейт G1 не бива да „изяде"
            # копието от гейт G2) и преди каквото и да е записване/рутиране
            pctx = self._policy_ctx(topic, payload, mesh, parts, origin)
            if pctx is not None and self.policy is not None:
                pctx.src_zone, pctx.dst_zone = zone, cls.dst
                pctx.username = username     # етап 4: личният акаунт на локалния мост (слага го EMQX)
                if self.policy.apply(pctx, "core").blocked:
                    self.policy_denied += 1
                    self._learn_stopped(mesh, parts, origin, zone)   # П2
                    return
            # („само от гейт 1“ не бива да изпусне пакета, ако първото копие е дошло през друг гейт);
            # еднократността и ехото се пазят в RelayRuntime. O(1), без I/O.
            if self.mesh_duplicate(origin, mesh):
                log.debug("ingest: дедупликация по packet id (%s)", mesh.get("packet_id"))
                self._learn_stopped(mesh, parts, origin, zone)   # П2
                return
            # N1: устройство = ПОДАТЕЛЯТ (MeshPacket.from), а !xxxx от темата и
            # gateway_id/sender са ГЕЙТЪТ, качил пакета. Без разпознат подател
            # (непознат формат) остава старото поведение — гейтът от темата.
            sender = ((mesh or {}).get("node_id") or "").lower() or None
            gateway = ((mesh or {}).get("gateway_id") or parts["node"] or "").lower() or None
            device_key = sender or parts["node"] or topic
            device_proto = "meshtastic"
            if mesh:
                decoded["packet_type"] = mesh["packet_type"]
                decoded["decoder_id"] = mesh["decoder_id"]
                decoded["decode_status"] = mesh["decode_status"]
                decoded["decode_error"] = mesh["decode_error"]
                decoded["decoded"] = {
                    **(decoded.get("decoded") or {}),
                    "text": mesh["text"],
                    "battery": mesh["battery"],
                    "lat": mesh["lat"],
                    "lng": mesh["lng"],
                    "channel": parts["channel"] or mesh.get("channel_id"),
                    "node": sender or parts["node"],
                    "gateway": gateway,
                    "packet_id": mesh.get("packet_id"),
                    "snr": mesh.get("snr"),
                    "rssi": mesh.get("rssi"),
                    "neighbors": mesh.get("neighbors"),
                    "route": mesh.get("route"),
                    "user": mesh.get("user"),
                    "ack_request_id": mesh.get("ack_request_id"),
                    "ack_error_reason": mesh.get("ack_error_reason"),
                    # Ф11: за тригерите/условията на автоматизацията (hops, via_mqtt, метрики)
                    "hop_start": _small16(mesh.get("hop_start")),
                    "hop_limit": _small16(mesh.get("hop_limit")),
                    "via_mqtt": mesh.get("via_mqtt"),
                    "portnum": mesh.get("portnum_num"),
                    "voltage": mesh.get("voltage"),
                    "temperature": mesh.get("temperature"),
                    "channel_util": mesh.get("channel_util"),
                    "air_util_tx": mesh.get("air_util_tx"),
                    "uptime": mesh.get("uptime"),
                }
        else:
            device_key = topic
            device_proto = "mqtt"
            sender = gateway = None
            if not topic.startswith(("meshgate/", "deadletter/")):
                ch0 = topic.split("/")
                self.obs.count_gateway(f"{ch0[0]}/{ch0[1]}" if len(ch0) > 1 else topic, None)
            cls = self._classify(topic, username, origin, None)
            zone = cls.zone
            pctx = self._policy_ctx(topic, payload, None, None, origin)
            if pctx is not None and self.policy is not None:
                pctx.src_zone, pctx.dst_zone = zone, cls.dst
                pctx.username = username     # етап 4: личният акаунт на локалния мост (слага го EMQX)
                if self.policy.apply(pctx, "core").blocked:
                    self.policy_denied += 1
                    return

        # заглушени/блокирани възли (по желание на собственика): пакетите им
        # не се записват, не рутират и не известяват — само се броят
        flags = await self.pool.fetchrow(
            "SELECT muted, blocked FROM devices"
            " WHERE protocol = $1 AND external_id = $2",
            device_proto, device_key,
        )
        if flags is not None and (flags["muted"] or flags["blocked"]):
            self.muted_dropped += 1
            return

        # платформените ИЗХОДНИ теми (meshgate/… на HA адаптера) не са
        # устройства-сензори — записваме пакета за преглед, без device ред
        is_platform_output = topic.startswith(("meshgate/", "deadletter/"))

        # PG text/jsonb отхвърля NUL ("\u0000"); бинарните protobuf
        # payload-и понякога декодират до такива низове — чистим НА МЯСТО
        # всички текстове; суровите байтове остават в payload_raw
        _strip_nuls(decoded)
        _normalize_signal(decoded)

        name_change = None
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                if not is_platform_output:
                    device_id = await conn.fetchval(
                        "INSERT INTO devices (protocol, external_id, name, last_seen_at, status)"
                        " VALUES ($1, $2, $2, now(), 'online')"
                        " ON CONFLICT (protocol, external_id)"
                        " DO UPDATE SET last_seen_at = now(), status = 'online'"
                        " RETURNING id",
                        device_proto,
                        device_key,
                    )
                else:
                    device_id = await conn.fetchval(
                        "SELECT id FROM devices WHERE protocol = $1 AND external_id = $2",
                        "platform", "meshgate-output",
                    )
                    if device_id is None:
                        device_id = await conn.fetchval(
                            "INSERT INTO devices (protocol, external_id, name, status)"
                            " VALUES ('platform', 'meshgate-output', 'платформени изходи', 'online')"
                            " ON CONFLICT (protocol, external_id) DO NOTHING RETURNING id",
                        )
                # PostgreSQL text/jsonb не приемат NUL байтове; бинарните
                # protobuf payload-и понякога ги вадят като текст —
                # _strip_nuls ги е махнал още на входа; суровият байт
                # остава в payload_raw
                # Т36: NODEINFO с decoded User → учим името на възела ВЕДНЪЖ;
                # COALESCE пази старото име ако новият пакет е по-беден
                # Т37: кой реален MQTT гейт излъча пакета и в кой канал —
                # кръстосаната референция гейтове×канали (без routing:* изходи
                # и платформени теми — те са платформа, не гейтове).
                # gateway_id е в mesh (envelope), каналът — от темата.
                u = (decoded.get("decoded") or {}).get("user")
                if u and device_proto == "meshtastic" and device_key:
                    is_map = (decoded.get("packet_type") == "meshtastic-map")
                    # MAP_REPORT описва възела, който го публикува по MQTT, т.е.
                    # ГЕЙТА (08 §4); NODEINFO описва подателя.
                    target = (gateway if is_map and gateway and gateway.startswith("!")
                              else device_key).lower()
                    claimed = (u.get("id") or "").lower() if not is_map else ""
                    if claimed and claimed.startswith("!") and claimed != target:
                        # NODEINFO user.id ≠ from → подправен/препратен пакет:
                        # не учим името, само отбелязваме
                        u["id_mismatch"] = True
                        self.name_id_mismatch += 1
                    else:
                        name_change = (target, await learn_user(
                            conn, target, u, source="map_report" if is_map else "nodeinfo",
                            gateway_id=gateway))
                packet_id = await conn.fetchval(
                    "INSERT INTO packets (topic, packet_type, payload_raw, payload_text,"
                    " payload_size, decode_status, decode_error, decoder_id, origin,"
                    " from_node, gateway_node, mesh_packet_id, portnum, channel,"
                    " bridge_id, hop_start, hop_limit, via_mqtt, zone, pki)"
                    " VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15::uuid,"
                    " $16,$17,$18,$19,$20) RETURNING id",
                    topic,
                    decoded["packet_type"],
                    payload,
                    decoded.get("payload_text"),
                    len(payload),
                    decoded["decode_status"],
                    decoded.get("decode_error"),
                    decoded.get("decoder_id"),
                    origin,
                    sender if device_proto == "meshtastic" else None,
                    gateway if device_proto == "meshtastic" else None,
                    (mesh or {}).get("packet_id"),
                    _small16((mesh or {}).get("portnum_num")),
                    (parts["channel"] or (mesh or {}).get("channel_id")) if mesh else None,
                    _bridge_uuid(origin),
                    _small16((mesh or {}).get("hop_start")),
                    _small16((mesh or {}).get("hop_limit")),
                    (mesh or {}).get("via_mqtt"),
                    zone,
                    bool((mesh or {}).get("pki")),
                )
                await conn.execute(
                    "INSERT INTO events (device_id, packet_id, source, event_type, payload)"
                    " VALUES ($1,$2,'generic-mqtt',$3,$4::jsonb)",
                    device_id,
                    packet_id,
                    decoded["packet_type"],
                    json.dumps(
                        {
                            "text": decoded.get("payload_text"),
                            "decoded": decoded.get("decoded"),
                            "size": len(payload),
                        }
                    ),
                )

        self._last_mesh_key = None      # записан е: грешка надолу (мост, правила) не бива да пуска копията пак

        # Ф6a: пасивно обогатяване (NODEINFO/MAP_REPORT/POSITION/NEIGHBORINFO/TRACEROUTE/
        # TELEMETRY → node_attr_obs); синхронно в паметта, записът е на партиди
        if mesh and self.enrich is not None and device_proto == "meshtastic":
            try:
                self._learn_mark(mesh, gateway, origin)   # П2: пакетът мина нормално — не се учи втори път
                self.enrich.collect(mesh, sender, gateway, origin, zone,
                                    conf_cap=STOPPED_CONF_CAP if zone == "external" else None)
            except Exception:
                log.exception("enrich: collect")

        if name_change is not None and self.names is not None:
            self.names.invalidate()      # след записа (commit) — иначе презареждането може да прочете старото име
        if name_change is not None and self.automation is not None:
            self.automation.on_name_change(*name_change)

        if mesh and mesh.get("pki"):
            self.pki_opaque += 1
        bus.publish(
            {
                "type": "packet",
                "data": {
                    "id": str(packet_id),
                    "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    "topic": topic,
                    "packet_type": decoded["packet_type"],
                    "decode_status": decoded["decode_status"],
                    "payload_size": len(payload),
                    "origin": origin,
                    # както в REST /v1/packets: канал и възел от темата — иначе живите редове нямат „възел“ и падат от филтрите по канал/възел
                    "channel": (parts or topic_parts(topic))["channel"],
                    "node": (parts or topic_parts(topic))["node"],
                    "from": sender if device_proto == "meshtastic" else None,   # подателят (както колоната from_node и ?from= в REST) — т.1 Е1
                    **({"self_echo": True} if self_echo is not None else {}),
                    **({"pki": True} if mesh and mesh.get("pki") else {}),
                },
            }
        )

        # тестовата мрежа (msh/TEST/…): записва се и се мери, но не излиза към външните клиенти
        # (MeshControl и др.), мостове (освен тестовия), рутиране и HA; към известията и автоматизацията —
        # само до каналите и правилата „TST-…“ (Е5: проверка на известията със същия път като живия)
        test_net = topic.startswith(TEST_TOPIC_PREFIX)
        want_ext = self.ext is not None and self.ext.wants("packet") and not test_net
        want_clean = self.clean is not None and self.clean.enabled and self_echo is None and not test_net
        if sender and mesh and mesh.get("packet_id") and (want_ext or want_clean):
            try:   # Ф9: mg.packet.v1 към /v1/ext/ws; №7: същият документ към mg/clean/… (синхронно, без I/O)
                from ..ext.hub import iso, packet_event
                ev = packet_event(
                    from_node=sender, packet_id=mesh["packet_id"], ts=iso(), channel=(parts["channel"] or mesh.get("channel_id")) if parts else None,
                    portnum=mesh.get("portnum_num"), hop_start=mesh.get("hop_start"), hop_limit=mesh.get("hop_limit"),
                    via_mqtt=mesh.get("via_mqtt"), size=len(payload), origin=origin, zone=zone, gateway_id=gateway,
                    heard_by_count=self.ext.heard_count(sender, mesh["packet_id"]) if self.ext is not None else 1,
                    verdict="self_echo" if self_echo is not None else "accepted")
                if want_ext:
                    self.ext.emit("packet", ev)
                if want_clean:
                    self.clean.offer(ev)
            except Exception:
                log.exception("ext: packet event")

        if self_echo is not None:
            # Ф12: ехото на собствено предаване не стига до мостове, рутиране, известия, HA, автоматизация
            self.self_echo += 1
            return
        if test_net:
            # само към тестовия мост (вторият брокер) — за проверката „↑ навън към мост“
            self.test_isolated += 1
            try:
                await self.bridge.handle_local(topic, payload, decoded["packet_type"], origin, src_zone=zone,
                                               channel=(parts["channel"] if parts else None), test_net=True)
            except Exception:
                log.exception("testnet: тестовият мост")
            if self.notify is not None:
                self.notify.handle_local(topic, decoded.get("decoded"), origin, test=True)
            if self.automation is not None:
                self.automation.on_ingest(topic, decoded.get("decoded"), origin, decoded.get("packet_type"), test=True)
            return

        await self.bridge.handle_local(topic, payload, decoded["packet_type"], origin,
                                       src_zone=zone,
                                       channel=(parts["channel"] if parts else None))
        if self.routing is not None:
            await self._run_routing(topic, payload, decoded.get("decoded"), origin, pctx)
        if self.notify is not None:
            # неблокиращо: engine-ът си има опашка и работник
            self.notify.handle_local(topic, decoded.get("decoded"), origin)
        if self.ha is not None:
            # неблокиращо: HA адаптерът също има опашка
            self.ha.handle_local(topic, decoded.get("decoded"), origin)
        if self.automation is not None:
            # неблокиращо: шина с ограничена опашка (drop-oldest); O(1), без I/O
            self.automation.on_ingest(topic, decoded.get("decoded"), origin,
                                      decoded.get("packet_type"))

    MAX_BG_ROUTING = 200

    def _classify(self, topic, username, origin, gateway_id):
        """ФZ: зона на източника (+ накъде сочи темата)."""
        from ..zones.classify import classify
        if self.zones is None:
            return classify(topic, username=username, origin=origin, gateway_id=gateway_id)
        c = self.zones.classify(topic, username=username, origin=origin, gateway_id=gateway_id)
        if c.spoofed:
            self.zone_spoofed += 1
            if self.zone_spoofed in (1, 10, 100) or self.zone_spoofed % 1000 == 0:
                log.warning("zones: гейт %s е доверен, но съобщението е от креденшъл %s "
                            "— клас external (%d пъти)", gateway_id, username, self.zone_spoofed)
        return c

    @staticmethod
    def _policy_ctx(topic, payload, mesh, parts, origin) -> PolicyCtx | None:
        """Атрибуцията на пакета за policy/routing. None за платформени теми и
        изходи на самата платформа (routing:/ha:/system: …) — те не са входящ
        трафик, филтрите не ги засягат."""
        if topic.startswith(("meshgate/", "deadletter/", "homeassistant/")):
            return None
        is_bridge = origin.startswith("bridge:")
        if origin != "local" and not is_bridge:
            return None
        bid = origin[7:] if is_bridge else None
        if mesh is None and parts is None and topic.startswith("msh/"):
            return None
        if parts is None:  # не-mesh тема (IoT/външна)
            return PolicyCtx(bridge_id=bid, size=len(payload),
                             source_kind="bridge" if is_bridge else "iot", topic=topic)
        m = mesh or {}
        node = m.get("node_id")
        frm = None
        if isinstance(node, str) and node.startswith("!"):
            try:
                frm = int(node[1:], 16)
            except ValueError:
                pass
        gw = (m.get("gateway_id") or parts["node"] or "")
        to = m.get("to")
        return PolicyCtx(
            bridge_id=bid, gateway_id=gw.lower() if isinstance(gw, str) and gw else None,
            channel=parts["channel"] or m.get("channel_id"), portnum=m.get("portnum_num"),
            from_node=frm, to=to if isinstance(to, int) and not isinstance(to, bool) else None,
            packet_id=m.get("packet_id") if isinstance(m.get("packet_id"), int) else None,
            hops=hops_of(m.get("hop_start"), m.get("hop_limit")),
            size=m.get("size") if m.get("size") is not None else len(payload),
            source_kind="bridge" if is_bridge else "direct", topic=topic)

    async def _run_routing(self, topic, payload, doc, origin, attrib=None) -> None:
        """routing.handle_local като фонова задача; над лимита се чака inline
        (естествен backpressure вместо неограничен растеж)."""
        if len(self._bg) >= self.MAX_BG_ROUTING:
            await self.routing.handle_local(topic, payload, doc, origin, attrib)
            return
        t = asyncio.ensure_future(self.routing.handle_local(topic, payload, doc, origin, attrib))
        self._bg.add(t)

        def _done(task: asyncio.Task) -> None:
            self._bg.discard(task)
            if not task.cancelled() and task.exception() is not None:
                log.error("routing: необработена грешка", exc_info=task.exception())

        t.add_done_callback(_done)

    async def publish_local(
        self, topic: str, payload: bytes, origin_marker: str, qos: int = 0, retain: bool = False
    ) -> None:
        """Публикуване в локалния брокер от името на платформата (routing
        дестинации) — с origin marker, за да не се зацикля обработката."""
        from paho.mqtt.packettypes import PacketTypes
        from paho.mqtt.properties import Properties as PahoProps

        if self._client is None:
            raise RuntimeError("ingest: няма връзка с брокера")
        props = PahoProps(PacketTypes.PUBLISH)
        props.UserProperty = signed_props(origin_marker, topic, payload)      # №3
        await self._client.publish(
            topic, payload=payload, qos=qos, retain=retain, properties=props
        )

    def stop(self) -> None:
        self._stop.set()


def _small16(v):
    return v if isinstance(v, int) and not isinstance(v, bool) and 0 <= v < 32768 else None


def payload_fingerprint(topic: str, payload: bytes) -> str:
    return hashlib.sha256(f"{topic}|".encode() + payload).hexdigest()


_clean_str, _strip_nuls = clean_str, clean_json      # NUL, самотни сурогати, NaN/Infinity (виж cleanjson.py)


def _to_number(v, as_int: bool = False):
    """Нормализира сигнал (snr/rssi) до число или None. Индексът
    events_snr_pulse_idx кастира snr към numeric — един нечислов низ
    ("n/a") прави INSERT-а невъзможен (QA-B09)."""
    if isinstance(v, bool) or v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if f != f or f in (float("inf"), float("-inf")):
        return None
    return int(round(f)) if as_int else f


def _normalize_signal(decoded: dict) -> None:
    inner = decoded.get("decoded")
    if not isinstance(inner, dict):
        return
    if "snr" in inner:
        inner["snr"] = _to_number(inner["snr"])
    if "rssi" in inner:
        inner["rssi"] = _to_number(inner["rssi"], as_int=True)
    nb = inner.get("neighbors")
    if isinstance(nb, list):
        for n in nb:
            if isinstance(n, dict) and "snr" in n:
                n["snr"] = _to_number(n["snr"])
