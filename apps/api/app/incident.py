"""№34: режим „инцидент“. Един превключвател: замразява давността (retention не трие нищо),
закача времевия прозорец (window_from → сега/край), води бележник и изнася пакет с доказателства
(json + текст). Само активният инцидент влияе на retention; приключеният се пази като запис."""
from __future__ import annotations

import datetime as dt
import json
import logging

log = logging.getLogger("meshgate.incident")

PACK_LIMIT = 500


async def active(pool) -> dict | None:
    r = await pool.fetchrow("SELECT id::text AS id, title, started_at, window_from, started_by FROM incidents"
                            " WHERE ended_at IS NULL")
    return dict(r) if r else None


async def is_frozen(pool) -> bool:
    """Retention проверява това преди всяко изтриване. При грешка в БД — НЕ трием (по-безопасно)."""
    try:
        return bool(await pool.fetchval("SELECT EXISTS (SELECT 1 FROM incidents WHERE ended_at IS NULL)"))
    except Exception:
        log.exception("incident: проверка за замразяване")
        return True


def window_view(inc: dict | None) -> dict | None:
    """Закачен прозорец за UI: от window_from до сега (хоризонтът се пази ≤ 72 ч за timeline)."""
    if not inc:
        return None
    end = inc.get("ended_at") or dt.datetime.now(dt.timezone.utc)
    hours = max(1, int((end - inc["window_from"]).total_seconds() // 3600) + 1)
    return {"id": inc["id"], "title": inc["title"], "from": inc["window_from"].isoformat(),
            "to": end.isoformat(), "hours": min(hours, 72), "open": inc.get("ended_at") is None}


def _iso(v):
    return v.isoformat() if hasattr(v, "isoformat") else v


async def _rows(pool, sql: str, *args) -> list[dict]:
    try:
        out = []
        for r in await pool.fetch(sql, *args):
            d = dict(r)
            for k, v in d.items():
                if hasattr(v, "isoformat"):
                    d[k] = v.isoformat()
                elif isinstance(v, str) and k in ("details", "payload", "detail"):
                    try:
                        d[k] = json.loads(v)
                    except Exception:
                        pass
            out.append(d)
        return out
    except Exception:
        log.exception("incident: пакет (%s)", sql[:40])
        return []


async def build_pack(pool, names, inc: dict, with_audit: bool = True) -> dict:
    """Пакет с доказателства за прозореца на инцидента. Имената — през резолвера
    (безименен възел = ID-то му; никакви измислени имена)."""
    frm = inc["window_from"]
    to = inc.get("ended_at") or dt.datetime.now(dt.timezone.utc)
    lim = PACK_LIMIT
    anomalies = await _rows(pool, "SELECT id, kind, subject, score, explain, first_ts, last_ts, status, occurrences, details"
                                  " FROM net_anomalies WHERE last_ts >= $1 AND first_ts <= $2 ORDER BY first_ts LIMIT $3", frm, to, lim)
    critical = await _rows(pool, "SELECT event_key, kind, severity, status, first_seen_at, last_seen_at, occurrences, payload"
                                 " FROM critical_events WHERE last_seen_at >= $1 AND first_seen_at <= $2 ORDER BY first_seen_at LIMIT $3", frm, to, lim)
    changes = await _rows(pool, "SELECT ts, kind, action, subject, name, username, details FROM change_marks"
                                " WHERE ts BETWEEN $1 AND $2 ORDER BY ts LIMIT $3", frm, to, lim)
    # одитът (кой какво е правил, IP адреси) е за модул „admin“ — viewer/operator не го получават през пакета
    audit = (await _rows(pool, "SELECT ts, username, action, entity, entity_id, details FROM audit_log"
                               " WHERE ts BETWEEN $1 AND $2 ORDER BY ts LIMIT $3", frm, to, lim)) if with_audit else []
    gaps = await _rows(pool, "SELECT from_ts, to_ts, reason FROM data_gaps WHERE to_ts >= $1 AND from_ts <= $2 ORDER BY from_ts LIMIT $3", frm, to, lim)
    bridge = await _rows(pool, "SELECT decision, reason, count(*)::int AS n FROM bridge_events WHERE ts BETWEEN $1 AND $2"
                               " GROUP BY 1, 2 ORDER BY n DESC LIMIT 50", frm, to)
    notes = await _rows(pool, "SELECT ts, author, kind, text FROM incident_notes WHERE incident_id = $1::uuid ORDER BY ts", inc["id"])
    for a in anomalies:
        s = a.get("subject") or ""
        if s.startswith("!") and names is not None:
            try:
                a["subject_name"] = await names.display(s)
            except Exception:
                a["subject_name"] = s
        else:
            a["subject_name"] = s
    return {"incident": {"id": inc["id"], "title": inc["title"], "started_at": _iso(inc["started_at"]),
                         "window_from": _iso(frm), "window_to": _iso(to), "ended_at": _iso(inc.get("ended_at")),
                         "started_by": inc.get("started_by"), "ended_by": inc.get("ended_by"),
                         "summary": inc.get("summary")},
            "notes": notes, "anomalies": anomalies, "critical": critical, "changes": changes,
            "audit": audit, "audit_included": with_audit, "data_gaps": gaps, "bridge_decisions": bridge,
            "limits": {"per_section": lim}}


def pack_text(p: dict) -> str:
    i = p["incident"]
    L = [f"ИНЦИДЕНТ: {i['title']}", f"Прозорец: {i['window_from']} → {i['window_to']}",
         f"Започнат от: {i.get('started_by') or '—'}" + (f" · приключен: {i['ended_at']}" if i.get("ended_at") else " · още отворен"), ""]
    L.append("== Бележник")
    L += [f"[{n['ts']}] {n.get('author') or '—'}: {n['text']}" for n in p["notes"]] or ["(празен)"]
    L += ["", "== Аномалии"]
    L += [f"[{a['first_ts']}] {a['kind']} · {a.get('subject_name') or a['subject']} · {a['status']} · x{a['occurrences']} — {a.get('explain') or ''}"
          for a in p["anomalies"]] or ["(няма)"]
    L += ["", "== Критични"]
    L += [f"[{c['first_seen_at']}] {c['event_key']} · {c['severity']} · {c['status']}" for c in p["critical"]] or ["(няма)"]
    L += ["", "== Промени по конфигурацията"]
    L += [f"[{c['ts']}] {c['kind']}/{c['action']} {c.get('name') or c.get('subject') or ''} — {c.get('username') or '—'}" for c in p["changes"]] or ["(няма)"]
    L += ["", "== Одит"]
    L += [f"[{a['ts']}] {a.get('username') or '—'}: {a['action']} {a.get('entity') or ''} {a.get('entity_id') or ''}" for a in p["audit"]] or \
         (["(няма)"] if p.get("audit_included", True) else ["(скрит — нужен е достъп до „Администрация“)"])
    L += ["", "== Дупки в данните"]
    L += [f"{g['from_ts']} → {g['to_ts']} ({g['reason']})" for g in p["data_gaps"]] or ["(няма)"]
    L += ["", "== Решения на мостовете"]
    L += [f"{b['decision']} · {b['reason']} · {b['n']}" for b in p["bridge_decisions"]] or ["(няма)"]
    return "\n".join(L) + "\n"
