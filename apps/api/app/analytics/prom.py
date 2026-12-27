"""Prometheus текстов формат (0.0.4) без външна библиотека. Метриките са
малко, с ограничена кардиналност (без етикет по възел/пакет) — безопасно за scrape."""
from __future__ import annotations

import math


def esc(v: object) -> str:
    return str(v).replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def render(metrics: list[tuple[str, str, str, list[tuple[dict, float]]]]) -> str:
    """metrics: [(име, тип gauge|counter, помощ, [(етикети, стойност)])]."""
    out: list[str] = []
    for name, typ, help_, samples in metrics:
        out.append(f"# HELP {name} {help_}")
        out.append(f"# TYPE {name} {typ}")
        for labels, val in samples:
            try:
                fv = float(val)
            except (TypeError, ValueError):
                continue
            if not math.isfinite(fv):
                continue
            lab = ",".join(f'{k}="{esc(v)}"' for k, v in sorted(labels.items()))
            out.append(f"{name}{{{lab}}} {fv:g}" if lab else f"{name} {fv:g}")
    return "\n".join(out) + "\n"


def guard_blocks(rows: list[dict]) -> list[tuple[dict, float]]:
    """[{guard, verdict, n}] → образци (guard, verdict); кардиналност ≤ 16×2."""
    return [({"guard": r["guard"], "verdict": r["verdict"]}, r["n"]) for r in rows]


def health_metrics(checks: list[dict], m: dict) -> list[tuple[str, str, str, list[tuple[dict, float]]]]:
    """Здраве на Гейта: състояние по проверка (0 ok, 1 warn, 2 crit) + няколко числа."""
    rank = {"ok": 0, "warn": 1, "crit": 2, "unknown": -1}
    out = [("meshgate_health_check_level", "gauge", "Състояние на проверка (0 ok, 1 warn, 2 crit, -1 неизвестно)",
            [({"check": c.get("check", "?")}, rank.get(c.get("status"), -1)) for c in checks])]
    d = m.get("disk") or {}
    if d.get("free_pct") is not None:
        out.append(("meshgate_disk_free_percent", "gauge", "Свободно място на диска, %", [({}, d["free_pct"])]))
    if m.get("db_bytes") is not None:
        out.append(("meshgate_db_size_bytes", "gauge", "Размер на базата, байтове", [({}, m["db_bytes"])]))
    age = (m.get("backup") or {}).get("age_s")
    out.append(("meshgate_backup_age_seconds", "gauge", "Възраст на последния бекъп (-1 няма)", [({}, age if age is not None else -1)]))
    return out
