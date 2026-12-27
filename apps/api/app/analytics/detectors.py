"""Ф7b: детектори на аномалии — ЧИСТИ функции върху снимка на събирача (collector.snapshot)
и редове от SQL. Всеки детектор има праг в settings 'analytics.thresholds' (слят с
DEFAULTS; боклучиви/извън-граници стойности падат към подразбиращата се), обяснение
на български и виновник (culprit). Текстът носи заместител {who}, който engine-ът
попълва с „Име (!id)" — детекторите не правят I/O.

Дедуп: (kind, subject); авто-затваряне след тих период (plan_anomalies)."""
from __future__ import annotations

import math
import time
import statistics
from dataclasses import dataclass, field
from typing import Any, Sequence

KINDS = ("flood", "misconfig_gw", "spoof", "gateway_silent", "bridge_degraded", "unknown_port", "noisy_node")
# Видове от измервателния уред (app/measure): AnalyticsEngine не ги пипа и не ги затваря
EXTERNAL_KINDS = ("gateway_deaf",)
ALL_KINDS = KINDS + EXTERNAL_KINDS

# (по подразбиране, минимум, максимум) — извън границите се връща подразбиращото се
BOUNDS: dict[str, tuple[float, float, float]] = {
    "window_s": (300, 60, 3600),
    "flood_min_pkts": (40, 5, 100000),          # отделни пакета на подател за прозореца
    "flood_z": (3.0, 1.0, 50.0),
    "flood_nobase_mult": (3.0, 1.0, 50.0),      # без история — праг ×N
    "baseline_min_hours": (6, 1, 168),          # колко активни часа правят „история"
    "repeat_text_min": (8, 3, 10000),           # един и същ текст от един подател
    "nodeinfo_storm_min": (6, 2, 10000),        # NodeInfo пакета от подател за прозореца
    "mis_min_pkts": (30, 5, 100000),            # минимум копия на гейта в прозореца
    "mis_via_mqtt_share": (0.5, 0.05, 1.0),
    "mis_regions": (3, 2, 50),
    "mis_chan_share": (0.3, 0.05, 1.0),
    "mis_loop_share": (0.2, 0.02, 1.0),
    "mis_skew_s": (300, 30, 86400),
    "mis_nohop_share": (0.95, 0.5, 1.0),
    "silent_n_times": (5.0, 2.0, 100.0),        # праг = N × обичайния интервал
    "silent_min_gap_s": (300, 60, 86400),
    "silent_min_history": (20, 5, 1440),        # активни минути за 24 ч
    "bridge_drop_ratio": (0.25, 0.01, 0.9),
    "bridge_min_rate": (30, 5, 1000000),        # съобщения/10 мин в базата
    "quiet_s": (600, 60, 86400),                # тих период до авто-затваряне
    "pubkey_hold_h": (24, 1, 720),
    "resolve_cooldown_s": (1800, 0, 86400),     # след ръчно затваряне няма нов ред толкова време
    # Е1 т.3 „шумен възел“: праговете са ОТНОСИТЕЛНИ — спрямо медианата на всички чути възли за последния час
    "noisy_warn_mult": (3.0, 1.5, 100.0),       # жълто: над N× медианата за часа …
    "noisy_warn_rate": (2.0, 0.1, 1000.0),      # … и поне толкова пакета/мин
    "noisy_stop_mult": (6.0, 2.0, 200.0),       # спиране: последните 5 мин над N× медианата …
    "noisy_stop_rate": (4.0, 0.2, 1000.0),      # … и поне толкова пакета/мин през тези 5 мин
    "noisy_min_nodes": (5, 3, 10000),           # под толкова чути възли медианата не значи нищо
}
DEFAULTS = {k: v[0] for k, v in BOUNDS.items()}
SETTINGS_KEY = "analytics.thresholds"


def thresholds(cfg: Any) -> dict:
    out = dict(DEFAULTS)
    out["disabled"] = []
    if not isinstance(cfg, dict):
        return out
    for k, (dflt, lo, hi) in BOUNDS.items():
        v = cfg.get(k)
        if v is None or isinstance(v, bool):
            continue
        try:
            fv = float(v)
        except (TypeError, ValueError):
            continue
        if math.isfinite(fv) and lo <= fv <= hi:
            out[k] = fv
    dis = cfg.get("disabled")
    if isinstance(dis, list):
        out["disabled"] = [d for d in dis if d in KINDS]
    return out


@dataclass
class Finding:
    kind: str
    subject: str
    score: float
    window_s: int
    explain: str                       # с {who}
    culprit: dict                      # {type: node|gateway|bridge, id}
    details: dict = field(default_factory=dict)


def baseline_stats(hourly: Sequence[int], slots: int = 168) -> dict | None:
    """hourly = броячите на ЧАСОВЕТЕ с данни (≤slots); липсващите часове са 0.
    Празно → None (няма история)."""
    if not hourly:
        return None
    xs = list(hourly)[:slots] + [0] * max(slots - len(hourly), 0)
    mean = sum(xs) / len(xs)
    var = sum((x - mean) ** 2 for x in xs) / len(xs)
    return {"mean": mean, "std": math.sqrt(var), "active_hours": sum(1 for x in hourly if x > 0)}


def zscore(rate_h: float, base: dict) -> float:
    """z срещу 7-дневната часова база; знаменателят е с под: поне 50% от средното и ≥1/ч,
    за да не дава безкрайни z при почти постоянна база."""
    den = max(base["std"], 0.5 * base["mean"], 1.0)
    return (rate_h - base["mean"]) / den


# ------------------------------------------------------------------ flood ----
def detect_flood(snap: dict, baselines: dict, th: dict) -> list[Finding]:
    win = int(snap["window_s"])
    out: list[Finding] = []
    for node, a in snap["senders"].items():
        n = a["n"]
        reasons: list[dict] = []
        score = 0.0
        rate_h = n * 3600.0 / win
        if n >= th["flood_min_pkts"]:
            base = baselines.get(node)
            if base and base["active_hours"] >= th["baseline_min_hours"]:
                z = zscore(rate_h, base)
                if z > th["flood_z"]:
                    reasons.append({"code": "volume", "n": n, "rate_h": round(rate_h, 1), "z": round(z, 1),
                                    "baseline_mean_h": round(base["mean"], 1)})
                    score = max(score, z)
            elif n >= th["flood_min_pkts"] * th["flood_nobase_mult"]:
                reasons.append({"code": "volume", "n": n, "rate_h": round(rate_h, 1), "z": None,
                                "baseline": "няма история"})
                score = max(score, n / th["flood_min_pkts"])
        for h, c in a["texts"].items():
            if c >= th["repeat_text_min"]:
                reasons.append({"code": "repeat_text", "count": c, "text": a["sample"].get(h, "")})
                score = max(score, c / th["repeat_text_min"] * 3)
        if a["nodeinfo"] >= th["nodeinfo_storm_min"]:
            reasons.append({"code": "nodeinfo_storm", "count": a["nodeinfo"]})
            score = max(score, a["nodeinfo"] / th["nodeinfo_storm_min"] * 3)
        if not reasons:
            continue
        parts = []
        for r in reasons:
            if r["code"] == "volume":
                z = f", z={r['z']}" if r["z"] is not None else ""
                base = (f" при обичайни ≈{r['baseline_mean_h']}/ч" if "baseline_mean_h" in r
                        else " (без история за сравнение)")
                parts.append(f"{r['n']} пакета за {win // 60} мин (≈{r['rate_h']}/ч{base}{z})")
            elif r["code"] == "repeat_text":
                parts.append(f"един и същ текст „{r['text']}“ {r['count']} пъти")
            else:
                parts.append(f"{r['count']} NodeInfo пакета (буря от представяния)")
        via = sorted(a["gws"].items(), key=lambda x: -x[1])[:3]
        out.append(Finding(
            "flood", node, round(score, 2), win,
            "Възел {who} наводнява мрежата: " + "; ".join(parts) + ".",
            {"type": "node", "id": node},
            {"reasons": reasons, "packets": n, "via_gateways": [{"gateway_id": g, "packets": c} for g, c in via]}))
    return out


# ----------------------------------------------------------- misconfig_gw ----
def detect_misconfig_gw(snap: dict, th: dict) -> list[Finding]:
    win = int(snap["window_s"])
    out: list[Finding] = []
    for gw, g in snap["gateways"].items():
        n = g["n"]
        if n < th["mis_min_pkts"]:
            continue
        reasons: list[dict] = []
        weights = {"via_mqtt": 2.0, "regions": 2.0, "channel": 2.0, "loop": 3.0, "clock": 1.5, "no_hop": 0.5}
        score = 0.0
        sh = g["via_mqtt"] / n
        if sh >= th["mis_via_mqtt_share"]:
            reasons.append({"code": "via_mqtt", "share": round(sh, 2), "n": g["via_mqtt"],
                            "text": f"{round(sh * 100)}% от пакетите му са през MQTT (качва чужди пакети обратно — re-uplink)"})
            score += weights["via_mqtt"] * (1 + sh)
        regs = [r for r, c in g["regions"].items() if c >= 2]
        if len(regs) >= th["mis_regions"]:
            reasons.append({"code": "regions", "regions": sorted(regs)[:8],
                            "text": f"публикува в {len(regs)} региона ({', '.join(sorted(regs)[:5])})"})
            score += weights["regions"]
        if g["chan_cmp"] >= 10 and g["chan_mm"] / g["chan_cmp"] >= th["mis_chan_share"]:
            reasons.append({"code": "channel", "n": g["chan_mm"], "examples": g["chan_pairs"],
                            "text": f"каналът в темата ≠ каналът в плика при {g['chan_mm']} пакета ({', '.join(g['chan_pairs'][:2])})"})
            score += weights["channel"]
        if g["loops"] >= 10 and g["loops"] / n >= th["mis_loop_share"]:
            reasons.append({"code": "loop", "n": g["loops"],
                            "text": f"{g['loops']} пакета пристигат повторно от същото ухо (цикъл)"})
            score += weights["loop"] * (1 + g["loops"] / n)
        if len(g["skews"]) >= 5:
            med = statistics.median(abs(x) for x in g["skews"])
            if med > th["mis_skew_s"]:
                reasons.append({"code": "clock", "median_skew_s": round(med),
                                "text": f"часовникът му е изместен с ≈{round(med / 60)} мин (rx_time срещу получаване)"})
                score += weights["clock"]
        if g["no_hop"] / n >= th["mis_nohop_share"]:
            reasons.append({"code": "no_hop", "share": round(g["no_hop"] / n, 2),
                            "text": "пакетите му нямат hop_start (много стар фърмуер)"})
            score += weights["no_hop"]
        if not reasons:
            continue
        out.append(Finding(
            "misconfig_gw", gw, round(score, 2), win,
            "Гейтът {who} изглежда зле настроен: " + "; ".join(r["text"] for r in reasons) + ".",
            {"type": "gateway", "id": gw},
            {"reasons": reasons, "packets": n}))
    return out


# ------------------------------------------------------------------ spoof ----
def detect_spoof(snap: dict, pubkey_rows: Sequence[dict], th: dict) -> list[Finding]:
    """snap["conflicts"]: един (from,id) с различен payload; pubkey_rows: възли със смяна на
    ключа в последните pubkey_hold_h часа [{node_id, first_fp, fp, changed_ts}] (Ф6 TOFU)."""
    win = int(snap["window_s"])
    by: dict[str, dict] = {}
    for c in snap["conflicts"]:
        d = by.setdefault(c["node"], {"conflicts": 0, "examples": [], "gateways": set()})
        d["conflicts"] += 1
        d["gateways"].update(c.get("gateways") or [])
        if len(d["examples"]) < 3:
            d["examples"].append(c["packet_id"])
    out: dict[str, Finding] = {}
    for node, d in by.items():
        out[node] = Finding(
            "spoof", node, round(3 + min(d["conflicts"], 10) * 0.3, 2), win,
            f"Възел {{who}}: {d['conflicts']} пакета с еднакъв номер, но РАЗЛИЧНО съдържание — "
            "подправяне на подател или повредена препратка.",
            {"type": "node", "id": node},
            {"packet_conflicts": {"count": d["conflicts"], "packet_ids": d["examples"],
                                  "gateways": sorted(d["gateways"])[:6]}})
    for r in pubkey_rows:
        node = r["node_id"]
        txt = (f"Възел {{who}} смени публичния си ключ (първият видян: {str(r.get('first_fp'))[:8]}…, "
               f"сега: {str(r.get('fp'))[:8]}…) — нов хардуер, нулиране или подмяна на самоличността.")
        pk = {"first_fp": r.get("first_fp"), "fp": r.get("fp"), "changed_ts": r.get("changed_ts")}
        if node in out:
            f = out[node]
            f.score = round(max(f.score, 4.0) + 1.0, 2)
            f.explain = f.explain + " " + txt
            f.details["pubkey_change"] = pk
        else:
            out[node] = Finding("spoof", node, 4.0, win, txt, {"type": "node", "id": node},
                                {"pubkey_change": pk})
    return list(out.values())


# --------------------------------------------------------- gateway_silent ----
def detect_gateway_silent(rows: Sequence[dict], th: dict, now: float) -> list[Finding]:
    """rows: собствени гейтове [{gateway_id, last_ts (epoch), rhythm_s, active_min}].
    Мълчание = пауза > max(N × обичайния интервал, silent_min_gap_s); без история
    (active_min < silent_min_history) няма ритъм → няма аларма."""
    out: list[Finding] = []
    for r in rows:
        rhythm, last = r.get("rhythm_s"), r.get("last_ts")
        if rhythm is None or last is None or r.get("active_min", 0) < th["silent_min_history"]:
            continue
        thr = max(rhythm * th["silent_n_times"], th["silent_min_gap_s"])
        silent = now - last
        if silent > thr:
            out.append(Finding(
                "gateway_silent", r["gateway_id"], round(silent / thr, 2), 86400,
                f"Собственият гейт {{who}} мълчи {round(silent / 60)} мин, а обичайно се чува на всеки "
                f"≈{max(round(rhythm / 60, 1), 1.0)} мин (праг {round(thr / 60)} мин).",
                {"type": "gateway", "id": r["gateway_id"]},
                {"silent_s": round(silent), "rhythm_s": round(rhythm), "threshold_s": round(thr),
                 "last_heard_ts": last}))
    return out


# -------------------------------------------------------- bridge_degraded ----
def detect_bridge_degraded(rows: Sequence[dict], th: dict) -> list[Finding]:
    """rows: [{bridge_id, name, current (съобщ. за последните 10 мин), baseline (медиана на
    10-мин кошове за предходните 24 ч), base_buckets (кошове с трафик)}]."""
    out: list[Finding] = []
    for r in rows:
        base, cur = r["baseline"], r["current"]
        if base < th["bridge_min_rate"] or r.get("base_buckets", 0) < 6:
            continue
        if cur < base * th["bridge_drop_ratio"]:
            pct = round(100.0 * (1 - cur / base))
            out.append(Finding(
                "bridge_degraded", r["bridge_id"], round(base / max(cur, 1), 2), 600,
                f"Мостът {{who}} получава {cur} съобщ. за 10 мин при обичайни ≈{round(base)} (−{pct}%).",
                {"type": "bridge", "id": r["bridge_id"], "name": r.get("name")},
                {"current": cur, "baseline": round(base, 1), "drop_pct": pct}))
    return out


# ------------------------------------------------------------ unknown_port ----
def detect_unknown_port(snap: dict, now: float) -> list[Finding]:
    """№26: непознат portnum. Една аномалия на порт, жива през цялото UTC-денонощие, в което е
    виждан; на следващия ден авто-затваряне (quiet_s) и — ако се появи пак — нов епизод (не спам)."""
    today = time.strftime("%Y-%m-%d", time.gmtime(now))
    out: list[Finding] = []
    for u in snap.get("unknown_ports", []):
        if u.get("day") != today or u.get("count", 0) < 1:
            continue
        out.append(Finding(
            "unknown_port", str(u["port"]), float(u["count"]), 86400,
            f"Непознат порт {u['port']}: {u['count']} пакета днес (общо {u['total']}) — "
            f"нов фърмуер или чужд протокол; таблицата на портовете не го знае.",
            {"type": "port", "id": str(u["port"]), "name": f"порт {u['port']}"},
            {"port": u["port"], "count_today": u["count"], "total": u["total"], "nodes": u.get("nodes", []),
             "gateways": u.get("gateways", []), "first_ts": u.get("first_ts"), "last_ts": u.get("last_ts")}))
    return out


# ------------------------------------------------------------ жизнен цикъл ----
def plan_anomalies(active: dict, findings: Sequence[Finding], recent_manual: set,
                   last_ts: dict, now: float, th: dict) -> dict:
    """active: {(kind,subject): {id,status}} (open|ack); recent_manual: {(kind,subject)} ръчно
    затворени в последните resolve_cooldown_s; last_ts: {(kind,subject): epoch на последното
    засичане}. → {insert:[Finding], update:[(id, Finding)], resolve:[id], suppressed:[key]}."""
    insert, update, suppressed = [], [], []
    seen = set()
    for f in findings:
        key = (f.kind, f.subject)
        seen.add(key)
        row = active.get(key)
        if row is not None:
            update.append((row["id"], f))
        elif key in recent_manual:
            suppressed.append(key)
        else:
            insert.append(f)
    resolve = [row["id"] for key, row in active.items()
               if key not in seen and now - last_ts.get(key, 0) >= th["quiet_s"]]
    return {"insert": insert, "update": update, "resolve": resolve, "suppressed": suppressed}


def detect_noisy(snap_h: dict, snap_5: dict, th: dict, only_test: bool = False) -> list[Finding]:
    """Е1 т.3: шумен възел — прагът е динамичен: медианата на пакетите на всички чути за часа възли.
    жълто (level=warn): за часа > noisy_warn_mult × медианата и ≥ noisy_warn_rate пакета/мин;
    спиране (level=stop): последните 5 мин > noisy_stop_mult × медианата (на минута) и ≥ noisy_stop_rate/мин.
    Спирането само ПРЕДЛАГА филтър в наблюдение (engine го създава); „Спира наистина“ е ръчно, от админ."""
    from ..testnet.catalog import is_test_id      # тестовата мрежа не влиза в медианата и не получава авто-филтри
    # only_test=True: само тестовата мрежа (точка 8 на тестовата мрежа) — същите прагове, отделна медиана
    hour = {n: a["n"] for n, a in (snap_h.get("senders") or {}).items() if a.get("n", 0) > 0 and is_test_id(n) == only_test}
    if len(hour) < th["noisy_min_nodes"]:
        return []
    med = statistics.median(hour.values())                # пакета за часа на „средния“ възел
    win_h = max(60.0, float(snap_h.get("span_s") or snap_h.get("window_s") or 3600)) / 60.0   # реално покритите минути
    win_5 = max(60.0, float(snap_5.get("span_s") or snap_5.get("window_s") or 300)) / 60.0
    if win_h < 15:                                         # след рестарт: под 15 мин данни медианата лъже
        return []
    med_rate = med / win_h                                 # пакета/мин на „средния“ възел
    out: list[Finding] = []
    five = snap_5.get("senders") or {}
    for node, n in hour.items():
        rate_h = n / win_h
        n5 = (five.get(node) or {}).get("n", 0)
        rate_5 = n5 / win_5
        stop = rate_5 >= th["noisy_stop_rate"] and rate_5 > th["noisy_stop_mult"] * med_rate
        warn = rate_h >= th["noisy_warn_rate"] and n > th["noisy_warn_mult"] * med
        if not (stop or warn):
            continue
        ratio = (rate_5 if stop else rate_h) / med_rate if med_rate > 0 else 0.0
        level = "stop" if stop else "warn"
        if stop:
            explain = (f"{{who}} праща {rate_5:.1f} пакета/мин през последните 5 мин — {ratio:.0f}× повече от "
                       f"обичайния възел ({med_rate:.2f}/мин). Предложен е филтър „спри възела“ — в наблюдение: "
                       "брои, но не спира, докато админ не реши „Спира наистина“.")
        else:
            explain = (f"{{who}} е пратил {n} пакета за час ({rate_h:.1f}/мин) — {ratio:.0f}× повече от "
                       f"обичайния възел ({med:.0f} за час). Погледни го; спри го, ако решиш.")
        via = sorted((snap_h["senders"][node].get("gws") or {}).items(), key=lambda x: -x[1])[:3]
        out.append(Finding(
            kind="noisy_node", subject=node, window_s=300 if stop else int(win_h * 60),
            score=round((120.0 + ratio) if stop else min(99.0, 20.0 + ratio * 5.0), 1),
            explain=explain, culprit={"type": "node", "id": node},
            details={"level": level, "n_1h": n, "n_5m": n5, "rate_1h": round(rate_h, 2), "rate_5m": round(rate_5, 2),
                     "median_1h": med, "median_rate": round(med_rate, 3), "ratio": round(ratio, 1), "nodes": len(hour),
                     "via": [g for g, _ in via],
                     "thresholds": {k: th[k] for k in ("noisy_warn_mult", "noisy_warn_rate", "noisy_stop_mult", "noisy_stop_rate")}},
        ))
    return out
