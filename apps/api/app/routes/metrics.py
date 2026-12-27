"""GET /metrics — Prometheus. ДОСТЪП (решение, виж docs/f7): ВСЯКО от
  1. Authorization: Bearer <MESHGATE_METRICS_TOKEN> (ако токенът е зададен; константно време);
  2. сесия на администратор (cookie);
  3. директна loopback връзка (127.0.0.1/::1) БЕЗ прокси хедъри (X-Forwarded-For, X-Real-IP,
     Forwarded, Via) — зад Traefik/nginx клиентът изглежда като проксито, затова
     наличието на такъв хедър изключва правилото „localhost“.
Иначе: без сесия → 401, с по-ниска роля → 403. Метриките нямат етикети по възел/пакет
(ограничена кардиналност) и не носят съдържание на съобщения."""
from __future__ import annotations

import hmac
import time

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import PlainTextResponse

from ..analytics import detectors as D
from ..analytics.prom import guard_blocks, health_metrics, render
from ..config import settings
from ..security import ROLE_ORDER, current_user

router = APIRouter(tags=["metrics"])
PROXY_HEADERS = ("x-forwarded-for", "x-real-ip", "forwarded", "via", "x-forwarded-host")


async def _authorized(request: Request) -> None:
    tok = settings().meshgate_metrics_token
    auth = request.headers.get("authorization", "")
    if tok and auth.lower().startswith("bearer ") and hmac.compare_digest(auth[7:].strip().encode(), tok.encode()):
        return
    user = await current_user(request)
    if user is not None:
        if ROLE_ORDER.get(user.role, 0) >= ROLE_ORDER["admin"]:
            return
        raise HTTPException(status_code=403, detail="forbidden")
    host = request.client.host if request.client else ""
    if host in ("127.0.0.1", "::1") and not any(h in request.headers for h in PROXY_HEADERS):
        return
    raise HTTPException(status_code=401, detail="unauthorized")


@router.get("/metrics", response_class=PlainTextResponse)
async def metrics(request: Request):
    await _authorized(request)
    st = request.app.state
    pool = st.pool
    m: list = []
    m.append(("meshgate_up", "gauge", "API е живо", [({}, 1)]))
    ing = st.ingest
    m.append(("meshgate_ingest_healthy", "gauge", "Ingest е свързан с брокера", [({}, 1 if ing.healthy else 0)]))
    last = getattr(ing, "last_message_at", None)
    m.append(("meshgate_ingest_last_message_age_seconds", "gauge", "Секунди от последното съобщение",
              [({}, (time.monotonic() - last) if last else -1)]))
    for name, attr, help_ in (("meshgate_ingest_policy_denied_total", "policy_denied", "Отказани от филтър"),
                              ("meshgate_ingest_muted_dropped_total", "muted_dropped", "Отхвърлени от заглушени/блокирани")):
        m.append((name, "counter", help_, [({}, getattr(ing, attr, 0) or 0)]))
    pk5 = await pool.fetchval("SELECT count(*)::int FROM packets WHERE ts > now() - interval '5 minutes'")
    gw10 = await pool.fetchval("SELECT count(*)::int FROM gateways WHERE last_heard > now() - interval '10 minutes'")
    m.append(("meshgate_packets_5m", "gauge", "Записани пакети за последните 5 мин", [({}, pk5)]))
    m.append(("meshgate_gateways_active_10m", "gauge", "Гейтове, чути за последните 10 мин", [({}, gw10)]))
    br = await pool.fetch(
        "SELECT b.name, c.verdict, sum(c.n)::bigint n FROM bridge_counters_1m c JOIN bridge_configs b ON b.id = c.bridge_id"
        " WHERE c.guard = '_total' AND c.minute > now() - interval '5 minutes' GROUP BY 1, 2")
    m.append(("meshgate_bridge_messages_5m", "gauge", "Съобщения през моста за 5 мин (pass|block)",
              [({"bridge": r["name"], "verdict": r["verdict"]}, r["n"]) for r in br]))
    gb = await pool.fetch(
        "SELECT guard, verdict, sum(n)::bigint n FROM bridge_counters_1m WHERE guard <> '_total'"
        " AND verdict IN ('block','would_block') AND minute > now() - interval '5 minutes' GROUP BY 1, 2")
    m.append(("meshgate_guard_blocks_5m", "gauge", "Спрени от защита за 5 мин по защита (block|would_block)", guard_blocks(gb)))
    ob = getattr(st, "outbound", None)
    if ob is not None:
        try:
            bv = await ob.budget_view()
            m.append(("meshgate_outbound_queue", "gauge", "Съобщения в опашката на изхода", [({}, bv["queue"])]))
            m.append(("meshgate_outbound_paused", "gauge", "Изходът е на пауза", [({}, 1 if bv["paused"] else 0)]))
            m.append(("meshgate_outbound_budget_tokens", "gauge", "Оставащ глобален бюджет (токени)", [({}, bv["global"]["tokens"])]))
            m.append(("meshgate_outbound_budget_per_min", "gauge", "Глобален лимит съобщ./мин", [({}, bv["global"]["per_min"])]))
            m.append(("meshgate_outbound_exhaustions", "gauge", "Поредни изчерпвания на бюджета", [({}, bv["exhaustions"])]))
            m.append(("meshgate_outbound_events_total", "counter", "Броячи на изхода по вид",
                      [({"counter": k}, v) for k, v in bv["counters"].items() if isinstance(v, (int, float))]))
        except Exception:
            pass
    try:
        from .. import security as _sec, selfhealth
        hm = await selfhealth.collect(st, dict(getattr(st, "health_prev", None) or {}))
        checks = selfhealth.evaluate(hm, await _sec.get_setting(pool, "selfhealth", {}))
        m.append(("meshgate_queue_dropped_total", "counter", "Изхвърлени от опашките (automation|ext|obs)",
                  [({"queue": q}, v) for q, v in hm["dropped_total"].items()]))
        m.extend(health_metrics(checks, hm))
    except Exception:
        pass
    an = await pool.fetch("SELECT kind, status, count(*)::int n FROM net_anomalies WHERE status <> 'resolved' GROUP BY 1, 2")
    have = {(r["kind"], r["status"]): r["n"] for r in an}
    m.append(("meshgate_anomalies_active", "gauge", "Активни аномалии по вид и статус (open|ack)",
              [({"kind": k, "status": s}, have.get((k, s), 0)) for k in D.KINDS for s in ("open", "ack")]))
    total = await pool.fetchval("SELECT count(*)::bigint FROM net_anomalies")
    m.append(("meshgate_anomalies_recorded_total", "counter", "Всички записани аномалии (вкл. затворените)", [({}, total)]))
    eng = getattr(st, "analytics", None)
    if eng is not None:
        cs = eng.collector.stats()
        m.append(("meshgate_analytics_cycles_total", "counter", "Цикли на AnalyticsEngine", [({}, eng.cycles)]))
        m.append(("meshgate_analytics_cycle_seconds", "gauge", "Продължителност на последния цикъл", [({}, eng.last_duration_s)]))
        m.append(("meshgate_analytics_last_run_timestamp_seconds", "gauge", "Време на последния цикъл",
                  [({}, eng.last_run_at.timestamp() if eng.last_run_at else 0)]))
        m.append(("meshgate_analytics_detector_errors_total", "counter", "Грешки на детекторите",
                  [({"detector": k}, v) for k, v in eng.detector_errors.items()] or [({"detector": "none"}, 0)]))
        m.append(("meshgate_analytics_observed_total", "counter", "Съобщения, видяни от събирача", [({}, cs["observed"])]))
        m.append(("meshgate_analytics_seen_keys", "gauge", "Ключове в картата на видяните пакети", [({}, cs["seen"])]))
    auto = getattr(st, "automation", None)
    if auto is not None:
        m.append(("meshgate_automation_events_total", "counter", "Събития по шината на автоматизацията",
                  [({"counter": k}, v) for k, v in auto.counters.items() if isinstance(v, (int, float))]))
    return PlainTextResponse(render(m), media_type="text/plain; version=0.0.4; charset=utf-8")
