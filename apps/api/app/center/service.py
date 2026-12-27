"""CenterService (ADR-012): живата част на N&M Control Center в API процеса.

  • собствен MQTT клиент (`meshgate-center`): `nm/+/+/status` → center_services,
    `nm/+/+/events/#` (nm.event.v1) → center_events (партиди, ON CONFLICT по id)
    и към автоматизацията (тригер `nm.event`);
  • проби на всеки CENTER_PROBE_S: MeshGate (самият той), n8n, свързаните външни
    инстанции (URL + токен);
  • метене на заявките (queued без deployer → manual, зависнали running → failed);
  • MeshGate обявява здравето си в retained статуса (EventPublisher.set_health).

Нищо тук не пипа Docker — заявките ги изпълнява center-deployer (профил `center`)."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections import deque

import asyncpg
import httpx

from ..automation.events import meshgate_self_links, safe_instance
from ..config import settings
from . import control as NC
from . import jobs as J
from .registry import CATALOG_BY_KEY, parse_event, parse_status

log = logging.getLogger("meshgate.center")

EVENT_FLUSH_S = 1.0
EVENT_QUEUE_MAX = 5000
SEEN_IDS_MAX = 4096
DEPLOYER_ALIVE_S = 20.0
MANAGED = ("meshgate", "n8n")


async def probe_http(base: str, path: str, token: str | None = None,
                     timeout: float = 3.0, client: httpx.AsyncClient | None = None) -> dict:
    """GET base+path → {status: online|degraded|offline, health, version, reason}.
    200 + JSON {"status"/"health": "degraded"} → degraded; иначе 200 → online."""
    url = base.rstrip("/") + path
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    own = client is None
    c = client or httpx.AsyncClient(timeout=httpx.Timeout(timeout))
    try:
        r = await c.get(url, headers=headers)
    except (httpx.HTTPError, UnicodeEncodeError, ValueError) as exc:
        return {"status": "offline", "health": "down", "version": None,
                "reason": f"недостъпен ({type(exc).__name__})"}
    finally:
        if own:
            await c.aclose()
    if r.status_code in (401, 403):
        return {"status": "offline", "health": "down", "version": None,
                "reason": f"отказан достъп (HTTP {r.status_code}) — провери токена"}
    if r.status_code != 200:
        return {"status": "offline", "health": "down", "version": None, "reason": f"HTTP {r.status_code}"}
    version, health = None, "ok"
    try:
        d = r.json()
        d = d.get("data", d) if isinstance(d, dict) else {}
        if isinstance(d, dict):
            v = d.get("version") or d.get("versionCli")
            version = str(v)[:64] if v else None
            h = str(d.get("status") or d.get("health") or "ok").lower()
            if h in ("degraded", "warn", "warning"):
                health = "degraded"
            elif h in ("down", "error", "fail"):
                health = "down"
    except ValueError:
        pass
    st = {"ok": "online", "degraded": "degraded", "down": "offline"}[health]
    return {"status": st, "health": health, "version": version,
            "reason": None if health == "ok" else f"обявява „{health}“"}


class CenterService:
    def __init__(self, pool, app_state=None):
        self.pool = pool
        self.state = app_state            # app.state (ingest, automation, publisher)
        self.instance = safe_instance(settings().meshgate_instance)
        self.q: deque = deque()
        self.dropped = 0
        self.received = {"status": 0, "events": 0, "bad": 0}
        self.connected = False
        self._tasks: list[asyncio.Task] = []
        self._stop = asyncio.Event()
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(3.0))
        self._seen_ids: dict[str, None] = {}   # последните id-та (дедуп преди БД и автоматизацията)
        self.duplicates = 0
        self.deployer_seen = 0.0          # monotonic на последния heartbeat
        self.deployer_info: dict = {}

    # ------------------------------------------------------------------ жизнен цикъл

    async def start(self) -> None:
        await self.seed()
        self._tasks = [asyncio.create_task(self._mqtt_loop(), name="center-mqtt"),
                       asyncio.create_task(self._flush_loop(), name="center-flush"),
                       asyncio.create_task(self._probe_loop(), name="center-probe")]

    async def stop(self) -> None:
        self._stop.set()
        for t in self._tasks:
            t.cancel()
        for t in self._tasks:
            try:
                await t
            except (asyncio.CancelledError, Exception):
                pass
        try:
            await self.flush()
        except Exception:
            pass
        await self._client.aclose()

    async def seed(self) -> None:
        """MeshGate (самият той) и n8n винаги имат ред; адресите от .env стават
        „свързани“ инстанции (без токен), ако още ги няма."""
        s = settings()
        links = meshgate_self_links(s.meshgate_public_url)
        await self.pool.execute(
            "INSERT INTO center_services (product, instance, ui_url, api_url, status, health, deploy_mode, source,"
            " last_seen) VALUES ('meshgate', $1, $2, $3, 'online', 'ok', 'managed', 'static', now())"
            " ON CONFLICT (product, instance) DO UPDATE SET ui_url=$2, api_url=$3, deploy_mode='managed',"
            " updated_at=now()", self.instance, links["ui_url"], links["api_url"])
        await self.pool.execute(
            "INSERT INTO center_services (product, instance, ui_url, status, deploy_mode, source, reason)"
            " VALUES ('n8n', 'main', '/n8n/', 'unknown', 'managed', 'probe', 'още не е проверен')"
            " ON CONFLICT (product, instance) DO NOTHING")
        for product, url in (("meshcontrol", s.center_meshcontrol_url), ("netsight", s.center_netsight_url)):
            if url and url.startswith(("http://", "https://")):
                await self.pool.execute(
                    "INSERT INTO center_services (product, instance, ui_url, api_url, status, deploy_mode, source,"
                    " reason) VALUES ($1, 'main', $2, $2, 'unknown', 'external', 'connect', 'от .env')"
                    " ON CONFLICT (product, instance) DO NOTHING", product, url.rstrip("/") + "/")

    # ------------------------------------------------------------------ MQTT

    async def _mqtt_loop(self) -> None:
        import aiomqtt

        from ..mqtt_sub import subscribe as subscribe_checked
        s = settings()
        backoff = 1.0
        while not self._stop.is_set():
            try:
                async with aiomqtt.Client(hostname=s.emqx_host, port=1883, username=s.emqx_ingest_user,
                                          password=s.emqx_ingest_password, identifier="meshgate-center",
                                          protocol=aiomqtt.ProtocolVersion.V5) as c:
                    await subscribe_checked(c, "nm/+/+/status", qos=1)
                    await subscribe_checked(c, "nm/+/+/events/#", qos=0)
                    self.connected = True
                    backoff = 1.0
                    async for m in c.messages:
                        try:
                            await self.handle(str(m.topic), bytes(m.payload), _origin(m))
                        except Exception:
                            log.exception("center: съобщение %s", m.topic)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.connected = False
                log.warning("center: MQTT клиентът падна (%s), нов опит след %.0fs", exc, backoff)
                try:
                    await asyncio.wait_for(self._stop.wait(), timeout=backoff)
                except asyncio.TimeoutError:
                    pass
                backoff = min(backoff * 2, 30.0)
        self.connected = False

    async def handle(self, topic: str, payload: bytes, origin: str = "") -> None:
        if topic.endswith("/status"):
            st = parse_status(topic, payload)
            if st is None:
                self.received["bad"] += 1
                return
            self.received["status"] += 1
            await self.apply_status(st)
            return
        ev = parse_event(topic, payload)
        if ev is None:
            self.received["bad"] += 1
            return
        self.received["events"] += 1
        # QoS 1 / повторно публикуване: едно и също id само веднъж (БД е идемпотентна,
        # но правилата не бива да се задействат два пъти)
        if ev["id"] in self._seen_ids:
            self.duplicates += 1
            return
        self._seen_ids[ev["id"]] = None
        if len(self._seen_ids) > SEEN_IDS_MAX:
            self._seen_ids.pop(next(iter(self._seen_ids)))
        if len(self.q) >= EVENT_QUEUE_MAX:
            self.q.popleft()
            self.dropped += 1
        self.q.append(ev)
        # действие на правило (mqtt.publish в nm/…) не задейства пак правила —
        # иначе правило „при nm.event → публикувай nm event“ се зацикля
        if origin.startswith("automation:") and origin != "automation:events":
            return
        auto = getattr(self.state, "automation", None) if self.state is not None else None
        if auto is not None:
            auto.on_nm_event(ev)

    async def apply_status(self, st: dict) -> None:
        if st["state"] == "removed":
            # изчистен retained статус: забравяме само чисто MQTT-открити записи
            await self.pool.execute(
                "DELETE FROM center_services WHERE product=$1 AND instance=$2 AND source='mqtt'",
                st["product"], st["instance"])
            return
        status = st["state"]
        if status == "online" and st.get("health") == "degraded":
            status = "degraded"
        reason = st.get("reason") or ("LWT/обявен офлайн" if status == "offline" else None)
        mode = "managed" if st["product"] in MANAGED else "external"
        await self.pool.execute(
            "INSERT INTO center_services (product, instance, version, ui_url, api_url, status, health, reason,"
            " last_seen, deploy_mode, source, meta)"
            " VALUES ($1,$2,$3,$4,$5,$6,$7,$8, CASE WHEN $6 <> 'offline' THEN now() END, $9, 'mqtt',"
            "         jsonb_build_object('mqtt', true))"
            " ON CONFLICT (product, instance) DO UPDATE SET"
            "  version = COALESCE(EXCLUDED.version, center_services.version),"
            "  ui_url = COALESCE(EXCLUDED.ui_url, center_services.ui_url),"
            "  api_url = COALESCE(EXCLUDED.api_url, center_services.api_url),"
            "  status = EXCLUDED.status, health = EXCLUDED.health, reason = EXCLUDED.reason,"
            "  last_seen = CASE WHEN EXCLUDED.status <> 'offline' THEN now() ELSE center_services.last_seen END,"
            "  meta = center_services.meta || jsonb_build_object('mqtt', true),"
            "  updated_at = now()",
            st["product"], st["instance"], st.get("version"), st.get("ui_url"), st.get("api_url"),
            status, st.get("health"), reason, mode)

    # ------------------------------------------------------------------ събития

    async def _flush_loop(self) -> None:
        while not self._stop.is_set():
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=EVENT_FLUSH_S)
            except asyncio.TimeoutError:
                pass
            try:
                await self.flush()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("center: запис на събития")

    async def flush(self) -> int:
        if not self.q:
            return 0
        batch = []
        while self.q and len(batch) < 1000:
            batch.append(self.q.popleft())
        sql = (
            "INSERT INTO center_events (id, ts, product, instance, kind, severity, title, subject, data, links,"
            " topic) VALUES ($1::uuid,$2,$3,$4,$5,$6,$7,$8::jsonb,$9::jsonb,$10::jsonb,$11)"
            " ON CONFLICT (id) DO NOTHING")
        rows = [(e["id"], e["ts"], e["product"], e["instance"], e["kind"], e["severity"], e["title"],
              json.dumps(e["subject"]) if e["subject"] is not None else None,
              json.dumps(e["data"], ensure_ascii=False),
              json.dumps(e["links"]) if e["links"] is not None else None, e["topic"]) for e in batch]
        try:
            await self.pool.executemany(sql, rows)
            return len(rows)
        except asyncpg.DataError as exc:
            log.warning("center: негодно събитие в партидата (%s) — записвам ред по ред", exc)
        except BaseException:                       # базата я няма за малко → събитията остават за следващия път
            self.q.extendleft(reversed(batch))
            raise
        saved = 0
        for i, r in enumerate(rows):
            try:
                await self.pool.execute(sql, *r)
                saved += 1
            except asyncpg.DataError as exc:
                log.warning("center: пропуснато събитие от %s: %s", r[-1], exc)
            except BaseException:                   # базата падна или отмяна → останалите чакат следващия път
                self.q.extendleft(reversed(batch[i:]))
                raise
        return saved

    # ------------------------------------------------------------------ проби

    async def _probe_loop(self) -> None:
        while not self._stop.is_set():
            try:
                await self.probe_once()
                await self.sweep_jobs()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("center: проби")
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=max(settings().center_probe_s, 2.0))
            except asyncio.TimeoutError:
                pass

    async def _set_probe(self, sid, r: dict) -> None:
        await self.pool.execute(
            "UPDATE center_services SET status=$2, health=$3, reason=$4,"
            " version=COALESCE($5, version),"
            " last_seen = CASE WHEN $2 <> 'offline' THEN now() ELSE last_seen END,"
            " meta = meta || jsonb_build_object('probed_at', now()::text), updated_at=now() WHERE id=$1",
            sid, r["status"], r["health"], r["reason"], r.get("version"))

    async def probe_control(self, r) -> None:
        """Свързаният N&M Control: пак се търси на записания адрес. В reason отива кодът, текстът е в интерфейса."""
        meta = json.loads(r["meta"]) if isinstance(r["meta"], str) else (r["meta"] or {})
        try:
            a = NC.Address(str(meta["host"]), int(meta["port"]), bool(meta.get("tls")))
            f = await NC.find(a, bool(meta.get("any_cert")))
        except Exception as exc:            # една развалена настройка не бива да спре останалите проби
            log.warning("center: N&M Control: %s", exc)
            f = {"ok": False, "code": "unreachable"}
        await self._set_probe(r["id"], {"status": "online" if f["ok"] else "offline", "health": "ok" if f["ok"] else "down",
                                        "reason": None if f["ok"] else f["code"]})

    async def probe_once(self) -> None:
        from ..channels.secrets import SecretError, decrypt
        # 1) самият MeshGate
        ingest = getattr(self.state, "ingest", None) if self.state is not None else None
        healthy = bool(getattr(ingest, "healthy", True))
        health, reason = ("ok", None) if healthy else ("degraded", "приемникът не е свързан с брокера")
        await self.pool.execute(
            "UPDATE center_services SET status=$2, health=$3, reason=$4, last_seen=now(), updated_at=now()"
            " WHERE product='meshgate' AND instance=$1",
            self.instance, "online" if healthy else "degraded", health, reason)
        auto = getattr(self.state, "automation", None) if self.state is not None else None
        pub = getattr(auto, "publisher", None)
        if pub is not None and hasattr(pub, "set_health"):
            pub.set_health(health, reason)
        # 2) n8n (вграден, профил n8n)
        from ..routes.n8n import _probe as n8n_probe
        reachable, version = await n8n_probe(settings().n8n_internal_url.rstrip("/"))
        await self.pool.execute(
            "UPDATE center_services SET status=$1, health=$2, reason=$3, version=COALESCE($4, version),"
            " last_seen = CASE WHEN $1 = 'online' THEN now() ELSE last_seen END, updated_at=now()"
            " WHERE product='n8n' AND instance='main' AND source <> 'mqtt'",
            "online" if reachable else "offline", "ok" if reachable else "down",
            None if reachable else "не отговаря (профилът n8n не е пуснат?)", version)
        # 3) свързаните външни инстанции
        rows = await self.pool.fetch(
            "SELECT id, product, api_url, ui_url, token_enc, meta FROM center_services WHERE source='connect'")
        for r in rows:
            if r["product"] == NC.PRODUCT:
                await self.probe_control(r)
                continue
            base = r["api_url"] or r["ui_url"]
            if not base or not base.startswith(("http://", "https://")):
                continue
            prod = CATALOG_BY_KEY.get(r["product"])
            try:
                token = decrypt(r["token_enc"]).get("token") if r["token_enc"] else None
            except SecretError:
                await self._set_probe(r["id"], {"status": "offline", "health": "down", "version": None,
                                                "reason": "токенът не се разшифрова — свържи отново"})
                continue
            res = await probe_http(_api_base(base), prod.health_path if prod else "/api/health", token,
                                   client=self._client)
            await self._set_probe(r["id"], res)

    # ------------------------------------------------------------------ заявки

    def deployer_alive(self) -> bool:
        return self.deployer_seen > 0 and time.monotonic() - self.deployer_seen < DEPLOYER_ALIVE_S

    async def sweep_jobs(self) -> None:
        """queued без вземане → manual (с точната команда); running твърде дълго → failed."""
        for r in await self.pool.fetch(
                "SELECT id, product, action FROM center_jobs WHERE state='queued'"
                " AND created_at < now() - make_interval(secs => $1)", float(J.QUEUED_TIMEOUT_S)):
            await self.pool.execute(
                "UPDATE center_jobs SET state=$2, manual_cmd=$3, finished_at=now(),"
                " error='deployer-ът не взе заявката навреме' WHERE id=$1 AND state='queued'",
                r["id"], J.transition("queued", "timeout"), J.manual_command(r["product"], r["action"]))
        await self.pool.execute(
            "UPDATE center_jobs SET state=$2, finished_at=now(), error='таймаут на изпълнението'"
            " WHERE state='running' AND started_at < now() - make_interval(secs => $1)",
            float(J.RUNNING_TIMEOUT_S), J.transition("running", "timeout"))

    def stats(self) -> dict:
        return {"connected": self.connected, "received": dict(self.received), "queued": len(self.q),
                "dropped": self.dropped, "duplicates": self.duplicates, "deployer_alive": self.deployer_alive(),
                "deployer": self.deployer_info}


def _origin(m) -> str:
    props = getattr(m, "properties", None)
    for k, v in getattr(props, "UserProperty", None) or []:
        if k == "mg_origin":
            return str(v)
    return ""


def _api_base(url: str) -> str:
    """api_url може да е .../api — пробата добавя /api/health сама; режем крайното /api."""
    u = url.rstrip("/")
    return u[:-4] if u.endswith("/api") else u
