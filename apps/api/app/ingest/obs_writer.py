"""Ф1: ObsWriter — натрупва „ушите" (packet_obs) и броячите гейт×канал в
паметта и ги пише на всеки ~2 s с executemany ... ON CONFLICT DO UPDATE.

Ухо = (подател, packet_id, гейт, мост, ден). Всяко следващо копие на същото
ухо само увеличава copies/last_ts и пази най-добрия SNR. record() е
синхронна и не блокира ingest; паметта е ограничена (max_keys → ранно
изпразване, 2×max_keys → отхвърляне с брояч). Нищо не се губи при спиране:
stop() прави последно изпразване.

Споделен е между ingest (директни гейтове и копия през мост) и bridge engine
(копията, които кръстосаният дедуп реже — N3)."""

import asyncio
import datetime as _dt
import logging
import re
import time
import uuid
from dataclasses import dataclass

import asyncpg

from .mesh_decode import decode_envelope_protobuf, envelope_info, topic_parts

log = logging.getLogger("meshgate.obs")

FLUSH_INTERVAL_S = 2.0
MAX_KEYS = 20000          # ранно изпразване
PARTITION_AHEAD_DAYS = 7  # днес..днес+7
PARTITION_RE = re.compile(r"^packet_obs_(\d{4})(\d{2})(\d{2})$")


def utc_day(ts: float) -> _dt.date:
    return _dt.datetime.fromtimestamp(ts, _dt.timezone.utc).date()


def partition_name(day: _dt.date) -> str:
    return f"packet_obs_{day:%Y%m%d}"


def partition_day(name: str) -> _dt.date | None:
    m = PARTITION_RE.match(name)
    if not m:
        return None
    try:
        return _dt.date(int(m[1]), int(m[2]), int(m[3]))
    except ValueError:
        return None


def partitions_to_drop(names: list[str], today: _dt.date, keep_days: int) -> list[str]:
    """Дяловете със ден < today-keep_days (само коректно именувани)."""
    cutoff = today - _dt.timedelta(days=max(keep_days, 1))
    out = []
    for n in names:
        d = partition_day(n)
        if d is not None and d < cutoff:
            out.append(n)
    return sorted(out)


def _bridge_uuid(origin: str | None) -> str | None:
    """origin 'bridge:<uuid>' → uuid низ; локален/друг origin → None (директно)."""
    if origin and origin.startswith("bridge:"):
        try:
            return str(uuid.UUID(origin[7:]))
        except ValueError:
            return None
    return None


def obs_from_mesh(mesh: dict | None, topic: str, origin: str | None,
                  ts: float | None = None, zone: str | None = None) -> "Obs | None":
    """Декодиран mesh (envelope_info/decode_envelope_protobuf) → Obs или None
    (без подател/packet_id/гейт няма ухо за записване)."""
    if not mesh or not mesh.get("packet_id"):
        return None
    node = mesh.get("node_id")
    if not (isinstance(node, str) and node.startswith("!")):
        return None
    try:
        mesh_from = int(node[1:], 16)
        packet_id = int(mesh["packet_id"])
    except (ValueError, TypeError, OverflowError):
        return None
    if not (0 <= mesh_from <= 0xFFFFFFFF) or not (0 < packet_id < 2 ** 63):
        return None   # извън bigint/uint32 → би отровило цялата партида (№1)
    parts = topic_parts(topic)
    gw = (mesh.get("gateway_id") or parts["node"] or "")
    gw = _clean_text(gw).lower() if isinstance(gw, str) else ""
    if not gw:
        return None
    ch = parts["channel"] or mesh.get("channel_id")
    return Obs(
        mesh_from=mesh_from, packet_id=packet_id, gateway_id=gw,
        bridge_id=_bridge_uuid(origin), ts=ts if ts is not None else time.time(),
        channel=_clean_text(ch) if isinstance(ch, str) else None,
        portnum=mesh.get("portnum_num"), hop_start=mesh.get("hop_start"),
        hop_limit=mesh.get("hop_limit"), via_mqtt=mesh.get("via_mqtt"),
        snr=_f32(mesh.get("snr")), rssi=_i32(mesh.get("rssi")),
        size=_i32(mesh.get("size")), zone=zone,
        relay_node=_rng(mesh.get("relay_node"), 255),
        next_hop=_rng(mesh.get("next_hop"), 255),
        rx_time=_rx_time(mesh.get("rx_time")),
        to_node=_rng(mesh.get("to"), 0xFFFFFFFF),
    )


def _clean_text(v: str) -> str:
    """NUL не се побира в text на PostgreSQL → маха се (№1)."""
    return v.replace("\x00", "") if "\x00" in v else v


def _i32(v) -> int | None:
    return v if isinstance(v, int) and not isinstance(v, bool) \
        and -2 ** 31 <= v < 2 ** 31 else None


def _rng(v, hi: int) -> int | None:
    """0..hi или None (извън диапазон не трови партидата — №1)."""
    return v if isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= hi else None


def _rx_time(v) -> int | None:
    """unix секунди; 0/None/извън ±30 дни от сега → None."""
    if not isinstance(v, int) or isinstance(v, bool) or v <= 0:
        return None
    return v if abs(v - time.time()) <= 30 * 86400 else None


def _f32(v) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return float(v) if abs(v) < 3e38 and v == v else None


def decode_mesh(topic: str, payload: bytes, psk_map: dict | None = None, key_bag=None) -> dict | None:
    """Сурово MQTT съобщение → mesh dict (envelope_info/protobuf) или None."""
    if not topic.startswith("msh/"):
        return None
    mesh = None
    try:
        mesh = envelope_info(payload.decode("utf-8"))
    except UnicodeDecodeError:
        pass
    if mesh is None:
        mesh = decode_envelope_protobuf(payload, psk_map, key_bag)
    return mesh


def decode_obs(topic: str, payload: bytes, origin: str | None,
               psk_map: dict | None = None, ts: float | None = None, key_bag=None) -> "Obs | None":
    """Самостоятелно декодиране на сурово MQTT съобщение до Obs — за bridge
    engine-а, който реже дубликата ПРЕДИ ingest да го е видял."""
    mesh = decode_mesh(topic, payload, psk_map, key_bag)
    return obs_from_mesh(mesh, topic, origin, ts,
                         zone=origin if origin and origin.startswith("bridge:") else None)


@dataclass
class Obs:
    mesh_from: int
    packet_id: int
    gateway_id: str
    bridge_id: str | None
    ts: float
    channel: str | None = None
    portnum: int | None = None
    hop_start: int | None = None
    hop_limit: int | None = None
    via_mqtt: bool | None = None
    snr: float | None = None
    rssi: int | None = None
    size: int | None = None
    zone: str | None = None   # ФZ: зона на източника (own/external/bridge:<id>/…)
    relay_node: int | None = None   # Е0.1: последен байт на релето (0..255)
    next_hop: int | None = None
    rx_time: int | None = None      # unix секунди (MeshPacket.rx_time)
    to_node: int | None = None      # MeshPacket.to (uint32)

    def key(self) -> tuple:
        return (self.mesh_from, self.packet_id, self.gateway_id, self.bridge_id,
                utc_day(self.ts))


@dataclass
class _Agg:
    obs: Obs          # първото копие (метаданни)
    first_ts: float
    last_ts: float
    copies: int = 1
    snr: float | None = None
    rssi: int | None = None


UPSERT_OBS = (
    "INSERT INTO packet_obs (mesh_from, packet_id, gateway_id, bridge_id, day,"
    " first_ts, last_ts, copies, channel, portnum, hop_start, hop_limit,"
    " via_mqtt, rx_snr, rx_rssi, size, zone, relay_node, next_hop, rx_time, to_node)"
    " VALUES ($1,$2,$3,$4::uuid,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16,$17,"
    "  $18,$19,$20,$21)"
    " ON CONFLICT (mesh_from, packet_id, gateway_id,"
    "  (coalesce(bridge_id, '00000000-0000-0000-0000-000000000000'::uuid)), day)"
    " DO UPDATE SET"
    "  copies = packet_obs.copies + EXCLUDED.copies,"
    "  first_ts = least(packet_obs.first_ts, EXCLUDED.first_ts),"
    "  last_ts = greatest(packet_obs.last_ts, EXCLUDED.last_ts),"
    "  rx_rssi = CASE WHEN EXCLUDED.rx_snr IS NOT NULL AND"
    "   (packet_obs.rx_snr IS NULL OR EXCLUDED.rx_snr > packet_obs.rx_snr)"
    "   THEN EXCLUDED.rx_rssi ELSE packet_obs.rx_rssi END,"
    "  rx_snr = CASE WHEN EXCLUDED.rx_snr IS NOT NULL AND"
    "   (packet_obs.rx_snr IS NULL OR EXCLUDED.rx_snr > packet_obs.rx_snr)"
    "   THEN EXCLUDED.rx_snr ELSE packet_obs.rx_snr END,"
    "  hop_start = coalesce(packet_obs.hop_start, EXCLUDED.hop_start),"
    "  hop_limit = coalesce(packet_obs.hop_limit, EXCLUDED.hop_limit),"
    "  via_mqtt = coalesce(packet_obs.via_mqtt, EXCLUDED.via_mqtt),"
    "  portnum = coalesce(packet_obs.portnum, EXCLUDED.portnum),"
    "  size = coalesce(packet_obs.size, EXCLUDED.size),"
    "  zone = coalesce(packet_obs.zone, EXCLUDED.zone),"
    "  relay_node = coalesce(packet_obs.relay_node, EXCLUDED.relay_node),"
    "  next_hop = coalesce(packet_obs.next_hop, EXCLUDED.next_hop),"
    "  rx_time = coalesce(packet_obs.rx_time, EXCLUDED.rx_time),"
    "  to_node = coalesce(packet_obs.to_node, EXCLUDED.to_node)"
)
UPSERT_GWCH = (
    "INSERT INTO gateway_channels (gateway_id, channel, packets, last_ts)"
    " VALUES ($1,$2,$3,$4)"
    " ON CONFLICT (gateway_id, channel) DO UPDATE SET"
    "  packets = gateway_channels.packets + EXCLUDED.packets,"
    "  last_ts = greatest(gateway_channels.last_ts, EXCLUDED.last_ts)"
)
UPDATE_HEARD = (
    "UPDATE devices SET last_seen_at = greatest(last_seen_at, $3)"
    " WHERE protocol = $1 AND external_id = $2"
)

# Е1: акаунтът на качващия гейта (радио зад MeshControl ли е) — след UPSERT_GW, гейтът вече съществува
GW_SUITE_SQL = (
    "UPDATE gateways g SET via_suite = x.cid,"
    "       via_suite_at = greatest(coalesce(g.via_suite_at, x.ts), x.ts)"
    "  FROM (SELECT DISTINCT ON (u.gw) u.gw, c.id AS cid, u.ts"
    "          FROM unnest($1::text[], $2::text[], $3::timestamptz[]) AS u(gw, usr, ts)"
    "          JOIN mqtt_credentials c ON c.username = u.usr AND c.kind = 'suite'"
    "         ORDER BY u.gw, u.ts DESC) x"
    " WHERE g.gateway_id = x.gw"
)
# с кой акаунт качва направо („Чий е?“ на акаунта дава нивото на гейта)
GW_USER_SQL = (
    "UPDATE gateways g SET last_user = x.usr, last_user_at = x.ts"
    "  FROM (SELECT DISTINCT ON (u.gw) u.gw, u.usr, u.ts"
    "          FROM unnest($1::text[], $2::text[], $3::timestamptz[]) AS u(gw, usr, ts) ORDER BY u.gw, u.ts DESC) x"
    " WHERE g.gateway_id = x.gw AND x.ts >= coalesce(g.last_user_at, '-infinity'::timestamptz)"
)
GW_OTHER_SQL = (
    "UPDATE gateways g SET other_user_at = greatest(coalesce(g.other_user_at, x.ts), x.ts)"
    "  FROM (SELECT u.gw, max(u.ts) AS ts"
    "          FROM unnest($1::text[], $2::text[], $3::timestamptz[]) AS u(gw, usr, ts)"
    "         WHERE NOT EXISTS (SELECT 1 FROM mqtt_credentials c"
    "                            WHERE c.username = u.usr AND c.kind = 'suite')"
    "         GROUP BY u.gw) x"
    " WHERE g.gateway_id = x.gw"
)

UPSERT_GW = (
    "INSERT INTO gateways (gateway_id, kind, last_heard)"
    " VALUES ($1, CASE WHEN $1 LIKE 'bridge:%' THEN 'bridge' ELSE 'mqtt' END, $2)"
    " ON CONFLICT (gateway_id) DO UPDATE SET"
    "  last_heard = greatest(gateways.last_heard, EXCLUDED.last_heard)"
)


async def ensure_partitions(pool: asyncpg.Pool, today: _dt.date | None = None,
                            ahead: int = PARTITION_AHEAD_DAYS) -> int:
    """Създава дяловете днес..днес+ahead (идемпотентно; днес-1 за часови пояс)."""
    today = today or utc_day(time.time())
    await pool.execute("SELECT packet_obs_ensure_partitions($1::date, $2::int)",
                       today - _dt.timedelta(days=1), ahead + 1)
    return ahead + 2


async def drop_old_partitions(pool: asyncpg.Pool, keep_days: int,
                              today: _dt.date | None = None) -> list[str]:
    """Маха дяловете по-стари от keep_days (DROP TABLE — без дълго DELETE)."""
    today = today or utc_day(time.time())
    rows = await pool.fetch(
        "SELECT c.relname FROM pg_inherits i JOIN pg_class c ON c.oid = i.inhrelid"
        " WHERE i.inhparent = 'packet_obs'::regclass")
    dropped = partitions_to_drop([r["relname"] for r in rows], today, keep_days)
    for name in dropped:
        # name е валидиран с PARTITION_RE → безопасен идентификатор
        await pool.execute(f'DROP TABLE IF EXISTS "{name}"')
    return dropped


class ObsWriter:
    def __init__(self, pool: asyncpg.Pool | None, flush_interval: float = FLUSH_INTERVAL_S,
                 max_keys: int = MAX_KEYS):
        self.pool = pool
        self.flush_interval = flush_interval
        self.max_keys = max_keys
        self._obs: dict[tuple, _Agg] = {}
        self._gw: dict[tuple, list] = {}   # (gateway, channel) → [брой, last_ts]
        self._gwu: dict[tuple, float] = {}  # Е1: (гейт, акаунт на качващия) → последно
        self._known_gw: set[str] = set()   # етап 7: гейтовете, които вече са записвани от този процес
        self.on_new_gateways = None        # callback(set[str]) — нов гейт → точката веднага
        self._heard: dict[tuple, float] = {}   # (protocol, external_id) → последно ЧУВАНЕ
                                               # (пише се ПРЕДИ филтрите и дедупа — „кога го чухме"
                                               # е факт от ефира, не следствие от нашата политика)
        self._task: asyncio.Task | None = None
        self._wake = asyncio.Event()
        self._stop = asyncio.Event()
        self._flush_lock = asyncio.Lock()
        self.counters = {
            "recorded": 0, "flushed_rows": 0, "flushes": 0, "dropped_overflow": 0,
            "errors": 0, "last_flush_ms": 0.0, "max_flush_ms": 0.0, "last_error": None,
        }

    # --- запис (синхронно, без I/O) ---

    @property
    def pending(self) -> int:
        return len(self._obs) + len(self._gw) + len(self._heard)

    def record(self, o: Obs | None) -> bool:
        """Добавя ухо. False ако е отхвърлено (памет над твърдия лимит)."""
        if o is None:
            return False
        k = o.key()
        a = self._obs.get(k)
        if a is None:
            if len(self._obs) >= 2 * self.max_keys:
                self.counters["dropped_overflow"] += 1
                return False
            a = self._obs[k] = _Agg(obs=o, first_ts=o.ts, last_ts=o.ts, copies=0)
            if len(self._obs) >= self.max_keys:
                self._wake.set()
        a.copies += 1
        a.first_ts = min(a.first_ts, o.ts)
        a.last_ts = max(a.last_ts, o.ts)
        if o.snr is not None and (a.snr is None or o.snr > a.snr):
            a.snr, a.rssi = o.snr, o.rssi
        elif a.snr is None and a.rssi is None and o.rssi is not None:
            a.rssi = o.rssi
        self.counters["recorded"] += 1
        return True

    def mark_heard(self, protocol: str | None, external_id: str | None,
                   ts: float | None = None) -> None:
        """Устройството е чуто сега. Само ОБНОВЯВА вече съществуващ ред — нови
        редове се създават по нормалния път, за да не може спрян трафик да пълни
        таблицата. Партидно, без I/O тук."""
        if not protocol or not external_id:
            return
        k = (protocol, external_id)
        t = ts if ts is not None else time.time()
        if k not in self._heard and len(self._heard) >= 2 * self.max_keys:
            return
        if t > self._heard.get(k, 0.0):
            self._heard[k] = t

    def count_gateway(self, gateway_id: str | None, channel: str | None,
                      ts: float | None = None) -> None:
        """Брояч гейт×канал + регистър на гейтовете (преди дедупа — N2)."""
        if not gateway_id:
            return
        gateway_id = _clean_text(gateway_id)
        channel = _clean_text(channel) if isinstance(channel, str) else channel
        if not gateway_id:
            return
        k = (gateway_id, channel or "_other")
        e = self._gw.get(k)
        ts = ts if ts is not None else time.time()
        if e is None:
            if len(self._gw) >= 2 * self.max_keys:
                self.counters["dropped_overflow"] += 1
                return
            self._gw[k] = [1, ts]
        else:
            e[0] += 1
            e[1] = max(e[1], ts)

    def gateway_user(self, gateway_id: str | None, username: str | None, ts: float | None = None) -> None:
        """Е1: кой акаунт качва гейта (за радиото зад MeshControl). Само пряко качване от клиент."""
        if not gateway_id or not username:
            return
        k = (_clean_text(gateway_id), username)
        if not k[0]:
            return
        if k not in self._gwu and len(self._gwu) >= self.max_keys:
            self.counters["dropped_overflow"] += 1
            return
        t = ts if ts is not None else time.time()
        if t > self._gwu.get(k, 0.0):
            self._gwu[k] = t

    async def _write_gw_users(self, gwu: dict) -> None:
        """Отделно от главната партида: грешка тук не връща ушите в паметта (най-много се губи
        една маркировка, следващото чуване я прави пак)."""
        if not gwu:
            return
        items = sorted(gwu.items())
        a = [g for (g, _u), _t in items]
        b = [u for (_g, u), _t in items]
        c = [_ts(t) for _k, t in items]
        try:
            async with self.pool.acquire() as conn:
                async with conn.transaction():
                    await conn.execute(GW_SUITE_SQL, a, b, c)
                    await conn.execute(GW_OTHER_SQL, a, b, c)
                    await conn.execute(GW_USER_SQL, a, b, c)
        except asyncio.CancelledError:
            self._requeue_gw_users(gwu)
            raise
        except Exception:      # noqa: BLE001
            log.exception("obs: акаунтите на гейтовете не се записаха")

    def _requeue_gw_users(self, gwu: dict) -> None:
        for k, t in gwu.items():
            if t > self._gwu.get(k, 0.0) and (k in self._gwu or len(self._gwu) < self.max_keys):
                self._gwu[k] = t

    # --- изпразване ---

    async def flush(self) -> int:
        if self.pool is None:
            return 0
        async with self._flush_lock:
            obs, self._obs = self._obs, {}
            gw, self._gw = self._gw, {}
            heard, self._heard = self._heard, {}
            gwu, self._gwu = self._gwu, {}
            if not obs and not gw and not heard and not gwu:
                return 0
            t0 = time.monotonic()
            try:
                await self._write(obs, gw, heard)
            except asyncio.CancelledError:
                self._requeue(obs, gw, heard)          # №29: отмяна по време на запис не губи партидата
                self._requeue_gw_users(gwu)
                raise
            except Exception as exc:
                self.counters["errors"] += 1
                self.counters["last_error"] = str(exc)[:200]
                log.exception("obs: изпразването пропадна (%d уши) — връщам в паметта",
                              len(obs))
                self._requeue(obs, gw, heard)
                self._requeue_gw_users(gwu)              # и маркировките кой акаунт качва гейта
                return 0
            # преди уведомлението за нов гейт: точката се решава вече със знанието „зад MeshControl“
            await self._write_gw_users(gwu)
            new = {g for (g, _c) in gw} - self._known_gw
            if new:
                self._known_gw |= new
                if self.on_new_gateways is not None:
                    try:
                        self.on_new_gateways(new)
                    except Exception:      # noqa: BLE001 — уведомлението не бива да спира записа
                        log.exception("obs: уведомлението за нов гейт пропадна")
            ms = (time.monotonic() - t0) * 1000
            self.counters["flushes"] += 1
            self.counters["flushed_rows"] += len(obs)
            self.counters["last_flush_ms"] = round(ms, 1)
            self.counters["max_flush_ms"] = max(self.counters["max_flush_ms"], round(ms, 1))
            return len(obs)

    async def _write(self, obs: dict, gw: dict, heard: dict | None = None) -> None:
        rows = []
        for k in sorted(obs, key=lambda x: (x[4], x[0], x[1], x[2], x[3] or "")):
            a = obs[k]
            o = a.obs
            rows.append((
                o.mesh_from, o.packet_id, o.gateway_id, o.bridge_id, k[4],
                _ts(a.first_ts), _ts(a.last_ts), a.copies, o.channel,
                _i16(o.portnum), _i16(o.hop_start), _i16(o.hop_limit), o.via_mqtt,
                a.snr, a.rssi, o.size, o.zone,
                o.relay_node, o.next_hop,
                _ts(o.rx_time) if o.rx_time else None, o.to_node,
            ))
        for attempt in (1, 2):
            try:
                async with self.pool.acquire() as conn:
                    async with conn.transaction():  # всичко или нищо → безопасно requeue
                        if rows:
                            await conn.executemany(UPSERT_OBS, rows)
                        if gw:
                            gw_rows = [(g, c, e[0], _ts(e[1]))
                                       for (g, c), e in sorted(gw.items())]
                            await conn.executemany(UPSERT_GWCH, gw_rows)
                            seen: dict[str, float] = {}
                            for (g, _c), e in gw.items():
                                seen[g] = max(seen.get(g, 0.0), e[1])
                            await conn.executemany(
                                UPSERT_GW, [(g, _ts(t)) for g, t in sorted(seen.items())])
                        if heard:
                            await conn.executemany(UPDATE_HEARD, [
                                (p, e, _ts(t)) for (p, e), t in sorted(heard.items())])
                return
            except asyncpg.exceptions.CheckViolationError:
                # няма дял за деня (ново денонощие / бавен startup) → създай и пак
                if attempt == 2:
                    raise
                await ensure_partitions(self.pool, ahead=PARTITION_AHEAD_DAYS)
            except (asyncpg.exceptions.DataError, asyncpg.exceptions.PostgresError,
                    ValueError, TypeError, OverflowError):
                # лош ред в партидата (№1): ред по ред, лошите се изхвърлят
                await self._write_rowwise(rows, gw)
                return

    async def _write_rowwise(self, rows: list, gw: dict) -> None:
        bad = 0
        async with self.pool.acquire() as conn:
            for r in rows:
                try:
                    async with conn.transaction():
                        await conn.execute(UPSERT_OBS, *r)
                except asyncpg.exceptions.CheckViolationError:
                    await ensure_partitions(self.pool, ahead=PARTITION_AHEAD_DAYS)
                    try:
                        async with conn.transaction():
                            await conn.execute(UPSERT_OBS, *r)
                    except Exception:
                        bad += 1
                except Exception:
                    bad += 1
            seen: dict[str, float] = {}
            for (g, c), e in sorted(gw.items()):
                try:
                    async with conn.transaction():
                        await conn.execute(UPSERT_GWCH, g, c, e[0], _ts(e[1]))
                except Exception:
                    bad += 1
                    continue
                seen[g] = max(seen.get(g, 0.0), e[1])
            for g, t in sorted(seen.items()):
                try:
                    async with conn.transaction():
                        await conn.execute(UPSERT_GW, g, _ts(t))
                except Exception:
                    bad += 1
        if bad:
            self.counters["dropped_bad_rows"] = self.counters.get("dropped_bad_rows", 0) + bad
            log.warning("obs: изхвърлени %d лоши реда от партида", bad)

    def _requeue(self, obs: dict, gw: dict, heard: dict | None = None) -> None:
        """Неуспешна партида: слива се обратно (в границите на паметта)."""
        for k, a in obs.items():
            cur = self._obs.get(k)
            if cur is None:
                if len(self._obs) < 2 * self.max_keys:
                    self._obs[k] = a
                else:
                    self.counters["dropped_overflow"] += a.copies
            else:
                cur.copies += a.copies
                cur.first_ts = min(cur.first_ts, a.first_ts)
                cur.last_ts = max(cur.last_ts, a.last_ts)
                if a.snr is not None and (cur.snr is None or a.snr > cur.snr):
                    cur.snr, cur.rssi = a.snr, a.rssi
        for k, t in (heard or {}).items():
            if t > self._heard.get(k, 0.0) and (k in self._heard or len(self._heard) < 2 * self.max_keys):
                self._heard[k] = t
        for k, e in gw.items():
            cur = self._gw.get(k)
            if cur is None:
                if len(self._gw) < 2 * self.max_keys:
                    self._gw[k] = e
            else:
                cur[0] += e[0]
                cur[1] = max(cur[1], e[1])

    # --- жизнен цикъл ---

    def start(self) -> None:
        if self._task is None:
            self._stop.clear()
            self._task = asyncio.create_task(self._loop(), name="obs-writer")

    async def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=self.flush_interval)
            except asyncio.TimeoutError:
                pass
            self._wake.clear()
            try:
                await self.flush()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("obs: цикълът")

    async def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass
            self._task = None
        await self.flush()  # последно изпразване при спиране

    def stats(self) -> dict:
        return {**self.counters, "pending": self.pending}


def _ts(t: float) -> _dt.datetime:
    return _dt.datetime.fromtimestamp(t, _dt.timezone.utc)


def _i16(v) -> int | None:
    return v if isinstance(v, int) and -32768 <= v <= 32767 else None
