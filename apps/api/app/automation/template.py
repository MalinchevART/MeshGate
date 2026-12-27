"""Безопасен шаблонен рендер (A2) — без Jinja, без eval, без достъп до обекти.

  {var}                    стойност от ПЛОСЕН речник (ключовете може да съдържат „.“, напр. param.x)
  {var|filter:arg|…}       филтри: default upper lower round trunc bytes ago

Правила:
 • непознат токен (непознато име или филтър) остава буквално в текста;
 • известно име с празна стойност (None/"") → „—“ (или `default:`);
 • `trunc:N` реже до N знака (по графеми) и добавя „…“; `bytes:N` реже до N UTF-8
   байта (никога насред символ/емоджи); `bytes` без аргумент → брой байтове;
 • `round:N` (по подразбиране 0 знака); `ago` → „преди 5 мин“ от epoch/ISO/секунди-назад.
Резултатът носи брой UTF-8 байтове и оценка на частите (200 B/част) — за mesh."""

from __future__ import annotations

import datetime as dt
import math
import re
import time
from dataclasses import dataclass, field
from typing import Any

from ..names import _graphemes, truncate_graphemes

PART_BYTES = 200
EMPTY = "—"
# „{name} ({node_id})“ при безименен възел дава „!4627815f (!4627815f)“ — второто е излишно
_DUP_ID = re.compile(r"(![0-9a-fA-F]{8}) \(\1\)")
MAX_TEMPLATE = 4000
MAX_OUT = 20000

_TOKEN = re.compile(
    r"\{([A-Za-z_][A-Za-z0-9_.]{0,63})((?:\|[a-z_]{2,12}(?::[^{}|]{0,64})?){0,6})\}")

FILTERS = ("default", "upper", "lower", "round", "trunc", "bytes", "ago")

# какво е достъпно в шаблоните (08 §2) — за UI помощта и за unknown-проверка
VAR_NAMES = (
    "long_name", "short_name", "name", "node_id", "hw_model", "role", "text", "channel",
    "hops", "snr", "rssi", "gateway_name", "bridge", "battery", "voltage", "temperature",
    "channel_util", "lat", "lng", "maps_url", "zone", "rule_name", "value", "threshold",
    "nodes_online", "time", "date", "chat_user",
    # допълнения за паритет със старите известия и за събитията
    "topic", "severity", "node", "origin", "gateway", "kind", "metric", "digest_daily",
    "digest_weekly", "link", "weekly_report",
)


@dataclass
class Rendered:
    text: str
    bytes: int
    parts: int
    unknown: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"text": self.text, "bytes": self.bytes, "chars": len(self.text),
                "parts": self.parts, "unknown": self.unknown, "part_bytes": PART_BYTES}


def utf8_len(s: str) -> int:
    return len(s.encode("utf-8", "replace"))


def parts_estimate(nbytes: int) -> int:
    """Груба оценка (без префикс „1/3“): ceil(байтове/200); празният текст → 0."""
    return 0 if nbytes <= 0 else math.ceil(nbytes / PART_BYTES)


def _fmt_num(v: float) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    if math.isnan(v) or math.isinf(v):
        return EMPTY
    s = f"{v:.2f}".rstrip("0").rstrip(".")
    return s or "0"


def _to_str(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "да" if v else "не"
    if isinstance(v, (int, float)):
        return _fmt_num(v)
    return str(v)


def _as_float(v: Any) -> float | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v).strip().rstrip("%"))
    except (TypeError, ValueError):
        return None


def human_ago(delta_s: float) -> str:
    if delta_s < 0:
        delta_s = 0
    if delta_s < 45:
        return "току-що"
    m = delta_s / 60
    if m < 60:
        return f"преди {round(m)} мин"
    h = m / 60
    if h < 48:
        return f"преди {round(h)} ч"
    return f"преди {round(h / 24)} д"


def _ago(v: Any, now: float) -> str | None:
    if v in (None, ""):
        return None
    f = _as_float(v)
    if f is not None:
        # >1e9 е epoch (секунди); по-малко → „секунди назад“
        return human_ago(now - f if f > 1e9 else f)
    try:
        d = dt.datetime.fromisoformat(str(v).replace("Z", "+00:00"))
        if d.tzinfo is None:
            d = d.replace(tzinfo=dt.timezone.utc)
        return human_ago(now - d.timestamp())
    except ValueError:
        return None


def _apply(name: str, arg: str | None, v: Any, now: float) -> tuple[bool, Any]:
    """→ (известен филтър, нова стойност)."""
    if name == "default":
        return True, (arg if v in (None, "") else v)
    if v is None or v == "":
        return name in FILTERS, v
    if name == "upper":
        return True, _to_str(v).upper()
    if name == "lower":
        return True, _to_str(v).lower()
    if name == "round":
        f = _as_float(v)
        try:
            nd = int(arg) if arg not in (None, "") else 0
        except ValueError:
            nd = 0
        nd = max(0, min(nd, 6))
        if f is None or not math.isfinite(f):      # „nan“/„inf“ от ефира не бива да гърмят
            return True, v
        r = round(f, nd)
        return True, (int(r) if nd == 0 else r)
    if name == "trunc":
        try:
            n = int(arg or "")
        except ValueError:
            return False, v
        s = _to_str(v)
        # режем по графеми (никога насред емоджи/комбиниращ знак)
        gl = list(_graphemes(s))
        if n < 0:
            return False, v
        if len(gl) <= n:
            return True, s
        return True, "".join(gl[:n]) + "…"
    if name == "bytes":
        s = _to_str(v)
        if arg in (None, ""):
            return True, utf8_len(s)
        try:
            n = int(arg)
        except ValueError:
            return False, v
        if n < 0:
            return False, v
        return True, truncate_graphemes(s, n) or ""
    if name == "ago":
        r = _ago(v, now)
        return True, (r if r is not None else v)
    return False, v


def render(template: str, vars: dict[str, Any], now: float | None = None) -> Rendered:
    """Основният рендер. `vars` е плосък речник; никога не хвърля при лош вход."""
    tpl = str(template or "")[:MAX_TEMPLATE]
    t_now = time.time() if now is None else now
    unknown: list[str] = []

    def sub(m: re.Match) -> str:
        name, chain = m.group(1), m.group(2)
        if name not in vars:
            unknown.append(m.group(0))
            return m.group(0)
        val: Any = vars[name]
        if chain:
            for f in chain[1:].split("|"):
                fname, sep, farg = f.partition(":")
                known, val = _apply(fname, farg if sep else None, val, t_now)
                if not known:
                    unknown.append(m.group(0))
                    return m.group(0)
        s = _to_str(val)
        return s if s != "" else EMPTY

    out = _DUP_ID.sub(r"\1", _TOKEN.sub(sub, tpl))[:MAX_OUT]
    n = utf8_len(out)
    return Rendered(out, n, parts_estimate(n), unknown)


def tokens(template: str) -> list[str]:
    """Всички {токени} в шаблона (за валидация/помощ)."""
    return [m.group(0) for m in _TOKEN.finditer(str(template or ""))]
