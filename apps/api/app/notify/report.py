"""№33 Седмичен отчет: седмица спрямо седмица, топ аномалии, най-полезни гейтове.
Само измерени числа от самата платформа; имената — през NameResolver.
Връща чист текст (Telegram/ntfy…) и HTML (имейл)."""

from __future__ import annotations

import html as _h
from datetime import datetime

TITLE = "MeshGate — седмичен отчет"


def _delta(cur: int, prev: int) -> str:
    if prev == 0:
        return "ново" if cur else "—"
    p = round((cur - prev) * 100 / prev)
    return f"{'+' if p > 0 else ''}{p}%"


async def _name(names, ident: str | None) -> str:
    if not ident:
        return "—"
    try:
        info = await names.info(ident) if names is not None else None
        return (info or {}).get("title") or ident
    except Exception:
        return ident


async def collect(pool, names=None) -> dict:
    async def win(sql: str, *a):
        cur = int(await pool.fetchval(sql.replace("{W}", "ts > now() - interval '7 days'"), *a) or 0)
        prev = int(await pool.fetchval(sql.replace(
            "{W}", "ts > now() - interval '14 days' AND ts <= now() - interval '7 days'"), *a) or 0)
        return cur, prev

    metrics = []
    for label, sql in (
        ("Пакети", "SELECT count(*) FROM packets WHERE {W}"),
        ("Активни възли", "SELECT count(DISTINCT from_node) FROM packets WHERE {W} AND from_node IS NOT NULL"),
        ("Активни гейтове", "SELECT count(DISTINCT gateway_node) FROM packets WHERE {W} AND gateway_node LIKE '!%'"),
        ("Мъртви букви", "SELECT count(*) FROM packets WHERE {W} AND topic LIKE 'deadletter/%'"),
    ):
        cur, prev = await win(sql)
        metrics.append({"label": label, "cur": cur, "prev": prev, "delta": _delta(cur, prev)})
    for label, sql in (
        ("Нови възли", "SELECT count(*) FROM devices WHERE external_id LIKE '!%' AND first_seen_at {R}"),
        ("Аномалии", "SELECT count(*) FROM net_anomalies WHERE first_ts {R}"),
        ("Критични събития", "SELECT count(*) FROM critical_events WHERE first_seen_at {R}"),
        ("Известия: пратени", "SELECT count(*) FROM notification_log WHERE status='sent' AND topic <> 'meshgate/test' AND ts {R}"),
        ("Известия: провалени", "SELECT count(*) FROM notification_log WHERE status='failed' AND ts {R}"),
    ):
        cur = int(await pool.fetchval(sql.replace("{R}", "> now() - interval '7 days'")) or 0)
        # прозорецът „миналата седмица“ изисква името на колоната за време → отделно
        col = {"Нови възли": "first_seen_at", "Аномалии": "first_ts", "Критични събития": "first_seen_at"}.get(label, "ts")
        prev = int(await pool.fetchval(sql.replace(
            "{R}", f"> now() - interval '14 days' AND {col} <= now() - interval '7 days'")) or 0)
        metrics.append({"label": label, "cur": cur, "prev": prev, "delta": _delta(cur, prev)})

    anom = []
    for r in await pool.fetch(
            "SELECT kind, subject, count(*) AS n, max(score) AS score, max(explain) AS explain"
            " FROM net_anomalies WHERE first_ts > now() - interval '7 days'"
            " GROUP BY kind, subject ORDER BY max(score) DESC, count(*) DESC LIMIT 5"):
        anom.append({"kind": r["kind"], "subject": await _name(names, r["subject"]), "n": int(r["n"]),
                     "score": float(r["score"] or 0), "explain": (r["explain"] or "")[:140]})

    gws = []
    for r in await pool.fetch(
            "SELECT p.gateway_node AS gw, count(*) AS n, count(DISTINCT p.from_node) AS nodes, s.score"
            " FROM packets p LEFT JOIN gw_scores s ON s.subject_type='gateway' AND s.subject=p.gateway_node"
            " WHERE p.ts > now() - interval '7 days' AND p.gateway_node LIKE '!%' AND p.from_node IS NOT NULL"
            " GROUP BY p.gateway_node, s.score ORDER BY count(DISTINCT p.from_node) DESC, count(*) DESC LIMIT 5"):
        gws.append({"gateway": await _name(names, r["gw"]), "packets": int(r["n"]), "nodes": int(r["nodes"]),
                    "score": r["score"]})
    return {"metrics": metrics, "anomalies": anom, "gateways": gws, "at": datetime.now().strftime("%d.%m.%Y %H:%M")}


def render_text(d: dict) -> str:
    out = [f"{TITLE} ({d['at']})", "", "Седмица спрямо предишната:"]
    for m in d["metrics"]:
        out.append(f"• {m['label']}: {m['cur']} (преди {m['prev']}, {m['delta']})")
    out += ["", "Топ аномалии:"]
    out += [f"• {a['kind']} · {a['subject']} · {a['n']}× · оценка {a['score']:.1f}" + (f" — {a['explain']}" if a["explain"] else "")
            for a in d["anomalies"]] or ["• няма"]
    out += ["", "Най-полезни гейтове (по различни възли, чути):"]
    out += [f"• {g['gateway']} · {g['nodes']} възела · {g['packets']} пакета"
            + (f" · оценка {g['score']}" if g["score"] is not None else "") for g in d["gateways"]] or ["• няма данни"]
    return "\n".join(out)


def render_html(d: dict) -> str:
    e = _h.escape
    def row(cells, head=False):
        tag = "th" if head else "td"
        return "<tr>" + "".join(f"<{tag} style='padding:8px 12px;border-bottom:1px solid #ddd;text-align:left'>{e(str(c))}</{tag}>" for c in cells) + "</tr>"
    m = "".join(row([x["label"], x["cur"], x["prev"], x["delta"]]) for x in d["metrics"])
    a = "".join(row([x["kind"], x["subject"], f"{x['n']}×", f"{x['score']:.1f}", x["explain"]]) for x in d["anomalies"]) \
        or row(["няма", "", "", "", ""])
    g = "".join(row([x["gateway"], x["nodes"], x["packets"], "" if x["score"] is None else x["score"]]) for x in d["gateways"]) \
        or row(["няма данни", "", "", ""])
    return (
        "<!doctype html><html><body style='font-family:Arial,sans-serif;font-size:16px;color:#111;max-width:100%;margin:0;padding:16px'>"
        f"<h1 style='font-size:24px'>{e(TITLE)}</h1><p style='color:#555'>{e(d['at'])}</p>"
        "<h2 style='font-size:19px'>Седмица спрямо предишната</h2>"
        "<table style='border-collapse:collapse;width:100%;font-size:16px'>"
        + row(["Показател", "Тази седмица", "Предишната", "Промяна"], True) + m + "</table>"
        "<h2 style='font-size:19px'>Топ аномалии</h2><table style='border-collapse:collapse;width:100%;font-size:16px'>"
        + row(["Вид", "Обект", "Пъти", "Оценка", "Обяснение"], True) + a + "</table>"
        "<h2 style='font-size:19px'>Най-полезни гейтове</h2><table style='border-collapse:collapse;width:100%;font-size:16px'>"
        + row(["Гейт", "Различни възли", "Пакети", "Оценка"], True) + g + "</table></body></html>")


async def build(pool, names=None) -> tuple[str, str]:
    d = await collect(pool, names)
    return render_text(d), render_html(d)
