# MeshGate platform core.
# Built by the N&M Control team.

import asyncpg
import asyncio
import json
import time
import logging

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from . import db, fastjson, gw_analytics, security, selfhealth, servicelog
from .readcache import ReadCache
from .ext import capabilities
from .bridge.engine import BridgeEngine
from .bridge.secret import seal_existing
from .broker.adapter import BrokerUnavailable
from .ingest.mesh_decode import topic_parts
from .automation.service import AutomationService, EventPublisher
from .broker.adapter import EmqxAdapter
from .config import settings
from .permissions import sync_builtin_roles
from .channels.secrets import install_log_masking
from .channels_glue import migrate_plaintext_secrets, set_ingest as _channels_set_ingest
from .center.service import CenterService
from .analytics.engine import AnalyticsEngine
from .zones.quarantine import QuarantineManager
from .analytics.advisor import Advisor
from .critical import CriticalEngine
from .backup import backup_loop
from .ingest.gaps import gap_loop
from .ingest.gw_rollup import rollup_loop
from .endpoints.sync import sync_loop as endpoints_sync_loop
from .endpoints.sync import sync_soon as endpoints_sync_soon
from .measure.runner import measure_loop
from .ingest.obs_writer import ObsWriter, drop_old_partitions, ensure_partitions
from .ingest.service import IngestService
from .integrations.ha_engine import HomeAssistantEngine
from .names import NameResolver
from .enrich.collector import NodeEnricher
from .ext.hub import ExtHub
from .export.clean import CleanStream
from .ext.events import (node_enriched as _ext_node_enriched, anomalies as _ext_anomalies, critical as _ext_critical,
                         on_audit as _ext_on_audit)
from .enrich.mapnames import MapNamesService
from .routes import netadmin as netadmin_routes
from .notify.engine import NotificationEngine
from .policy.runtime import PolicyRuntime
from .zones.runtime import ZoneRuntime
from .valtext import validation_text
from .version import VERSION
from .routing.service import RoutingEngine, prune_executions
from .rescue.server import serve as rescue_serve
from .routes import admin as admin_routes
from .routes import admin_audit as admin_audit_routes
from .routes import automation as automation_routes, hooks as hooks_routes, audit, auth, broker, bridges, critical, dashboard, devices, enrichment, filters, gateways, grafana, ha, integration, meta, n8n, nodes, notifications, packets, profiles, routing, system, timeline, users, zones as zones_routes, clean as clean_routes, wizards as wizards_routes
from .routes import ext as ext_routes, incident as incident_routes, capacity as capacity_routes
from .routes import measure as measure_routes
from .routes import monitoring as monitoring_routes
from .routes import endpoints as endpoints_routes
from .routes import zone_levels as zone_levels_routes
from .routes import core_filters as core_filters_routes
from .routes import learning as learning_routes
from .routes import model_view as model_view_routes
from .routes import setup as setup_routes
from .routes import local_bridges as local_bridges_routes
from .routes import integr_overview
from .routes import advisor as advisor_routes, history as history_routes, analytics as analytics_routes, center as center_routes, metrics as metrics_routes

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
servicelog.install()
log = logging.getLogger("meshgate")

RETENTION_INTERVAL_S = 6 * 3600


async def bootstrap_admin(pool) -> None:
    count = await pool.fetchval("SELECT count(*) FROM users")
    if count:
        return
    s = settings()
    await pool.execute(
        "INSERT INTO users (username, password_hash, role) VALUES ($1,$2,'admin')",
        s.meshgate_admin_user,
        security.hash_password(s.meshgate_admin_password),
    )
    # първо пускане: списък 1 е празен — общите канали ги избира човекът от „Настройка стъпка по стъпка“
    await pool.execute("DELETE FROM known_channels WHERE added_by IS NULL AND channel NOT LIKE 'Test%'")
    if s.meshgate_admin_password == security.DEFAULT_ADMIN_PASSWORD:
        log.warning(
            "bootstrap: администраторът '%s' е създаден с НАЧАЛНА парола — "
            "UI и meshgate.cmd ще предлагат смяна",
            s.meshgate_admin_user,
        )



async def seed_profiles(pool) -> None:
    from .routes.profiles import FACTORY_PROFILES

    for name, meta in FACTORY_PROFILES.items():
        pid = await pool.fetchval(
            "INSERT INTO profiles (name, description) VALUES ($1,$2)"
            " ON CONFLICT (name) DO UPDATE SET description=$2 RETURNING id",
            name,
            meta["description"],
        )
        await pool.execute(
            "INSERT INTO profile_versions (profile_id, version, spec) VALUES ($1, 1, $2::jsonb)"
            " ON CONFLICT (profile_id, version) DO NOTHING",
            pid,
            json.dumps(meta["spec"]),
        )


# (таблица, колона-време, ключ в settings 'retention', атрибут в Settings) — QA-B13
RETENTION_TABLES = [
    ("packets", "ts", "packets_days", "retention_packets"),
    ("bridge_events", "ts", "bridge_events_days", "retention_bridge_events"),
    ("bridge_counters_1m", "minute", "bridge_counters_days", "retention_bridge_counters"),
    ("notification_log", "ts", "notification_log_days", "retention_notification_log"),
    ("gateway_channels", "last_ts", "gateway_channels_days", "retention_gateway_channels"),
    ("packet_heard_legacy", "last_ts", "packet_heard_days", "retention_packet_heard"),
    ("gw_bridge_1h", "hour", "gw_bridge_days", "retention_gw_bridge"),  # Ф3
    ("node_1h", "hour", "node_1h_days", "retention_node_1h"),  # №17
    ("net_1d", "day", "net_1d_days", "retention_net_1d"),  # №17
    ("change_marks", "ts", "change_marks_days", "retention_change_marks"),  # №12
    ("data_gaps", "to_ts", "data_gaps_days", "retention_data_gaps"),  # №18
    ("filter_counters_1m", "minute", "filter_counters_days", "retention_filter_counters"),  # Ф4
    ("automation_runs", "ts", "automation_runs_days", "retention_automation_runs"),  # Ф11
    ("zone_counters_1m", "minute", "zone_counters_days", "retention_zone_counters"),  # ФZ
    ("center_events", "ts", "center_events_days", "retention_center_events"),  # Център
    ("center_jobs", "created_at", "center_jobs_days", "retention_center_jobs"),  # Център
    ("node_attr_obs", "ts", "node_attr_obs_days", "retention_node_attr_obs"),  # Ф6
    ("outbound_log", "ts", "outbound_log_days", "retention_outbound_log"),  # Ф12
    ("net_anomalies", "last_ts", "net_anomalies_days", "retention_net_anomalies"),  # Ф7 (отворените се затварят сами след quiet_s)
]
RETENTION_BATCH = 20000


async def _retention_days(pool, key: str, default: int) -> int:
    try:
        v = await pool.fetchval("SELECT value->>$1 FROM settings WHERE key='retention'", key)
        days = int(v) if v else default
    except (ValueError, TypeError):
        days = default
    return max(days, 1)


async def _delete_older(pool, table: str, col: str, days: int) -> int:
    """Изтрива на партиди (без дълго заключване); table/col са константи по-горе."""
    total = 0
    while True:
        res = await pool.execute(
            f"DELETE FROM {table} WHERE ctid IN ("
            f" SELECT ctid FROM {table} WHERE {col} < now() - make_interval(days => $1)"
            f" LIMIT {RETENTION_BATCH})",
            days,
        )
        n = int(res.split()[-1])
        total += n
        if n < RETENTION_BATCH:
            return total


async def run_retention_once(pool) -> dict:
    from . import incident as _incident                   # №34: активен инцидент → нищо не се трие
    if await _incident.is_frozen(pool):
        return {"frozen": "incident"}
    raw_days = await _retention_days(pool, "packets_raw_days", settings().retention_packets_raw)
    events_days = await _retention_days(pool, "events_days", settings().retention_events)
    out = {}
    out["payload_raw"] = await pool.execute(
        "UPDATE packets SET payload_raw = NULL"
        " WHERE payload_raw IS NOT NULL AND ts < now() - make_interval(days => $1)",
        raw_days,
    )
    out["events"] = await _delete_older(pool, "events", "ts", events_days)
    for table, col, key, attr in RETENTION_TABLES:
        days = await _retention_days(pool, key, getattr(settings(), attr))
        out[table] = await _delete_older(pool, table, col, days)
    try:
        out["routing_executions"] = await prune_executions(pool)      # до последните N на правило, не само при промяна
    except Exception:
        log.exception("retention: routing_executions")
    out["sessions"] = await _delete_older(pool, "sessions", "expires_at", 1)
    # Ф1: packet_obs е с дялове по ден → стари дялове се DROP-ват (без DELETE),
    # нови се създават напред (днес..+7); давност: settings.retention.packet_obs_days
    obs_days = await _retention_days(pool, "packet_obs_days", settings().retention_packet_obs)
    try:
        await ensure_partitions(pool)
        out["packet_obs_dropped"] = await drop_old_partitions(pool, obs_days)
    except Exception:
        log.exception("retention: packet_obs дялове")
        out["packet_obs_dropped"] = []
    return out


async def retention_loop(pool) -> None:
    while True:
        try:
            log.info("retention: %s", await run_retention_once(pool))
        except Exception:
            log.exception("retention: грешка")
        await asyncio.sleep(RETENTION_INTERVAL_S)


async def _wait_emqx(adapter, max_s: float = 900.0) -> bool:
    """EMQX отговаря ли на REST (след рестарт на Docker api често тръгва преди него). Входът в таблото
    може да пропадне, докато EMQX стартира — хваща се и се опитва пак на 5 s."""
    t0 = time.monotonic()
    while time.monotonic() - t0 < max_s:
        try:
            r = await adapter._req("GET", "/status")
            if r.status_code == 200:
                return True
        except Exception:      # noqa: BLE001
            pass
        await asyncio.sleep(5)
    return False


async def _identity_retry(adapter, zones) -> None:
    """Идентичността (mg_user) не стана при старт — опитва пак, щом EMQX отговори (на 10 s, после на 5 мин)."""
    from .endpoints import sync as _ep_sync
    delay = 10.0
    log.info("zones: идентичността не стана при старт — чакам EMQX и опитвам пак")
    while zones.stamp_mode is None:
        await _wait_emqx(adapter)
        try:
            mode = await adapter.ensure_identity_stamp()
        except asyncio.CancelledError:
            raise
        except Exception:      # noqa: BLE001
            mode = None
        if mode is not None:
            zones.stamp_mode, zones.stamp_active = mode, True
            log.info("zones: identity stamp=True (%s) — след повторен опит", mode)
            try:
                await _ep_sync.sync_endpoints(zones.pool)
            except Exception:      # noqa: BLE001
                log.exception("endpoints: синхронизацията след идентичността пропадна")
            return
        await asyncio.sleep(delay)
        delay = min(300.0, delay * 2)


async def _reapply_local_bridges(app) -> None:
    """Етап 4: правата на личните акаунти се записват в брокера при старт (EMQX може да е нов).
    Чака EMQX да отговори — след рестарт на Docker api тръгва преди брокера."""
    try:
        await asyncio.sleep(5)
        await _wait_emqx(app.state.adapter)
        n = await local_bridges_routes.reapply_all(app)
        if n:
            log.info("локални мостове: правата на %d акаунта са записани в брокера", n)
    except asyncio.CancelledError:
        raise
    except Exception:          # noqa: BLE001
        log.exception("локални мостове: правата не можаха да се запишат при старт")



async def lifespan(app: FastAPI):
    pool = await db.connect()
    applied = await db.migrate(pool)
    if applied:
        log.info("миграции: %s", ", ".join(applied))
    await sync_builtin_roles(pool)
    await bootstrap_admin(pool)
    await seed_profiles(pool)
    install_log_masking()
    if settings().meshgate_secret_key == "dev-only-secret":
        log.warning("MESHGATE_SECRET_KEY е стойността по подразбиране — тайните на каналите "
                    "са шифровани, но с публично известен ключ; задай собствен")
    await migrate_plaintext_secrets(pool)

    adapter = EmqxAdapter()
    policy = PolicyRuntime(pool)
    await policy.load()
    policy.start()
    # ФZ: зони — матрица (същият PolicyEngine), класификатор, идентичност на публикуващия
    zones = ZoneRuntime(pool)
    await zones.load()
    zones.start()
    policy.zones = zones
    try:
        zones.stamp_mode = await adapter.ensure_identity_stamp()
    except Exception:
        log.warning("zones: идентичността на публикуващия не е настроена в EMQX", exc_info=True)
        zones.stamp_mode = None
    zones.stamp_active = zones.stamp_mode is not None
    try:
        await adapter.ensure_denied_rule()
    except Exception:
        log.warning("брокер: отказаните входове няма да се записват", exc_info=True)
    from .endpoints import sync as _ep_sync
    _ep_sync.identity_active = lambda: zones.stamp_active   # Е1: радиото зад MeshControl само с mg_user
    log.info("zones: identity stamp=%s (%s) режим=%s", zones.stamp_active, zones.stamp_mode or "—",
             settings().zones_identity)
    bridge = BridgeEngine(pool)
    bridge.policy = policy
    bridge.hold_inbound = True       # №27: входящите тръгват след като ingest е готов (release_inbound)
    await seal_existing(pool)        # старите пароли в явен вид се заключват
    await bridge.load()
    bridge.start()
    routing = RoutingEngine(pool, bridge)
    await routing.load()
    names = NameResolver(pool)
    notify = NotificationEngine(pool)
    notify.names = names
    await notify.load()
    notify.start()
    ha = HomeAssistantEngine(pool)
    ha.names = names
    await ha.load()
    ha.start()
    critical_engine = CriticalEngine(pool)
    # Ф1: общ ObsWriter за ingest и bridge engine (ухо преди кръстосания дедуп)
    await ensure_partitions(pool)
    obs = ObsWriter(pool)
    obs.on_new_gateways = lambda _g: endpoints_sync_soon(pool)   # етап 7: нов гейт „само слуша“ веднага
    obs.start()
    ingest = IngestService(pool, bridge)
    ingest.obs = obs
    ingest.policy = policy
    ingest.zones = zones
    routing.policy = policy
    bridge.obs = obs
    bridge.psk_map_fn = lambda: ingest.psk_map
    bridge.key_bag_fn = lambda: ingest.key_bag
    # кръстосано свързване: routing публикува локално през ingest клиента,
    # ingest подава всяко локално съобщение на routing engine-а
    routing.ingest = ingest
    ingest.routing = routing
    ingest.notify = notify
    _channels_set_ingest(ingest)
    ingest.names = names
    # Ф6: пасивно обогатяване на нодове + (изкл. по подразбиране) активни заявки
    enricher = NodeEnricher(pool)
    enricher.names = names
    enricher.start()
    ingest.enrich = enricher

    def _on_identity(mesh, topic, origin):   # П2: самоличност от спрян на моста пакет
        parts = topic_parts(topic)
        enricher.collect_stopped(mesh, (mesh.get("node_id") or "").lower() or None,
                                 (mesh.get("gateway_id") or parts["node"] or "").lower() or None,
                                 origin, origin)
    bridge.on_identity = _on_identity
    mapnames = MapNamesService(pool, enricher)   # П3: изключено по подразбиране
    mapnames.start()
    # Ф11: автоматизация — шина + двигател; паритет-правилата следват каналите
    automation = AutomationService(pool, names, notify)
    automation.ingest = ingest
    automation.publisher = EventPublisher()
    ingest.automation = automation
    from . import backup as _bk
    _bk.ON_FAIL = automation.on_backup_failed
    critical_engine.on_transition = automation.on_critical
    _sh_prev: dict = {}

    async def _health_checks() -> list[dict]:
        m = await selfhealth.collect(app.state, _sh_prev)
        # №5: актуален retained статус (capabilities, режим на изхода, възраст на бекъпа)
        automation.publisher.update_extra({
            **capabilities.status_fields(app.state),
            "backup_age_s": None if m["backup"]["age_s"] is None else int(m["backup"]["age_s"] // 3600 * 3600)})
        return selfhealth.evaluate(m, await security.get_setting(pool, "selfhealth", {}))
    critical_engine.health_fn = _health_checks
    # Ф7: събирач в паметта (ingest + мост) и AnalyticsEngine (60 s) → аномалии → шина/nm.event
    analytics = AnalyticsEngine(pool, names)
    analytics.collector.set_custom_ports(await security.get_setting(pool, 'ports.custom', {}))   # Е1 т.7
    ingest.analytics = analytics.collector
    bridge.analytics = analytics.collector
    # Ф9: ExtHub — живият поток за /v1/ext/ws (packet, bridge.counters, anomaly, node.enriched)
    ext_hub = ExtHub()
    clean_stream = CleanStream(automation.publisher)   # №7
    clean_stream.configure(await security.get_setting(pool, 'clean_stream', {}))
    ingest.clean = clean_stream
    _crit_prev = critical_engine.on_transition
    critical_engine.on_transition = lambda o, r: (_crit_prev(o, r), _ext_critical(ext_hub, o, r))   # №16
    security.AUDIT_LISTENERS.append(lambda *a: _ext_on_audit(ext_hub, names, *a))
    app.state.clean_stream = clean_stream
    ingest.ext = ext_hub
    bridge.ext = ext_hub
    enricher.on_enriched = lambda changed: _ext_node_enriched(ext_hub, names, changed)

    def _on_anomaly(opened, resolved):
        automation.on_anomaly(opened, resolved)
        _ext_anomalies(ext_hub, opened, resolved)

    analytics.on_transition = _on_anomaly
    analytics.start()
    scores = gw_analytics.ScoreRunner(pool, policy)   # №10: оценки на гейтове/мостове — почасово
    scores.start()
    quarantine = QuarantineManager(pool, zones)   # №9: карантина за нови гейтове
    quarantine.start()
    advisor = Advisor(pool, names)   # №11: авто-предложения (само предлагат)
    advisor.adapter = adapter        # етап 4: свързани ли са локалните мостове
    advisor.start()
    ingest.ha = ha
    ha.ingest = ingest

    await ingest.load_psk_map()  # Т36 срез 2: PSK ключовете от settings
    from .ingest.reread import Rereader
    ingest.reread = app.state.reread = Rereader(pool, ingest, enricher, names)   # старите заключени пакети с новите ключове
    app.state.pool = pool
    app.state.adapter = adapter
    app.state.bridge = bridge
    app.state.ingest = ingest
    app.state.obs = obs
    app.state.enricher = enricher
    app.state.mapnames = mapnames
    app.state.policy = policy
    analytics.policy = policy   # Е1 т.3: авто-филтърът за шумен възел се зарежда веднага
    app.state.zones = zones
    app.state.routing = routing
    app.state.notify = notify
    from .tgbot import TelegramInbound
    tgbot = TelegramInbound(app)
    app.state.tgbot = tgbot
    tg_task = asyncio.create_task(tgbot.run(), name="tgbot")
    app.state.names = names
    app.state.ha = ha
    ha.bridge = bridge   # №21: обекти на Гейта
    app.state.critical = critical_engine
    app.state.analytics = analytics
    app.state.measure_on_anomaly = _on_anomaly
    app.state.scores = scores
    app.state.quarantine = quarantine
    app.state.advisor = advisor
    app.state.automation = automation
    app.state.ext_hub = ext_hub
    await automation.sync_parity()
    await automation.start()
    # N&M Control Center (ADR-012): регистър, времева линия, проби, заявки
    center = CenterService(pool, app.state)
    app.state.center = center
    await center.start()

    tasks = [
        asyncio.create_task(ingest.run(), name="ingest"),
        asyncio.create_task(retention_loop(pool), name="retention"),
        asyncio.create_task(rollup_loop(pool), name="gw-rollup"),
        asyncio.create_task(endpoints_sync_loop(pool), name="endpoints-sync"),   # етап 1: точки на връзка
        asyncio.create_task(_reapply_local_bridges(app), name="local-bridges-acl"),   # етап 4
        *([asyncio.create_task(_identity_retry(adapter, zones), name="identity-retry")]
          if zones.stamp_mode is None else []),
        asyncio.create_task(measure_loop({"pool": pool, "names": names, "on_anomaly": _on_anomaly}), name="measure"),   # измервателен уред
        asyncio.create_task(gap_loop(pool, ingest), name="data-gaps"),   # №18
        asyncio.create_task(backup_loop(pool), name="backup"),
        asyncio.create_task(rescue_serve(pool), name="rescue"),   # спасителен вход, само на самия компютър
    ]
    try:
        await asyncio.wait_for(ingest.subscribed.wait(), timeout=10)
    except asyncio.TimeoutError:
        pass
    await bridge.release_inbound()
    ingest.reread.kick()
    log.info("MeshGate API стартиран")
    critical_engine.start()          # №13: след като всичко, което проверява (pool, ingest, on_transition), е закачено
    try:
        yield
    finally:
        await routing.release_held()          # преди приемникът да спре: „local“ минава през неговата връзка
        for t in tasks:
            t.cancel()
        await critical_engine.stop()
        await app.state.reread.stop()
        await analytics.stop()
        await scores.stop()
        await quarantine.stop()
        await advisor.stop()
        await center.stop()
        await automation.stop()
        tg_task.cancel()
        await tgbot.stop()
        await notify.stop()
        await ha.stop()
        await routing.stop()
        await zones.stop()
        await policy.stop()
        await bridge.stop()
        await mapnames.stop()
        await enricher.stop()
        await obs.stop()  # последно изпразване на ушите
        await names.stop()
        await adapter.close()
        await pool.close()


fastjson.install()
# описанието на API не е за невлезли: /openapi.json и /docs са махнати; за влязъл — /v1/system/openapi.json,
# договорът за външните програми остава на /v1/ext/openapi.json
app = FastAPI(title="MeshGate API", version=VERSION, lifespan=lifespan, openapi_url=None, docs_url=None,
              redoc_url=None, default_response_class=fastjson.FastJSON)
app.state.readcache = ReadCache()

# пулс/facets отговорите са повторяем JSON с hundreds обекти — gzip ги
# сваля ~10x (полинга на всеки 60s става безшумен)
from fastapi.middleware.gzip import GZipMiddleware  # noqa: E402

app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=4)   # 9 пести ~5 % размер за ~4 пъти процесор
from .ext.cors import ExtCorsMiddleware  # noqa: E402

from .reqctx import RequestContextMiddleware  # noqa: E402

app.add_middleware(RequestContextMiddleware)
app.add_middleware(ExtCorsMiddleware)   # Ф9: CORS allowlist само за /v1/ext/* (най-външен → отговаря на preflight)

app.include_router(auth.router)
app.include_router(incident_routes.router)
app.include_router(capacity_routes.router)
app.include_router(system.router)
app.include_router(broker.router)
app.include_router(users.router)
app.include_router(admin_routes.router)
app.include_router(admin_audit_routes.router)
app.include_router(devices.router)
app.include_router(packets.router)
app.include_router(bridges.router)
app.include_router(routing.router)
app.include_router(notifications.router)
app.include_router(notifications.channels_router)
app.include_router(automation_routes.router)
app.include_router(hooks_routes.router)
app.include_router(critical.router)
app.include_router(dashboard.router)
app.include_router(gateways.router)
app.include_router(filters.router)
app.include_router(zones_routes.router)
app.include_router(endpoints_routes.router)
app.include_router(zone_levels_routes.router)   # етап 3: фабрични филтри по ниво
app.include_router(core_filters_routes.router)  # етап 5: филтър в ядрото
app.include_router(learning_routes.router)  # етап 7: опознаване и профили навън
app.include_router(model_view_routes.router)  # етап 8: пръстени и потоци
app.include_router(local_bridges_routes.router)   # етап 4: локален мост — личен акаунт и права
app.include_router(timeline.router)
app.include_router(meta.router)
app.include_router(nodes.router)
app.include_router(profiles.router)
app.include_router(audit.router)
app.include_router(integration.router)
app.include_router(ext_routes.router)
app.include_router(clean_routes.router)
app.include_router(wizards_routes.router)
app.include_router(ha.router)
app.include_router(n8n.router)
app.include_router(grafana.router)
app.include_router(enrichment.router)
app.include_router(analytics_routes.router)
app.include_router(measure_routes.router)
app.include_router(monitoring_routes.router)
app.include_router(advisor_routes.router)
app.include_router(history_routes.router)
app.include_router(metrics_routes.router)
app.include_router(integr_overview.router)
app.include_router(netadmin_routes.router)
app.include_router(setup_routes.router)
app.include_router(center_routes.router)
app.include_router(center_routes.deployer_router)


@app.exception_handler(HTTPException)
async def http_exc_handler(request: Request, exc: HTTPException):
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": {"code": str(exc.detail).split(":", 1)[0], "message": str(exc.detail)}},
    )


@app.exception_handler(RequestValidationError)
async def validation_exc_handler(request: Request, exc: RequestValidationError):
    # exc.errors() носи суровите входни стойности — NaN/Infinity чупят
    # JSON сериализацията (json.dumps allow_nan=False) и превръщат 422 в 500;
    # режем ги до низ + изключваме не-JSON частите от ctx
    def _safe(v):
        if isinstance(v, float) and (v != v or v in (float("inf"), float("-inf"))):
            return str(v)
        if isinstance(v, (bytes, bytearray)):
            return v.decode("utf-8", "replace")[:200]
        if isinstance(v, dict):
            return {k: _safe(x) for k, x in v.items()}
        if isinstance(v, list):
            return [_safe(x) for x in v]
        return v

    details = [
        {k: _safe(v) for k, v in e.items() if k != "ctx"} for e in exc.errors()
    ]
    return JSONResponse(
        status_code=422,
        content={
            "error": {
                "code": "validation_failed",
                "message": validation_text(exc.errors()),
                "details": details,
            }
        },
    )


@app.exception_handler(BrokerUnavailable)
async def broker_down_handler(request: Request, exc: Exception):
    """EMQX не отговаря (рестарт, обновяване): ясен 503, а не „вътрешна грешка“ — на всеки маршрут."""
    return JSONResponse(status_code=503, content={"error": {"code": "broker_unavailable",
                                                            "message": "брокерът не отговаря в момента"}})


@app.exception_handler(asyncpg.exceptions.DataError)
async def db_data_error_handler(request: Request, exc: Exception):
    """Лош идентификатор в пътя (не е UUID) стигна до заявка с типизиран параметър — това е грешка на клиента (404), не вътрешна."""
    if "invalid UUID" in str(exc):
        return JSONResponse(status_code=404, content={"error": {"code": "not_found", "message": "не е намерено (невалиден идентификатор)"}})
    log.exception("необработена грешка в данните")
    return JSONResponse(status_code=500, content={"error": {"code": "internal_error", "message": "вътрешна грешка"}})


@app.exception_handler(Exception)
async def unhandled_exc_handler(request: Request, exc: Exception):
    log.exception("необработена грешка")
    return JSONResponse(
        status_code=500,
        content={"error": {"code": "internal_error", "message": "вътрешна грешка"}},
    )
