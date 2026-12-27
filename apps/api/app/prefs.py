"""Потребителски предпочитания (език, палитра, облик, начална страница, известия) и
системни стойности по подразбиране за нови потребители. Чисти функции — unit тестове."""
from __future__ import annotations

import re

LANGS = ("bg", "en")
PALETTES = ("nm-dark", "warm", "light", "contrast", "cold")
LOOK_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
TEXT_SIZES = ("small", "normal", "large", "xl")
NOTIFY_KEYS = ("critical", "anomalies", "digest", "sound")
# Е1ж: нагласяемо табло — подредба по облик: ред, размер (q=¼, t=⅓, h=½, f=цяла), скрити
DASH_SIZES = ("q", "t", "h", "w", "f")
# Е1ж „Живият език“: колко движение (пълно / спокойно / изключено) и колко обяснения (начинаещ / опитен)
MOTIONS = ("auto", "full", "calm", "off")   # auto = като Windows („намалено движение“ → спокойно); full = живо винаги
EXPLAINS = ("beginner", "expert")
_DASH_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")


_PANO_KEY = re.compile(r"^(core|g:[A-Za-z0-9!_.:-]{1,64}|b:[A-Za-z0-9_.:-]{1,64})$")


def sanitize_pano(raw) -> dict:
    """Е1ж: закачени обекти на Панорамата {ключ: [x, y]} — x, y са дял от ширината/височината (0..1).
    Невалиден ключ/стойност се ИЗПУСКА (не проваля целия запис — иначе всяко следващо закачане тихо се губи);
    пазят се първите 300 валидни. Не-речник → ValueError."""
    if not isinstance(raw, dict):
        raise ValueError("pano")
    out: dict = {}
    for k, v in raw.items():
        if len(out) >= 300:
            break
        if (not isinstance(k, str) or not _PANO_KEY.match(k) or not isinstance(v, (list, tuple)) or len(v) != 2
                or not all(isinstance(x, (int, float)) and not isinstance(x, bool) and 0 <= x <= 1 for x in v)):
            continue
        out[k] = [round(float(v[0]), 4), round(float(v[1]), 4)]
    return out


_HUB_KEY = re.compile(r"^[a-z][a-z0-9_]{0,23}$")


def sanitize_hub(raw) -> dict:
    """Местата на квадратчетата в хъба на „Интеграции“ {id: [x, y]} — дял от ширината/височината (0..1); лошото се изпуска."""
    if not isinstance(raw, dict):
        raise ValueError("hub")
    return {k: [round(float(v[0]), 4), round(float(v[1]), 4)] for k, v in list(raw.items())[:60]
            if isinstance(k, str) and _HUB_KEY.match(k) and isinstance(v, (list, tuple)) and len(v) == 2
            and all(isinstance(x, (int, float)) and not isinstance(x, bool) and 0 <= x <= 1 for x in v)}


def sanitize_dash(raw) -> dict:
    """{облик: {order: [id], size: {id: q|t|h|w|f}, hidden: [id]}} — до 4 облика, до 40 карти; иначе ValueError."""
    if not isinstance(raw, dict) or len(raw) > 4:
        raise ValueError("dash")
    out: dict = {}
    for look, lay in raw.items():
        if not isinstance(look, str) or not LOOK_RE.match(look) or not isinstance(lay, dict):
            raise ValueError("dash")
        order, size, hidden = lay.get("order", []), lay.get("size", {}), lay.get("hidden", [])
        if (not isinstance(order, list) or len(order) > 40 or not isinstance(hidden, list) or len(hidden) > 40
                or not isinstance(size, dict) or len(size) > 40):
            raise ValueError("dash")
        if not all(isinstance(x, str) and _DASH_ID.match(x) for x in order + hidden):
            raise ValueError("dash")
        if len(set(order)) != len(order) or len(set(hidden)) != len(hidden):
            raise ValueError("dash")
        if not all(isinstance(k, str) and _DASH_ID.match(k) and v in DASH_SIZES for k, v in size.items()):
            raise ValueError("dash")
        out[look] = {"order": order, "size": size, "hidden": hidden}
    return out
SYSTEM_DEFAULTS = {"language": "bg", "palette": "nm-dark", "look": "noc", "timezone": "Europe/Sofia"}


def sanitize_prefs(raw: dict) -> dict:
    """Връща само валидните полета; непознатото се хвърля (ValueError при лоша стойност)."""
    out: dict = {}
    if "language" in raw:
        if raw["language"] not in LANGS:
            raise ValueError("language")
        out["language"] = raw["language"]
    if "palette" in raw:
        if raw["palette"] not in PALETTES:
            raise ValueError("palette")
        out["palette"] = raw["palette"]
    if "look" in raw:
        if not isinstance(raw["look"], str) or not LOOK_RE.match(raw["look"]):
            raise ValueError("look")
        out["look"] = raw["look"]
    if "start_page" in raw:
        sp = raw["start_page"]
        if not isinstance(sp, str) or not re.match(r"^/[a-z0-9/_:-]{0,60}$", sp):
            raise ValueError("start_page")
        out["start_page"] = sp
    if "text_size" in raw:
        if raw["text_size"] not in TEXT_SIZES:
            raise ValueError("text_size")
        out["text_size"] = raw["text_size"]
    if "viz" in raw:
        v = raw["viz"]
        if (not isinstance(v, dict) or len(v) > 100 or not all(
                isinstance(k, str) and re.match(r"^[a-z0-9][a-z0-9_.-]{0,48}$", k)
                and isinstance(x, str) and re.match(r"^[a-z0-9_-]{1,32}$", x) for k, x in v.items())):
            raise ValueError("viz")
        out["viz"] = v
    if "dash" in raw:
        out["dash"] = sanitize_dash(raw["dash"])
    if "pano" in raw:
        out["pano"] = sanitize_pano(raw["pano"])
    if "hub" in raw:
        out["hub"] = sanitize_hub(raw["hub"])
    if "motion" in raw:
        if raw["motion"] not in MOTIONS:
            raise ValueError("motion")
        out["motion"] = raw["motion"]
    if "explain" in raw:
        if raw["explain"] not in EXPLAINS:
            raise ValueError("explain")
        out["explain"] = raw["explain"]
    if "notifications" in raw:
        n = raw["notifications"]
        if not isinstance(n, dict):
            raise ValueError("notifications")
        out["notifications"] = {k: bool(n[k]) for k in NOTIFY_KEYS if k in n}
    return out


def effective_prefs(defaults: dict, user_prefs: dict | None) -> dict:
    """Системните по подразбиране, презаписани от личните."""
    base = {k: defaults.get(k, v) for k, v in SYSTEM_DEFAULTS.items() if k != "timezone"}
    base.update({"start_page": "/dashboard", "text_size": "normal", "viz": {}, "dash": {}, "pano": {}, "hub": {}, "motion": "auto", "explain": "beginner", "notifications": {"critical": True, "anomalies": True,
                                                              "digest": False, "sound": False}})
    for k, v in (user_prefs or {}).items():
        base[k] = v
    return base
