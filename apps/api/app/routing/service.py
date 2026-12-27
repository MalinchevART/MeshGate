"""Routing service: зарежда правилата, доставя изходите до локалния брокер
или до bridge, пише журнал (routing_executions) и броячи (routing_stats).

Доставката почита error_policy на правилото (R2): retry с backoff при
провал, halt прескача следващите дестинации, а при изчерпани retry-та
съобщението отива в dead-letter тема deadletter/<правило> (retain) —
откъдето може да се изпрати повторно (POST /v1/routing/deadletter/resend)."""

import asyncio
import base64
import hashlib
import json
from typing import Any
import logging
import re
import time
from urllib.parse import urlsplit

import asyncpg
import httpx

from ..bridge.engine import BridgeEngine
from ..security import raise_for_status_safe
from .engine import Output, Trace, evaluate
from .model import ErrorPolicy, RuleDefinition

log = logging.getLogger("meshgate.routing")

EXEC_KEEP_PER_RULE = 200
DEAD_LETTER_PREFIX = "deadletter/"
HOLD_MAX_S = 900.0      # задържана доставка излиза сама най-късно след 15 минути
HOLD_TICK_S = 15.0
HOLD_CAP = 1000
HOLD_TRIES = 3


def url_hash(url: str) -> str:
    return hashlib.sha256(url.encode("utf-8")).hexdigest()[:16]


def safe_url(url: str) -> str:
    """Адрес без пътя и параметрите — в тях често има токен, а мъртвата буква се чете от всеки с достъп до пакетите."""
    p = urlsplit(url)
    return f"{p.scheme}://{p.hostname or ''}{f':{p.port}' if p.port else ''}/…"


async def prune_executions(pool) -> int:
    """Журналът пази последните EXEC_KEEP_PER_RULE записи на правило."""
    r = await pool.execute(
        "DELETE FROM routing_executions e WHERE e.id IN ("
        "  SELECT id FROM ("
        "    SELECT id, row_number() OVER (PARTITION BY rule_id ORDER BY ts DESC)"
        "    AS rn FROM routing_executions"
        "  ) ranked WHERE ranked.rn > $1"
        ")",
        EXEC_KEEP_PER_RULE,
    )
    return int(r.split()[-1])
MAX_BACKOFF_S = 60.0
HTTP_TIMEOUT_S = 10.0
# backpressure (R2): най-много толкова едновременни доставки — бавен HTTP
# endpoint не може да задръсти ingestion-а; при изчерпани слотове доставката
# се отказва честно (дедуп/рetry/мъртва буква по политиката на правилото)
DELIVERY_CONCURRENCY = 16
DELIVERY_SLOT_WAIT_S = 1.0
PRIORITY_SLOT_WAIT_S = DELIVERY_SLOT_WAIT_S * 6


def classify_priority(node_priority: str | None, payload_doc: Any) -> str:
    """Т25: клас на пакета — приоритетът на източника; 'auto' се извежда
    от съдържанието (severity=critical → urgent), иначе normal."""
    p = node_priority or "normal"
    if p != "auto":
        return p
    sev = None
    if isinstance(payload_doc, dict):
        sev = payload_doc.get("severity")
        if sev is None and isinstance(payload_doc.get("decoded"), dict):
            sev = payload_doc["decoded"].get("severity")
    return "urgent" if sev == "critical" else "normal"


def should_hold_back(prio: str, node: str | None, hold_map: dict[str, bool]) -> bool:
    """Т26: задръж ли се доставка — само normal на възел с hold_back
    (urgent/critical изминават през приоритетната лента винаги)."""
    return prio == "normal" and bool(node) and bool(hold_map.get(node.lower()))


from ..policy.downlink import mesh_topic  # noqa: E402


class RoutingEngine:
    def __init__(self, pool: asyncpg.Pool, bridge: BridgeEngine):
        self.pool = pool
        self.bridge = bridge
        self.ingest = None  # свързва се в main.py (ingest има клиента към брокера)
        self.policy = None  # Ф4: PolicyRuntime — downlink firewall при доставка
        self.egress_denied = 0
        self._egress_logged: dict[str, float] = {}
        self.rules: list[RuleDefinition] = []
        self._db_ids: dict[str, str] = {}  # име на правило -> uuid (за trace)
        # HTTP дестинации (R2): POST с retry/dead-letter като mqtt доставки
        self.http = httpx.AsyncClient(timeout=HTTP_TIMEOUT_S)
        self._slots = asyncio.Semaphore(DELIVERY_CONCURRENCY)
        # Т25: приоритетна лента — urgent/critical минават през отделни 4
        # слота с по-дълго изчакване, за да изпреварват при backpressure
        self._priority_slots = asyncio.Semaphore(4)
        self._node_priority: dict[str, str] = {}
        self._node_hold_back: dict[str, bool] = {}
        self.backpressured = 0  # брой отказани доставки от претоварване
        # Т26: hold-back — задържани normal доставки (изчакват SNR прозорец);
        # urgent/critical НИКОГА не се задържат
        # (rule_id, output, задържано в, опити); пуска се само след HOLD_MAX_S или при препълване
        self.held_back: list[tuple[str, "Output", float, int]] = []
        self._hold_task: asyncio.Task | None = None
        self._hold_lock = asyncio.Lock()
        self.hold_back_total = 0

    async def stop(self) -> None:
        await self.release_held()
        await self.http.aclose()

    async def release_held(self, timeout_s: float = 4.0) -> None:
        """При спиране: задържаното тръгва, докато връзката с брокера още е жива (docker stop чака 10 s)."""
        if self._hold_task is not None:
            self._hold_task.cancel()
            await asyncio.gather(self._hold_task, return_exceptions=True)
            self._hold_task = None
        if not self.held_back:
            return
        try:
            async with asyncio.timeout(timeout_s):
                await self.flush_held()
        except TimeoutError:
            pass
        except Exception:                         # спирането на останалите услуги не бива да зависи от това
            log.exception("routing: задържаните при спиране")
        if self.held_back:
            log.warning("routing: %d задържани доставки не успяха да излязат преди спирането", len(self.held_back))
            self.held_back.clear()

    def _hold(self, rule_id: str, out: "Output", tries: int = 0) -> None:
        self.held_back.append((rule_id, out, time.monotonic(), tries))
        if self._hold_task is None or self._hold_task.done():
            self._hold_task = asyncio.create_task(self._hold_loop(), name="routing-hold")

    async def _hold_loop(self) -> None:
        while self.held_back:
            await asyncio.sleep(HOLD_TICK_S)
            try:
                await self.flush_held(older_than_s=HOLD_MAX_S)
            except Exception:
                log.exception("routing: пускане на задържаните")

    async def flush_held(self, older_than_s: float = 0.0) -> dict:
        """Пуска задържаните над older_than_s (0 = всички) и излишъка над HOLD_CAP.
        Неуспелите се връщат на опашката до HOLD_TRIES опита."""
        async with self._hold_lock:
            now, over = time.monotonic(), max(0, len(self.held_back) - HOLD_CAP)
            take = [h for i, h in enumerate(self.held_back) if i < over or now - h[2] >= older_than_s]
            delivered, errors = 0, []
            done: set[int] = set()
            again: list = []
            try:
                for h in take:
                    rule_id, out, _ts, tries = h
                    try:
                        ok, err = await self._deliver(rule_id, out)
                    except Exception as exc:      # една лоша доставка не запушва останалите
                        ok, err = False, str(exc) or type(exc).__name__
                    done.add(id(h))
                    if ok:
                        delivered += 1
                        continue
                    errors.append(err or "грешка")
                    if tries + 1 < HOLD_TRIES:
                        again.append((rule_id, out, now, tries + 1))
                    else:
                        log.warning("routing: задържана доставка отпадна след %d опита: %s", HOLD_TRIES, err)
            finally:                    # прекъсване по средата: неопитаните остават на опашката
                self.held_back[:] = [h for h in self.held_back if id(h) not in done] + again
        return {"flushed": len(take), "delivered": delivered, "errors": errors}

    async def load(self) -> None:
        prio_rows = await self.pool.fetch(
            "SELECT external_id, routing_priority FROM devices"
            " WHERE routing_priority <> 'normal'")
        self._node_priority = {
            r["external_id"].lower(): r["routing_priority"] for r in prio_rows
        }
        hb_rows = await self.pool.fetch(
            "SELECT external_id FROM devices WHERE hold_back = true")
        self._node_hold_back = {r["external_id"].lower(): True for r in hb_rows}
        rows = await self.pool.fetch(
            "SELECT id, definition FROM routing_rules WHERE enabled = true"
        )
        rules: list[RuleDefinition] = []
        ids: dict[str, str] = {}
        for r in rows:
            try:
                d = RuleDefinition(**json.loads(r["definition"]))
                # колоната enabled е единствената истина — вграденото поле в
                # definition е само начално състояние от wizard-а
                d.enabled = True
                rules.append(d)
                ids[d.name] = str(r["id"])
            except Exception:
                log.exception("routing: невалидно правило %s — пропускаме го", r["id"])
        self.rules = rules
        self._db_ids = ids
        await prune_executions(self.pool)
        log.info("routing: заредени %d активни правила", len(self.rules))

    async def reload(self) -> None:
        await self.load()

    # --- входна точка от ingestion ---

    async def handle_local(
        self, topic: str, payload: bytes, payload_doc, origin: str, attrib=None
    ) -> None:
        if not self.rules:
            return
        started = time.monotonic()
        traces = evaluate(
            self.rules, topic, payload, payload_doc, origin, self._db_ids, attrib
        )
        # ФZ: зоната на източника върху всеки изход (проверката е при доставка)
        src_zone = getattr(attrib, "src_zone", None) or self._fallback_zone(topic, origin)
        for t in traces:
            for out in t.outputs:
                out.src_zone = src_zone
        for t in traces:
            duration_ms = int((time.monotonic() - started) * 1000)
            delivered = failed = 0
            ep: ErrorPolicy = t.error_policy or ErrorPolicy()
            if t.decision == "match_forward":
                # Т25: клас на пакета — приоритетът на ИЗТОЧНИКА (auto → по
                # severity от payload-а); класът влиза в trace (audit)
                node = next((tok for tok in t.input_topic.split('/')
                             if tok.startswith('!')), None)
                prio = classify_priority(
                    self._node_priority.get(node.lower()) if node else None,
                    payload_doc)
                if prio != "normal":
                    t.steps.append({"step": f"клас: {prio} (приоритетна лента)"})
                # Т26: hold-back — нормалните доставки на възел с hold_back
                # се задържат (urgent/critical минават винаги). БЕЗ
                # traces.append тук — append вътре в for t in traces: го
                # посещава наново → безкраен цикъл (П3: 6520 журнальни реда
                # от ЕДИН пакет); continue + _record свършат работата.
                if should_hold_back(prio, node, self._node_hold_back):
                    t.steps.append({"step": f"hold-back: {len(t.outputs)} доставки задържани (изчакват прозорец/flush)"})
                    for out in t.outputs:
                        self._hold(t.rule_id, out)
                    self.hold_back_total += len(t.outputs)
                    await self._record(t, duration_ms, 0, 0)
                    continue
                for out in t.outputs:
                    # Т22: политиката на КЛОНА има приоритет (None → правилото)
                    ep_branch = out.error_policy or ep
                    ok, err, attempts = await self._deliver_with_retry(ep_branch, t, out, prio)
                    if ok:
                        delivered += 1
                        step = f"доставено до {out.target}"
                        if attempts > 1:
                            step += f" (след {attempts} опита)"
                        t.steps.append({"step": step})
                    else:
                        failed += 1
                        t.steps.append(
                            {"step": f"грешка при {out.target} след {attempts} опита: {err}"}
                        )
                        if ep_branch.dead_letter:
                            dl_topic, dl_msg = self._dead_letter(t, out, err)
                            ok_dl, err_dl = await self._deliver(
                                t.rule_id,
                                Output(dest_id=None, type="mqtt", target="local",
                                       topic=dl_topic, qos=1, retain=True,
                                       payload=dl_msg),
                            )
                            t.steps.append({
                                "step": (f"dead-letter → {dl_topic}" if ok_dl
                                         else f"dead-letter пропадна: {err_dl}"),
                            })
                        if ep_branch.on_destination_failure == "halt":
                            t.steps.append({
                                "step": "halt: следващите дестинации се прескачат",
                            })
                            break
            await self._record(t, duration_ms, delivered, failed)

    async def _deliver_with_retry(
        self, ep: ErrorPolicy, t: Trace, out: Output,
        priority: str = "normal",
    ) -> tuple[bool, str | None, int]:
        """1 + retry.max опита с пауза backoff_ms между тях. Изпълнява се под
        backpressure слот — бави доставки не задръстват ingestion-а.
        Т25: urgent/criticал минават през приоритетната лента (4 слота,
        6× по-дълго изчакване) — изпреварват при натоварване."""
        prio_acquired = False
        try:
            if priority in ("urgent", "critical"):
                async with asyncio.timeout(PRIORITY_SLOT_WAIT_S):
                    await self._priority_slots.acquire()
                prio_acquired = True
            async with asyncio.timeout(DELIVERY_SLOT_WAIT_S):
                await self._slots.acquire()
        except (TimeoutError, asyncio.TimeoutError):
            self.backpressured += 1
            # Т25 П3: взетият приоритетен слот СЕ ВРЪЩА — иначе всеки
            # timeout по главния слот убива трайно един от 4-те
            if prio_acquired:
                self._priority_slots.release()
                prio_acquired = False
            return False, (
                f"backpressure: {DELIVERY_CONCURRENCY} доставки вече текат —"
                " опитът се отказа (мъртва буква по политиката)"
            ), 0
        try:
            attempts = 1 + max(0, ep.retry.max)
            err: str | None = None
            for attempt in range(1, attempts + 1):
                ok, err = await self._deliver(t.rule_id, out)
                if ok:
                    return True, None, attempt
                if err and err.startswith(("downlink firewall", "зонова политика", "outbound отказ")):
                    return False, err, attempt  # постоянен отказ — без повторения
                if attempt < attempts:
                    await asyncio.sleep(
                        min(ep.retry.backoff_ms / 1000.0, MAX_BACKOFF_S)
                    )
            return False, err, attempts
        finally:
            self._slots.release()
            if prio_acquired:
                self._priority_slots.release()

    @staticmethod
    def _dead_letter(t: Trace, out: Output, err: str | None) -> tuple[str, bytes]:
        """Плик за мъртва буква: метаданни + оригиналния payload (base64),
        публикуван на deadletter/<правило> (retain) — за преглед и повторно
        изпращане. Origin marker-ът на publish пречи на цикъл."""
        doc = {
            "rule": t.rule_name,
            "input_topic": t.input_topic,
            "rule_id": t.rule_id,
            "type": out.type,
            "target": safe_url(out.target) if out.type == "http" else out.target,
            **({"target_hash": url_hash(out.target)} if out.type == "http" else {}),
            "topic": out.topic,
            "qos": out.qos,
            "retain": out.retain,
            "error": (err or "")[:300],
            "payload_b64": base64.b64encode(out.payload).decode("ascii"),
            "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        return (
            # „#“ и „+“ са забранени в тема за публикуване — буквата на „Правило #1“ се губеше
            DEAD_LETTER_PREFIX + re.sub(r"[#+\x00]", "_", t.rule_name),
            json.dumps(doc, ensure_ascii=False).encode("utf-8"),
        )

    def _cap_logged(self, now: float) -> None:
        """№31: речникът за ограничаване на логовете не расте безкрайно."""
        if len(self._egress_logged) > 2000:
            for k in [k for k, t in self._egress_logged.items() if now - t > 60.0]:
                del self._egress_logged[k]
            if len(self._egress_logged) > 2000:
                self._egress_logged.clear()

    async def _egress_check(self, rule_id: str, out) -> str | None:
        """Ф4 downlink firewall при доставка (темата може да е изградена от
        {topic}/payload и да не е видима при запис). Отказът се брои и се
        записва в audit_log най-много веднъж/мин на тема."""
        if self.policy is None or out.type != "mqtt":
            return None
        from ..policy.downlink import downlink_violation, egress_violation
        msg = (downlink_violation(out.topic) if out.target == "local" else None) \
            or egress_violation(self.policy.rules, out.topic)
        if msg is None:
            return None
        self.egress_denied += 1
        now = time.monotonic()
        key = f"{rule_id}|{out.topic}"
        self._cap_logged(now)
        if now - self._egress_logged.get(key, -1e9) > 60.0:
            self._egress_logged[key] = now
            log.warning("routing: downlink отказан %s (правило %s)", out.topic, rule_id)
            try:
                from ..security import audit
                await audit(self.pool, None, "egress.denied", "routing_rule", rule_id or None,
                            {"topic": out.topic, "target": out.target, "where": "delivery"})
            except Exception:
                log.exception("egress.denied: audit пропадна")
        return msg

    @staticmethod
    def _fallback_zone(topic: str, origin: str) -> str:
        from ..zones.classify import classify
        return classify(topic, origin=origin).zone

    async def _zone_check(self, rule_id: str, out) -> str | None:
        """ФZ: матрицата между зоните за (зона на източника → зона на изхода).
        Изход: bridge:<id> | air (downlink) | own (msh/… локално, не downlink) |
        ha/iot/internal по пространството на темата. HTTP дестинациите са извън
        матрицата. Отказ → audit `zone.denied` (най-много 1/мин на двойка)."""
        if self.policy is None or getattr(self.policy, "zones", None) is None:
            return None
        src = getattr(out, "src_zone", None)
        if not src or out.type != "mqtt":
            return None
        from ..policy.match import PolicyCtx
        from ..zones.classify import namespace_zone
        from ..ingest.mesh_decode import topic_parts
        ns = namespace_zone(out.topic)
        dst = None if ns == "core" else ns
        if dst is None:
            return None
        ch = topic_parts(out.topic)["channel"] if out.topic.startswith("msh/") else None
        ctx = PolicyCtx(channel=ch, topic=out.topic, src_zone=src, dst_zone=dst)
        dec = self.policy.apply_zone(ctx, "egress")
        if not dec.blocked:
            return None
        self.zone_denied = getattr(self, "zone_denied", 0) + 1
        msg = f"зонова политика: {src} → {dst} е забранено за „{out.topic}“ (Интеграции → Зони)"
        now = time.monotonic()
        key = f"{src}>{dst}"
        self._cap_logged(now)
        if now - self._egress_logged.get("z|" + key, -1e9) > 60.0:
            self._egress_logged["z|" + key] = now
            try:
                from ..security import audit
                await audit(self.pool, None, "zone.denied", "routing_rule", rule_id or None,
                            {"src": src, "dst": dst, "topic": out.topic, "where": "delivery"})
            except Exception:
                log.exception("zone.denied: audit пропадна")
        return msg

    async def _deliver(self, rule_id: str, out) -> tuple[bool, str | None]:
        origin_marker = f"routing:{rule_id}" if rule_id else "routing:unknown"
        denied = await self._egress_check(rule_id, out)
        if denied:
            return False, denied
        if out.type == "mqtt" and mesh_topic(out.topic):
            return False, "downlink firewall: правило не пише в темите на Meshtastic (msh/…)"
        denied = await self._zone_check(rule_id, out)
        if denied:
            return False, denied
        try:
            if out.type == "http":
                # R2: HTTP дестинация — тялото е трансформираният payload;
                # JSON разпознат → application/json, иначе text/plain (ntfy)
                try:
                    json.loads(out.payload)
                    ctype = "application/json"
                except (ValueError, UnicodeDecodeError):
                    ctype = "text/plain"
                r = await self.http.post(
                    out.target, content=out.payload,
                    headers={"Content-Type": ctype,
                             "User-Agent": "MeshGate/0.1"},
                )
                raise_for_status_safe(r)
                return True, None
            if out.target == "local":
                if self.ingest is None:
                    return False, "локалният издател не е наличен"
                await self.ingest.publish_local(
                    out.topic, out.payload, origin_marker, out.qos, out.retain
                )
                return True, None
            return False, f"непозната дестинация: {out.target}"
        except Exception as exc:  # доставката никога не бива да руши ingestion
            return False, str(exc)

    async def _record(self, t: Trace, duration_ms: int, delivered: int, failed: int) -> None:
        """Журнал + броячи. Частично провалена дестинация (errorPolicy=continue)
        не сменя решението — грешката личи в стъпките и в брояча errors."""
        # no_match/skipped_disabled са МНОЗИНСТВОТО (всеки пакет x всяко правило):
        # без този ранен изход журналът растеше с ред на пакет на правило и
        # 2 DB обръщения в пътя на ingest (QA-B06); има смисъл само за съвпаденията
        if not t.rule_id or t.decision in ("no_match", "skipped_disabled"):
            return
        error = t.error
        decision = t.decision
        if decision == "match_forward" and failed and not delivered:
            decision = "error"
            error = error or "всички дестинации се провалиха"
        try:
            async with self.pool.acquire() as conn:
                async with conn.transaction():
                    if not await conn.fetchval(
                            "SELECT 1 FROM routing_rules WHERE id = $1::uuid FOR KEY SHARE", t.rule_id):
                        return                       # правилото е изтрито, докато пакетът се е обработвал
                    await conn.execute(
                        "INSERT INTO routing_executions (rule_id, input_topic,"
                        " decision, steps, error, duration_ms)"
                        " VALUES ($1,$2,$3,$4::jsonb,$5,$6)",
                        t.rule_id,
                        t.input_topic,
                        decision,
                        json.dumps(t.steps, ensure_ascii=False),
                        error,
                        duration_ms,
                    )
                    if decision == "match_forward":
                        await conn.execute(
                            "INSERT INTO routing_stats (rule_id, matched, forwarded,"
                            " last_fired_at) VALUES ($1, 1, $2, now())"
                            " ON CONFLICT (rule_id) DO UPDATE SET"
                            " matched = routing_stats.matched + 1,"
                            " forwarded = routing_stats.forwarded + $2,"
                            " errors = routing_stats.errors + $3,"
                            " last_fired_at = now()",
                            t.rule_id,
                            delivered,
                            failed,
                        )
                    elif decision == "error":
                        await conn.execute(
                            "INSERT INTO routing_stats (rule_id, errors)"
                            " VALUES ($1, $2)"
                            " ON CONFLICT (rule_id) DO UPDATE SET"
                            " errors = routing_stats.errors + $2",
                            t.rule_id,
                            1 + failed,
                        )
        except Exception:
            log.exception("routing_executions: записът пропадна")
