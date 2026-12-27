"""Етап 4: локален суб-мост като точка — чист модел (без I/O).

Локален мост = софтуер от комплекта (MeshControl, Окото, Вигито), свързан към нашия
брокер с ЛИЧЕН акаунт: отделен за всяко копие (инсталация). Акаунтът решава доверието:
  · пише в мрежата САМО по одобрените канали (write_channels) — останалите са спрени;
  · чете всички канали или само избраните (read_channels None = всички);
  · пише свои служебни събития в nm/<продукт>/<копие>/#, чете nm/#.
Правата се записват в EMQX като списък за достъп (ACL). EMQX проверява отгоре надолу,
последното правило е „забрани всичко“.

Ограничение на EMQX: до 100 правила на потребител — затова каналите са с таван."""
from __future__ import annotations

import re

# продукти, които могат да са локален мост (софтуерът от комплекта, който говори с радио)
PRODUCTS = {
    "meshcontrol": "MeshControl",
    "mesheye": "Окото (MeshEye)",
    "vigito": "Вигито",
}
INSTANCE_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,23}$")
# Meshtastic името на канал е до 11 знака; в темата не може да има / + # и интервали
CHANNEL_RE = re.compile(r"^[^/+#\s\x00-\x1f]{1,32}$")
MAX_WRITE = 12          # 12 × 4 правила = 48
MAX_READ = 10           # 10 × 4 = 40; общо с другите < 100 (тавана на EMQX)
ROOTS = ("msh/+", "msh/+/+")      # корен с 1 или 2 нива регион (msh/EU_868, msh/EU_868/BG)
FORMATS = ("e", "json")


def username_for(product: str, instance: str) -> str:
    return f"nm-{product}-{instance}"


def clean_product(product: str) -> str:
    p = (product or "").strip().lower()
    if p not in PRODUCTS:
        raise ValueError("продукт: " + ", ".join(PRODUCTS))
    return p


def clean_instance(instance: str) -> str:
    i = (instance or "").strip().lower()
    if not INSTANCE_RE.match(i):
        raise ValueError("име на копието: 1–24 знака a-z 0-9 и тире, започва с буква или цифра")
    return i


def clean_channels(chs, limit: int, what: str) -> list[str]:
    out: list[str] = []
    for c in chs or []:
        if not isinstance(c, str) or not CHANNEL_RE.match(c.strip()):
            raise ValueError(f"невалиден канал {c!r} (без / + # и интервали, до 32 знака)")
        c = c.strip()
        if c not in out:
            out.append(c)
    if len(out) > limit:
        raise ValueError(f"{what}: най-много {limit} канала (таван на правилата в брокера)")
    return out


def _chan_topics(ch: str, tail: str) -> list[str]:
    return [f"{root}/2/{fmt}/{ch}/{tail}" for root in ROOTS for fmt in FORMATS]


def acl_rules(product: str, instance: str, write_channels: list[str],
              read_channels: list[str] | None) -> list[dict]:
    """Списъкът за достъп на личния акаунт. Ред: разрешенията, накрая „забрани всичко“.
    Пише в мрежата под всеки гейт (+), защото зад едно копие може да има няколко радиа;
    чужд доверен гейт не може да бъде подправен — класификаторът го хваща (spoofed)."""
    rules: list[dict] = [{"permission": "allow", "action": "publish", "topic": f"nm/{product}/{instance}/#"}]
    for ch in write_channels:
        rules += [{"permission": "allow", "action": "publish", "topic": t} for t in _chan_topics(ch, "+")]
    if read_channels is None:
        subs = [f"{root}/2/{fmt}/+/#" for root in ROOTS for fmt in FORMATS]
    else:
        subs = [t for ch in read_channels for t in _chan_topics(ch, "#")]
    rules += [{"permission": "allow", "action": "subscribe", "topic": t} for t in subs]
    rules.append({"permission": "allow", "action": "subscribe", "topic": "nm/#"})
    rules.append({"permission": "deny", "action": "all", "topic": "#"})
    return rules


def acl_text(rules: list[dict]) -> list[str]:
    return [f"{r['permission']} {r['action']} {r['topic']}" for r in rules]


def change_preview(old_write: list[str], new_write: list[str],
                   old_read: list[str] | None, new_read: list[str] | None) -> dict:
    """„Ще смениш X → Y“ преди „Запази“: какво се отваря и какво се затваря."""
    ow, nw = set(old_write), set(new_write)
    out = {"write_open": sorted(nw - ow), "write_close": sorted(ow - nw), "warnings": []}
    if old_read is None and new_read is not None:
        out["read"] = "all→list"
    elif old_read is not None and new_read is None:
        out["read"] = "list→all"
    elif old_read is not None and new_read is not None:
        out["read_open"] = sorted(set(new_read) - set(old_read))
        out["read_close"] = sorted(set(old_read) - set(new_read))
    if not nw:
        out["warnings"].append("no_write")        # само чете — нищо от него не влиза в мрежата
    if out["write_close"]:
        out["warnings"].append("write_closed")    # копието ще получи отказ при запис в тези канали
    return out
