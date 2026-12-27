"""№11: авто-предложения — фонова проверка, която дава съвети с доказателство.

Всеки съвет: текст на български и английски, доказателство (числа + период),
действие (контекст за FilterModal или смяна на режим на защита) и обяснение
„Защо ми го показваш?“. Съветите САМО предлагат: операторът ги приема, скрива
или чете защо; нищо не се прилага от самия съветник.

Правила (чисти функции върху готови данни — без I/O, лесни за тест):
  dup_only      — гейт с много пакети и (почти) нито един уникален;
  low_score     — гейт с оценка под 30, който носи малко уникално;
  weak_group    — ≥3 гейта с оценка под 30 → филтър по условието gw_score < 30;
  guard_monitor — защита в режим monitor, която през периода щеше да спре X пакета;
  pt_*          — правилата за точките на връзка (виж point_advice.py);
                  етап 4: pt_lb_acl, pt_lb_no_write (локален мост)."""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import logging

import asyncpg

from .. import gw_analytics
from .point_advice import (build_core_advice, build_learn_advice, gather_learn, build_lb_advice, build_point_advice, build_zone_advice, gather_core, gather_lb, gather_points,
                           gather_zone)

log = logging.getLogger("meshgate.advisor")

PERIOD_H = 24
EVERY_S = 900.0
HIDE_DAYS = 7
CFG = {
    "dup_min_packets": 100, "dup_max_unique_share": 0.005,
    "low_score_max": 30, "low_score_min_packets": 100, "low_score_max_unique_share": 0.10,
    "weak_group_min": 3, "guard_min_would": 50, "guard_min_share": 0.01,
}
GUARD_LABELS = {  # bg, en
    "malformed": ("Счупени съобщения", "Malformed messages"), "echo": ("Ехо", "Echo"),
    "own_gateway_echo": ("Наш гейт отвън", "Own gateway outside"), "loop_via_mqtt": ("Цикъл през MQTT", "MQTT loop"),
    "hop_sanity": ("Здрав разум за хопове", "Hop sanity"), "stale": ("Остарели", "Stale"),
    "size_max": ("Максимален размер", "Maximum size"), "portnum": ("Тип пакет", "Packet type"),
    "ok_to_mqtt": ("Разрешение за MQTT", "MQTT permission"), "channel": ("Канал", "Channel"),
    "region": ("Регион", "Region"), "same_bridge_dup": ("Дубликат от същия мост", "Same-bridge duplicate"),
    "cross_bridge_dup": ("Дубликат от друг мост", "Cross-bridge duplicate"),
    "rate_node": ("Лимит на възел", "Node rate limit"), "rate_gateway": ("Лимит на гейт", "Gateway rate limit"),
    "rate_bridge": ("Лимит на моста", "Bridge rate limit"),
}


def _pct(x: float, nd: int = 1) -> float:
    return round(100.0 * x, nd)


def build_advice(data: dict, names: dict[str, str], cfg: dict | None = None) -> list[dict]:
    """data: {"gateways": {gid: {packets, unique_pkts, first_wins, dup_copies, trust}},
              "scores": {gid: {score, packets}}, "guards": [{bridge_id, bridge, guard, would, passed, blocked}],
              "period_h": int}. names: id → име (резолвер). → списък съвети (dict)."""
    c = {**CFG, **(cfg or {})}
    h = data.get("period_h", PERIOD_H)
    out: list[dict] = []
    gws = data.get("gateways") or {}
    scores = data.get("scores") or {}
    fired_dup: set[str] = set()

    def nm(i: str) -> str:
        return names.get(i) or i

    for gid, g in sorted(gws.items()):
        pk, u = g["packets"], g["unique_pkts"]
        if g.get("trust") == "trusted" or pk < c["dup_min_packets"] or u > pk * c["dup_max_unique_share"]:
            continue
        fired_dup.add(gid)
        first = _pct(g["first_wins"] / pk)
        out.append({
            "key": f"dup_only|{gid}", "kind": "dup_only", "subject": {"type": "gateway", "id": gid}, "severity": "warn",
            "title": {"bg": f"{nm(gid)} носи само дубликати", "en": f"{nm(gid)} carries only duplicates"},
            "body": {"bg": f"През последните {h} ч този гейт е донесъл {pk} пакета, от които уникални са {u} — всичко е чуто и от друг гейт.",
                     "en": f"Over the last {h} h this gateway delivered {pk} packets, of which {u} were unique — everything was also heard by another gateway."},
            "why": {"bg": f"Показвам го, защото гейт с над {c['dup_min_packets']} пакета и под {_pct(c['dup_max_unique_share'])}% уникални не добавя нищо към картината на мрежата, а товари приема и мостовете. Нищо не се прави автоматично — решаваш ти дали да го филтрираш.",
                    "en": f"Shown because a gateway with over {c['dup_min_packets']} packets and under {_pct(c['dup_max_unique_share'])}% unique adds nothing to the picture of the network while loading ingest and bridges. Nothing is done automatically — you decide whether to filter it."},
            "evidence": {"period_h": h, "numbers": {"packets": pk, "unique_pkts": u, "first_pct": first, "dup_copies": g["dup_copies"]},
                         "chart": [{"key": "unique_pkts", "value": u}, {"key": "duplicate_pkts", "value": pk - u}]},
            "action": {"type": "filter", "context": {"gateway_id": gid}},
        })
    weak: list[tuple[str, dict, dict]] = []
    for gid, s in sorted(scores.items()):
        sc, g = s.get("score"), gws.get(gid)
        if sc is None or g is None or g.get("trust") == "trusted" or sc >= c["low_score_max"]:
            continue
        weak.append((gid, s, g))
        pk, u = g["packets"], g["unique_pkts"]
        if gid in fired_dup or pk < c["low_score_min_packets"] or u > pk * c["low_score_max_unique_share"]:
            continue
        up = _pct(u / pk)
        out.append({
            "key": f"low_score|{gid}", "kind": "low_score", "subject": {"type": "gateway", "id": gid}, "severity": "warn",
            "title": {"bg": f"{nm(gid)} има оценка {sc} и носи само {up}% уникално",
                      "en": f"{nm(gid)} scores {sc} and carries only {up}% unique"},
            "body": {"bg": f"Оценката е под {c['low_score_max']}, а от {pk} пакета за {h} ч уникални са само {u} ({up}%).",
                     "en": f"The score is below {c['low_score_max']} and of {pk} packets in {h} h only {u} ({up}%) were unique."},
            "why": {"bg": "Показвам го, защото ниската оценка (уникалност, дубликати, латентност, „първи %“, аномалии) се съчетава с малък принос на уникален трафик. Можеш да филтрираш гейта — преди това ще видиш колко точно би спряло.",
                    "en": "Shown because a low score (uniqueness, duplicates, latency, “first %”, anomalies) comes together with a small contribution of unique traffic. You can filter the gateway — you will first see exactly how much it would stop."},
            "evidence": {"period_h": h, "numbers": {"score": sc, "packets": pk, "unique_pkts": u, "unique_pct": up},
                         "chart": [{"key": "unique_pkts", "value": u}, {"key": "duplicate_pkts", "value": pk - u}]},
            "action": {"type": "filter", "context": {"gateway_id": gid}},
        })
    if len(weak) >= c["weak_group_min"]:
        tot_u = sum(g["unique_pkts"] for g in gws.values()) or 0
        wu = sum(g["unique_pkts"] for _, _, g in weak)
        share = _pct(wu / tot_u) if tot_u else 0.0
        n = len(weak)
        out.append({
            "key": "weak_group|*", "kind": "weak_group", "subject": None, "severity": "info",
            "title": {"bg": f"{n} гейта с оценка под {c['low_score_max']} носят общо {share}% от уникалното",
                      "en": f"{n} gateways scoring under {c['low_score_max']} carry {share}% of the unique traffic"},
            "body": {"bg": f"Един филтър „оценка < {c['low_score_max']}“ ги обхваща наведнъж и ще се следи сам, когато оценките се променят.",
                     "en": f"A single “score < {c['low_score_max']}” filter covers them all and keeps following the scores as they change."},
            "why": {"bg": "Показвам го, защото няколко слаби гейта са по-лесни за управление с условие по оценка, отколкото с отделен филтър за всеки. Първо ще видиш колко би спряло.",
                    "en": "Shown because several weak gateways are easier to manage with a score condition than with one filter each. You will first see how much it would stop."},
            "evidence": {"period_h": h, "numbers": {"gateways": n, "unique_pkts": wu, "unique_share_pct": share},
                         "chart": [{"key": "weak_unique", "value": wu}, {"key": "other_unique", "value": max(0, tot_u - wu)}]},
            "action": {"type": "filter", "context": {"gw_score_lt": c["low_score_max"]}},
        })
    for r in data.get("guards") or []:
        would, passed = r["would"], r["passed"]
        total = would + passed + r.get("blocked", 0)
        if would < c["guard_min_would"] or not total or would / total < c["guard_min_share"]:
            continue
        gbg, gen = GUARD_LABELS.get(r["guard"], (r["guard"], r["guard"]))
        sh = _pct(would / total)
        bridge = r["bridge"] or r["bridge_id"]
        out.append({
            "key": f"guard_monitor|{r['bridge_id']}|{r['guard']}", "kind": "guard_monitor",
            "subject": {"type": "bridge", "id": r["bridge_id"]}, "severity": "info",
            "title": {"bg": f"Защита „{gbg}“ на моста {bridge} в режим monitor щеше да спре {would} пакета",
                      "en": f"Guard “{gen}” on bridge {bridge} in monitor mode would have stopped {would} packets"},
            "body": {"bg": f"През последните {h} ч защитата е само броила: {would} пакета ({sh}% от {total}) биха били спрени в режим enforce.",
                     "en": f"Over the last {h} h the guard only counted: {would} packets ({sh}% of {total}) would have been stopped in enforce mode."},
            "why": {"bg": "Показвам го, защото защита в режим monitor не спира нищо, а броячът показва реален трафик, който би бил спрян. Смяната на режима е твое решение — може да се върне по всяко време.",
                    "en": "Shown because a guard in monitor mode stops nothing while its counter shows real traffic that would be stopped. Changing the mode is your decision — it can be reverted at any time."},
            "evidence": {"period_h": h, "numbers": {"would_block": would, "passed": passed, "share_pct": sh},
                         "chart": [{"key": "would_block", "value": would}, {"key": "passed", "value": passed}]},
            "action": {"type": "guard_mode", "bridge_id": r["bridge_id"], "guard": r["guard"], "mode": "enforce"},
        })
    return out


async def gather(pool, hours: int = PERIOD_H) -> dict:
    """Входните данни на правилата (SQL). Алгоритмите са в build_advice."""
    _, cm = await gw_analytics.cells(pool, min(hours, gw_analytics.LIVE_MAX_H))
    per: dict[str, dict] = {}
    for (g, _bk), cell in cm.items():
        per[g] = gw_analytics._add(per[g], cell) if g in per else cell
    trust = {r["gateway_id"]: r["trust"] for r in await pool.fetch("SELECT gateway_id, trust FROM gateways")}
    gws = {g: {"packets": c["packets"], "unique_pkts": c["unique_pkts"], "first_wins": c["first_wins"],
               "dup_copies": c["dup_copies"], "trust": trust.get(g, "observed")} for g, c in per.items()}
    sc = {k: {"score": v["score"], "packets": v["packets"]}
          for k, v in (await gw_analytics.load_scores(pool, "gateway")).items()}
    guards = [{"bridge_id": r["bid"], "bridge": r["name"], "guard": r["guard"], "would": int(r["would"] or 0),
               "passed": int(r["passed"] or 0), "blocked": int(r["blocked"] or 0)}
              for r in await pool.fetch(
        "SELECT c.bridge_id::text AS bid, b.name, c.guard,"
        " sum(c.n) FILTER (WHERE c.verdict = 'would_block') AS would,"
        " sum(c.n) FILTER (WHERE c.verdict = 'pass') AS passed,"
        " sum(c.n) FILTER (WHERE c.verdict = 'block') AS blocked"
        " FROM bridge_counters_1m c"
        " JOIN bridge_guards g ON g.bridge_id = c.bridge_id AND g.guard = c.guard AND g.enabled AND g.mode = 'monitor'"
        " JOIN bridge_configs b ON b.id = c.bridge_id AND b.enabled"
        " WHERE c.minute >= now() - make_interval(hours => $1) AND c.guard <> '_total'"
        " GROUP BY 1, 2, 3", hours)]
    return {"gateways": gws, "scores": sc, "guards": guards, "period_h": hours}


def _j(v):
    if isinstance(v, str):
        try:
            return json.loads(v)
        except ValueError:
            return {}
    return v if v is not None else {}


def item_view(r) -> dict:
    return {"id": r["id"], "key": r["key"], "kind": r["kind"],
            "subject": {"type": r["subject_type"], "id": r["subject"]} if r["subject_type"] else None,
            "severity": r["severity"], "status": r["status"], "title": _j(r["title"]), "body": _j(r["body"]),
            "why": _j(r["why"]), "evidence": _j(r["evidence"]), "action": _j(r["action"]),
            "created_at": r["created_at"].isoformat(), "last_seen": r["last_seen"].isoformat(),
            "hidden_until": r["hidden_until"].isoformat() if r["hidden_until"] else None}


UPSERT = (
    "INSERT INTO advisor_items (key, kind, subject_type, subject, severity, title, body, why, evidence, action, last_seen)"
    " VALUES ($1,$2,$3,$4,$5,$6::jsonb,$7::jsonb,$8::jsonb,$9::jsonb,$10::jsonb, now())"
    " ON CONFLICT (key) DO UPDATE SET severity = EXCLUDED.severity, title = EXCLUDED.title, body = EXCLUDED.body,"
    " why = EXCLUDED.why, evidence = EXCLUDED.evidence, action = EXCLUDED.action, last_seen = now(),"
    " status = CASE WHEN advisor_items.status <> 'open' AND advisor_items.hidden_until > now()"
    "               THEN advisor_items.status ELSE 'open' END,"
    " hidden_until = CASE WHEN advisor_items.status <> 'open' AND advisor_items.hidden_until > now()"
    "               THEN advisor_items.hidden_until ELSE NULL END"
)


class Advisor:
    """Фонова проверка (на 15 мин). Само записва съвети в advisor_items — никога не променя настройки."""

    def __init__(self, pool, names=None, every_s: float = EVERY_S):
        self.pool, self.names, self.every_s = pool, names, every_s
        self.last_run_at = None
        self.last_error: str | None = None
        self._task = None
        self._stop = asyncio.Event()
        self.adapter = None      # етап 4: брокерът — кой е свързан сега (main го слага)

    async def _connected(self) -> set[str] | None:
        if self.adapter is None:
            return None
        try:
            clients = await asyncio.wait_for(self.adapter.clients(limit=1000), timeout=2.0)
        except Exception:      # noqa: BLE001
            return None
        return {c.get("username") for c in clients if c.get("connected", True) and c.get("username")}

    async def _names(self, advice: list[dict]) -> dict[str, str]:
        ids = [a["subject"]["id"] for a in advice if a["subject"] and a["subject"]["type"] == "gateway"]
        if not ids or self.names is None:
            return {}
        try:
            return {k: (v.get("title") or k) for k, v in (await self.names.many(ids)).items()}
        except Exception:
            return {}

    async def run_once(self, data: dict | None = None) -> dict:
        t0 = dt.datetime.now(dt.timezone.utc)
        data = data or await gather(self.pool)
        # имената се нуждаят от резолвера: първо на сухо, за да се знаят id-тата, после истинските текстове
        names = await self._names(build_advice(data, {}))
        advice = build_advice(data, names)
        try:   # правилата за точките: грешка тук не спира останалите съвети
            advice += build_point_advice(await gather_points(self.pool), data.get("gateways") or {}, t0)
        except Exception:
            log.exception("advisor: правилата за точките")
        try:   # етап 3: стълбата (фабричните правила и непознатите канали)
            zl, unk = await gather_zone(self.pool)
            advice += build_zone_advice(zl, unk, t0)
        except Exception:
            log.exception("advisor: правилата за стълбата")
        try:   # етап 5: гейт, който носи по-голямата част от канал → филтър в ядрото
            cr, stopped = await gather_core(self.pool)
            advice += build_core_advice(cr, stopped)
        except Exception:
            log.exception("advisor: филтър в ядрото")
        try:   # етап 7: опознаване — точки, които чакат човек
            advice += build_learn_advice(await gather_learn(self.pool), t0, await self.pool.fetchval(
                "SELECT count(*) FROM known_channels WHERE list_no = 1"))
        except Exception:
            log.exception("advisor: опознаване")
        try:   # етап 4: локалните мостове (личен акаунт, права в брокера)
            advice += build_lb_advice(await gather_lb(self.pool, await self._connected()), t0)
        except Exception:
            log.exception("advisor: правилата за локалните мостове")
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                for a in advice:
                    s = a["subject"] or {}
                    try:   # един негоден съвет не събаря останалите (22.12: „warning“ спираше целия съветник)
                        async with conn.transaction():
                            await conn.execute(
                                UPSERT, a["key"], a["kind"], s.get("type"), s.get("id"), a["severity"],
                                json.dumps(a["title"], ensure_ascii=False), json.dumps(a["body"], ensure_ascii=False),
                                json.dumps(a["why"], ensure_ascii=False), json.dumps(a["evidence"]), json.dumps(a["action"]))
                    except asyncpg.PostgresError:
                        log.exception("advisor: съветът %s не се записа", a["key"])
                # условието е отпаднало: отворените изчезват; приетите/скритите — след изтичане на срока
                await conn.execute(
                    "DELETE FROM advisor_items WHERE last_seen < $1 AND (status = 'open' OR hidden_until < now())", t0)
        self.last_run_at, self.last_error = t0, None
        return {"advice": len(advice)}

    async def decide(self, item_id: int, status: str, by: str) -> bool:
        """accepted | hidden: записва решението на човека; прилагането на действието е друго нещо (в UI)."""
        return bool(await self.pool.fetchval(
            "UPDATE advisor_items SET status = $2, decided_by = $3, decided_at = now(),"
            " hidden_until = now() + make_interval(days => $4) WHERE id = $1 AND status = 'open' RETURNING 1",
            item_id, status, by, HIDE_DAYS))

    def start(self, first_delay_s: float = 45.0) -> None:
        self._task = asyncio.create_task(self._loop(first_delay_s), name="advisor")

    async def _loop(self, delay: float) -> None:
        while not self._stop.is_set():
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=delay)
                return
            except asyncio.TimeoutError:
                pass
            try:
                await self.run_once()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.last_error = f"{type(exc).__name__}: {exc}"
                log.exception("advisor: цикъл")
            delay = self.every_s

    async def stop(self) -> None:
        self._stop.set()
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass
