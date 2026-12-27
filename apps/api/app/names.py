"""Ф0b: имена на възлите — учене (регистър + история) и показване.

Регистърът и историята се водят по ПОДАТЕЛЯ (MeshPacket.from), никога по
гейта от MQTT темата (N1). Тук е логиката за запис; нормализацията на
Unicode/качеството е в същия модул (стъпка 4), а NameResolver — по-долу."""

import asyncio
import logging
import re
import unicodedata

log = logging.getLogger("meshgate.names")

LONG_MAX_BYTES = 39    # nanopb max_size:40 (39 B + NUL); 24 B от проучването се оказа грешно — 10 от 48 реални имена са над 24 B
SHORT_MAX_BYTES = 4    # short > 4 B -> флаг (quality=suspicious)
# Имена по подразбиране на firmware-а: "Meshtastic a1b2" (последните 4 hex на
# node номера). ЕВРИСТИКА: потребител може да е кръстил възела така нарочно.
DEFAULT_LONG_RE = re.compile(r"^meshtastic [0-9a-f]{4}$", re.I)
QUALITIES = ("ok", "default", "oversize", "suspicious", "unknown")

_ZWJ = "\u200d"


def _emojiish(ch: str) -> bool:
    cp = ord(ch)
    return (cp >= 0x1F000 or 0x2190 <= cp <= 0x2BFF or cp == 0xFE0F
            or unicodedata.category(ch) == "So")


def normalize_name(raw: str | None) -> tuple[str | None, bool]:
    """NFC + махане на контролни / bidi / zero-width символи (Cc, Cf, Zl, Zp),
    без ZWJ между емоджи (U+200D свързва семейства/професии). Връща
    (чисто име | None, dirty): dirty=True ако е махнато нещо от СУРОВОТО
    (бидирекционно пренареждане и невидими символи са класически подправени
    имена). Суровото се пази отделно в node_names_history."""
    if raw is None:
        return None, False
    s = unicodedata.normalize("NFC", raw)
    out: list[str] = []
    dirty = False
    n = len(s)
    for i, ch in enumerate(s):
        cat = unicodedata.category(ch)
        if ch == _ZWJ:
            if 0 < i < n - 1 and _emojiish(s[i - 1]) and _emojiish(s[i + 1]):
                out.append(ch)
                continue
            dirty = True
            continue
        if cat in ("Cc", "Cf", "Zl", "Zp", "Cs", "Co", "Cn"):
            dirty = True
            continue
        out.append(ch)
    clean = "".join(out).strip()
    return (clean or None), dirty


def name_bytes(s: str | None) -> int:
    return len(s.encode("utf-8")) if s else 0


def _graphemes(s: str):
    """Опростено разбиване на графемни клъстери: базов символ + следващи
    комбиниращи (M*), вариационни селектори, тон на кожата и ZWJ-свързани."""
    cluster = ""
    join_next = False
    for ch in s:
        cat = unicodedata.category(ch)
        extend = (cat in ("Mn", "Me", "Mc") or 0x1F3FB <= ord(ch) <= 0x1F3FF
                  or ch == _ZWJ or ord(ch) == 0xFE0F)
        if cluster and (extend or join_next):
            cluster += ch
            join_next = ch == _ZWJ
        else:
            if cluster:
                yield cluster
            cluster = ch
            join_next = False
    if cluster:
        yield cluster


def truncate_graphemes(s: str | None, max_bytes: int) -> str | None:
    """Реже по ГРАФЕМИ до `max_bytes` UTF-8 байта (никога насред емоджи)."""
    if s is None:
        return None
    out, used = [], 0
    for g in _graphemes(s):
        b = len(g.encode("utf-8"))
        if used + b > max_bytes:
            break
        out.append(g)
        used += b
    return "".join(out)


def classify_name(long_name: str | None, short_name: str | None,
                  dirty: bool = False) -> str:
    """ok | default | oversize | suspicious | unknown (08 §4).
    Приоритет: suspicious (невидими/bidi символи, short > 4 B) > oversize
    (long > 39 B) > default (евристика "Meshtastic xxxx") > ok."""
    if not long_name and not short_name:
        return "unknown"
    if dirty or name_bytes(short_name) > SHORT_MAX_BYTES:
        return "suspicious"
    if name_bytes(long_name) > LONG_MAX_BYTES:
        return "oversize"
    if long_name and DEFAULT_LONG_RE.match(long_name):
        return "default"
    return "ok"


async def learn_user(conn, node_id: str, user: dict, source: str,
                     gateway_id: str | None = None, at=None) -> dict:
    """Записва наблюдавано име (NODEINFO / MAP_REPORT) за `node_id`.

    - node_registry: текущото НОРМАЛИЗИРАНО име (COALESCE — по-бедният пакет
      не трие) + name_quality / long_name_bytes
    - node_names_history: период на (long, short) със СУРОВИТЕ имена;
      повторение увеличава seen_count/last_seen, смяна затваря отворения
      период и отваря нов.

    `at` — кога наистина е чуто (препрочитане на стари пакети); None = сега."""
    node_id = node_id.lower()
    raw_l, raw_s = user.get("long_name"), user.get("short_name")
    new_l, dirty_l = normalize_name(raw_l)
    new_s, dirty_s = normalize_name(raw_s)
    prev = await conn.fetchrow(
        "SELECT long_name, short_name, pubkey_fp, first_seen FROM node_registry"
        " WHERE node_id = $1", node_id)
    cur_l = new_l if new_l is not None else (prev and prev["long_name"])
    cur_s = new_s if new_s is not None else (prev and prev["short_name"])
    quality = classify_name(cur_l, cur_s, dirty=dirty_l or dirty_s)
    # Ф11: промяна, която автоматизацията (node.renamed / node.identity_changed) следи
    new_fp = user.get("pubkey_fp")
    info = {
        "renamed": bool(prev and (prev["long_name"] or prev["short_name"]) and (new_l or new_s)
                        and (prev["long_name"], prev["short_name"]) != (cur_l, cur_s)),
        "identity_changed": bool(prev and prev["pubkey_fp"] and new_fp and prev["pubkey_fp"] != new_fp),
        "old": (prev["long_name"], prev["short_name"]) if prev else (None, None),
        "new": (cur_l, cur_s),
    }
    await conn.execute(
        "INSERT INTO node_registry (node_id, long_name, short_name,"
        " hw_model, role, pubkey_fp, name_source, last_name_at,"
        " name_quality, long_name_bytes, first_pubkey_fp)"
        " VALUES ($1,$2,$3,$4,$5,$6,$7, coalesce($10::timestamptz, now()), $8, $9, $6)"
        " ON CONFLICT (node_id) DO UPDATE SET"
        "  long_name = COALESCE(EXCLUDED.long_name, node_registry.long_name),"
        "  short_name = COALESCE(EXCLUDED.short_name, node_registry.short_name),"
        "  hw_model = COALESCE(EXCLUDED.hw_model, node_registry.hw_model),"
        "  role = COALESCE(EXCLUDED.role, node_registry.role),"
        "  pubkey_changed_at = CASE WHEN EXCLUDED.pubkey_fp IS NOT NULL"
        "   AND node_registry.pubkey_fp IS NOT NULL AND EXCLUDED.pubkey_fp <> node_registry.pubkey_fp"
        "   THEN now() ELSE node_registry.pubkey_changed_at END,"
        "  first_pubkey_fp = COALESCE(node_registry.first_pubkey_fp, EXCLUDED.pubkey_fp),"  # TOFU
        "  pubkey_fp = COALESCE(EXCLUDED.pubkey_fp, node_registry.pubkey_fp),"
        "  name_source = EXCLUDED.name_source, last_name_at = EXCLUDED.last_name_at,"
        "  name_quality = EXCLUDED.name_quality,"
        "  long_name_bytes = EXCLUDED.long_name_bytes,"
        "  last_heard = CASE WHEN $10::timestamptz IS NULL THEN now()"
        "   ELSE greatest(node_registry.last_heard, $10::timestamptz) END, updated_at = now()",
        node_id, new_l, new_s, user.get("hw_model"), user.get("role"),
        user.get("pubkey_fp"), source, quality, name_bytes(cur_l) or None, at)
    open_row = await conn.fetchrow(
        "SELECT id, long_name, short_name FROM node_names_history"
        " WHERE node_id = $1 AND valid_to IS NULL ORDER BY id DESC LIMIT 1", node_id)
    if open_row and (open_row["long_name"], open_row["short_name"]) == (cur_l, cur_s):
        await conn.execute(
            "UPDATE node_names_history SET seen_count = seen_count + 1,"
            " last_seen = greatest(last_seen, coalesce($2::timestamptz, now())) WHERE id = $1", open_row["id"], at)
        return info
    if open_row:
        await conn.execute(
            "UPDATE node_names_history SET valid_to = coalesce($2::timestamptz, now()) WHERE id = $1", open_row["id"], at)
    elif prev and (prev["long_name"] or prev["short_name"]) and \
            (prev["long_name"], prev["short_name"]) != (cur_l, cur_s):
        # наследство (преди 026): историята пазеше само затворени периоди —
        # предишното име от регистъра става затворен период
        await conn.execute(
            "INSERT INTO node_names_history (node_id, long_name, short_name,"
            " pubkey_fp, valid_from, valid_to, source, last_seen)"
            " VALUES ($1,$2,$3,$4, $5, coalesce($6::timestamptz, now()), 'legacy', coalesce($6::timestamptz, now()))",
            node_id, prev["long_name"], prev["short_name"], prev["pubkey_fp"],
            prev["first_seen"], at)
    await conn.execute(
        "INSERT INTO node_names_history (node_id, long_name, short_name, pubkey_fp,"
        " valid_from, source, gateway_id, hw_model, role, seen_count, last_seen,"
        " long_raw, short_raw)"
        " VALUES ($1,$2,$3,$4, coalesce($11::timestamptz, now()), $5,$6,$7,$8, 1, coalesce($11::timestamptz, now()), $9,$10)",
        node_id, cur_l, cur_s, user.get("pubkey_fp") or (prev and prev["pubkey_fp"]),
        source, gateway_id, user.get("hw_model"), user.get("role"), raw_l, raw_s, at)
    return info


# ---------------------------------------------------------------------------
# NameResolver — единственото място, което решава КАК се показва един възел
# (UI, HA, известия, бриф). Правило (08 §4): значка = short_name, заглавие =
# long_name, ID вторично. Резерви за заглавието: long -> short -> MapReport ->
# alias -> !xxxxxxxx. Имена по подразбиране ("Meshtastic xxxx") и непознати
# възли получават значка "?".
# ---------------------------------------------------------------------------

import time

BADGE_MAX_BYTES = SHORT_MAX_BYTES
CACHE_TTL_S = 60.0   # предпазна мрежа за записи от друг процес (fix_n1, PUT alias)


NODE_ID_RE = re.compile(r"^![0-9a-f]{8}$")
BARE_ID_RE = re.compile(r"![0-9a-fA-F]{8}\b")
ORIGINS = ("alias", "nodeinfo", "mapreport", "old", "external", "unnamed")
MARKS = {"alias": "✎", "mapreport": "≈", "old": "🕓", "external": "🌐"}

# Модели и роли (Meshtastic protobufs). Непознат номер -> "модел N" / роля като е.
HW_NAMES = {
    1: "T-LoRa V2", 2: "T-LoRa V1", 3: "T-LoRa V2.1", 4: "T-Beam", 5: "Heltec V2.0",
    6: "T-Beam 0.7", 7: "T-Echo", 8: "T-LoRa V1.3", 9: "RAK4631", 10: "Heltec V2.1",
    11: "Heltec V1", 12: "T-Beam S3", 13: "RAK11200", 14: "Nano G1", 15: "T-LoRa V2.1-1.8",
    16: "T-LoRa T3-S3", 17: "Nano G1 Explorer", 18: "Nano G2 Ultra", 25: "Station G1",
    26: "RAK11310", 39: "DIY V1", 43: "Heltec V3", 44: "Heltec WSL V3",
    48: "Heltec Tracker", 49: "Heltec Paper", 50: "T-Deck", 51: "T-Watch S3",
    52: "PiComputer S3", 53: "Heltec HT62", 255: "DIY",
    # останалите — по официалния списък HardwareModel (meshtastic 2.7.11)
    20: "WIPHONE", 21: "Wio WM1110", 22: "RAK2560", 23: "Heltec HRU 3601", 24: "Heltec Wireless Bridge", 27: "SENSELORA RP2040",
    28: "SENSELORA S3", 29: "CANARYONE", 30: "RP2040 LoRa", 31: "Station G2", 32: "LoRa RELAY V1", 33: "T-Echo Plus",
    34: "PPR", 35: "GENIEBLOCKS", 36: "nRF52 UNKNOWN", 37: "Linux (Portduino)", 38: "ANDROID SIM", 40: "NRF52840 PCA10059",
    41: "DR DEV", 42: "M5Stack", 45: "BETAFPV 2400 TX", 46: "BETAFPV 900 Nano TX", 47: "RPI Pico", 54: "EBYTE ESP32 S3",
    55: "ESP32 S3 Pico", 56: "CHATTER 2", 57: "Heltec Wireless Paper V1 0", 58: "Heltec Wireless Tracker V1 0", 59: "unPhone", 60: "TD LORAC",
    61: "CDEBYTE EORA S3", 62: "TWC Mesh V4", 63: "nRF52 ProMicro DIY", 64: "RadioMaster 900 Bandit Nano", 65: "Heltec Capsule Sensor V3", 66: "Heltec Vision Master T190",
    67: "Heltec Vision Master E213", 68: "Heltec Vision Master E290", 69: "Heltec Mesh Node T114", 70: "SenseCAP Indicator", 71: "Tracker T1000 E", 72: "RAK3172",
    73: "Wio E5", 74: "RadioMaster 900 Bandit", 75: "ME25LS01 4Y10TD", 76: "RP2040 FEATHER RFM95", 77: "M5Stack COREBASIC", 78: "M5Stack CORE2",
    79: "RPI PICO2", 80: "M5Stack CORES3", 81: "Seeed XIAO S3", 82: "MS24SF1", 83: "T-LoRa C6", 84: "WisMesh Tap",
    85: "ROUTASTIC", 86: "Mesh TAB", 87: "MESHLINK", 88: "XIAO nRF52 Kit", 89: "ThinkNode M1", 90: "ThinkNode M2",
    91: "T-ETH ELITE", 92: "Heltec Sensor Hub", 93: "Muzi Base", 94: "Heltec Mesh Pocket", 95: "Seeed Solar Node", 96: "NOMADSTAR METEOR Pro",
    97: "CrowPanel", 98: "Link 32", 99: "Seeed Wio Tracker L1", 100: "Seeed Wio Tracker L1 EINK", 101: "Muzi R1 NEO", 102: "T-Deck Pro",
    103: "T-LoRa Pager", 104: "M5Stack RESERVED", 105: "WisMesh Tag", 106: "RAK3312", 107: "ThinkNode M5", 108: "Heltec Mesh Solar",
    109: "T-Echo Lite", 110: "Heltec V4", 111: "M5Stack C6L", 112: "M5Stack Cardputer ADV", 113: "Heltec Wireless Tracker V2", 114: "T-Watch Ultra",
    115: "ThinkNode M3", 116: "WisMesh Tap V2", 117: "RAK3401", 118: "RAK6421", 119: "ThinkNode M4", 120: "ThinkNode M6",
    121: "MeshStick 1262", 122: "T-Beam 1 WATT", 123: "T5 S3 EPAPER Pro", 124: "T-Beam BPF", 125: "MINI EPAPER S3", 126: "TDISPLAY S3 Pro",
    127: "Heltec Mesh Node T096", 128: "Tracker T1000 E Pro", 129: "ThinkNode M7", 130: "ThinkNode M8", 131: "ThinkNode M9", 132: "Heltec V4 R8",
    133: "Heltec Mesh Node T1", 134: "Station G3", 135: "T-IMPULSE Plus", 136: "T-Echo Card", 137: "Seeed Wio Tracker L2", 138: "CrowPanel P4",
    139: "Heltec Mesh Tower V2", 140: "MESHNOLOGY W10",
}
ROLE_NAMES = {
    0: "CLIENT", 1: "CLIENT_MUTE", 2: "ROUTER", 3: "ROUTER_CLIENT", 4: "REPEATER",
    5: "TRACKER", 6: "SENSOR", 7: "TAK", 8: "CLIENT_HIDDEN", 9: "LOST_AND_FOUND",
    10: "TAK_TRACKER", 11: "ROUTER_LATE", 12: "CLIENT_BASE",
}


def _enum_name(v, table: dict, fallback: str) -> str | None:
    if v is None or v == "":
        return None
    try:
        n = int(v)
    except (TypeError, ValueError):
        return str(v)
    return table.get(n) or (f"{fallback} {n}" if fallback else str(n))


def hw_name(v) -> str | None:
    return _enum_name(v, HW_NAMES, "модел")


def role_name(v) -> str | None:
    return _enum_name(v, ROLE_NAMES, "")


def _fnv1a32(s: str) -> int:
    h = 0x811C9DC5
    for b in s.encode("utf-8"):
        h = ((h ^ b) * 0x01000193) & 0xFFFFFFFF
    return h


def short_id(node_id: str) -> str:
    return (node_id or "").lower().lstrip("!")[-4:]


def _days_ago(ts, now) -> int | None:
    if ts is None:
        return None
    try:
        import datetime as _dt
        now = now or _dt.datetime.now(_dt.timezone.utc)
        if ts.tzinfo is None and now.tzinfo is not None:
            ts = ts.replace(tzinfo=_dt.timezone.utc)
        return max(0, (now - ts).days)
    except Exception:
        return None


def resolve_entry(node_id: str, row: dict | None, gateway: str | None = None,
                  lang: str = "bg", now=None) -> dict:
    """Чиста функция: ред от регистъра (или None) -> готов етикет + сегашните
    ключове {badge,title,id,quality,alias,long_name,short_name,heuristic}.
    Без I/O — лесна за unit тест.

    Приоритет на етикета (origin):
      alias ✎ > nodeinfo > mapreport ≈ > old 🕓 > external 🌐 > unnamed (самото ID).
    Безименен възел се показва с НОМЕРА си — измислени имена няма.
    Фабрично име („Meshtastic 3d5a“, quality=default) се брои за „няма име“.
    `gateway` не влияе на етикета (останало от измислените имена, махнати на 15.11).
    Допълнителни ключове на реда: hw_model, role, external_name, old_name, old_at.
    `title` е името, ако го знаем, иначе самото ID; старото „!id“ е и в `raw_title`."""
    nid = (node_id or "").lower()
    row = row or {}
    en = lang == "en"
    long_n, short_n = row.get("long_name"), row.get("short_name")
    mr, alias = row.get("mapreport_name"), row.get("alias")
    quality = row.get("name_quality") or ("unknown" if not (long_n or short_n or mr) else "ok")
    raw_title = long_n or short_n or mr or alias or nid
    if quality == "default" or not (long_n or short_n or mr or alias):
        badge = "?"
    elif short_n:
        badge = truncate_graphemes(short_n, BADGE_MAX_BYTES) or "?"
    else:
        badge = truncate_graphemes(raw_title, BADGE_MAX_BYTES) or "?"
    if not (long_n or short_n or mr) and alias:
        quality = "unknown"

    own_name = None if quality == "default" else (long_n or short_n)
    old_name, ext = row.get("old_name"), row.get("external_name")
    old_days = None
    note = None
    if alias:
        origin, title = "alias", alias
    elif own_name:
        origin, title = "nodeinfo", own_name
    elif mr:
        origin, title = "mapreport", mr
    elif old_name:
        origin, title = "old", old_name
        old_days = _days_ago(row.get("old_at"), now)
        if old_days is not None:
            note = f"from {old_days} days ago" if en else f"от преди {old_days} дни"
    elif ext:
        origin, title = "external", ext
    elif not NODE_ID_RE.match(nid):
        origin, title = "none", nid   # не е възел-ID (гейт-тема и т.н.) — няма какво да се измисля
    else:
        # Безименен възел = показваме НОМЕРА му. Измислени имена няма (решение 15.11):
        # каквото знаем в повече (гейт, модел, роля) отива в подсказката, не в заглавието.
        origin, title = "unnamed", nid
    return {
        "id": nid, "badge": badge, "title": title, "quality": quality,
        "alias": alias, "long_name": long_n, "short_name": short_n,
        # "default" е евристика по шаблона на firmware-а, не сигурен факт
        "heuristic": quality == "default",
        "origin": origin, "temporary": False,
        "mark": MARKS.get(origin, ""), "note": note, "old_days": old_days,
        "short_id": short_id(nid), "raw_title": raw_title,
        "hw_name": hw_name(row.get("hw_model")), "role_name": role_name(row.get("role")),
    }


NAMES_SQL = (
    # Историята се минава ВЕДНЪЖ на вид (DISTINCT ON), не веднъж на безименен възел: с подзаявка на възел
    # 664 безименни × 2669 реда история Postgres избра обхождане по id: 3,4 s за две от трите подзаявки на
    # спокойна машина (EXPLAIN ANALYZE на живата база), 15–33 s по време на теста, а през това време опашката на известията и автоматизацията чака името (22.12.2026, 12-ТЕСТ-ВСИЧКО точка 10).
    "SELECT r.node_id, r.long_name, r.short_name, r.alias, r.name_quality, r.hw_model, r.role,"
    " m.name AS mapreport_name, o.name AS old_name, o.at AS old_at"
    " FROM node_registry r"
    " LEFT JOIN (SELECT DISTINCT ON (h.node_id) h.node_id, coalesce(h.long_name, h.short_name) AS name"
    "   FROM node_names_history h WHERE h.source = 'map_report' ORDER BY h.node_id, h.id DESC) m"
    "  ON m.node_id = r.node_id AND r.long_name IS NULL AND r.short_name IS NULL"
    # старо име: последното истинско име от историята, когато в регистъра няма
    # (или е фабрично) — показва се с 🕓 „от преди N дни“
    " LEFT JOIN (SELECT DISTINCT ON (h.node_id) h.node_id, coalesce(h.long_name, h.short_name) AS name,"
    "    coalesce(h.last_seen, h.valid_from) AS at"
    "   FROM node_names_history h WHERE coalesce(h.source,'') <> 'map_report'"
    "    AND coalesce(h.long_name, h.short_name) IS NOT NULL"
    "    AND coalesce(h.long_name, '') !~* '^meshtastic [0-9a-f]{4}$' ORDER BY h.node_id, h.id DESC) o"
    "  ON o.node_id = r.node_id AND (r.long_name IS NULL AND r.short_name IS NULL OR r.name_quality = 'default')"
)
STALE_WAIT_S = 1.0   # най-дълго чакане на ЕДНО презареждане (общо за всички викащи), после — последното известно име
RETRY_S = 2.0        # след неуспешно презареждане: толкова време нов опит няма


class NameResolver:
    """Кеш над node_registry; инвалидира се при всеки запис (ingest, enrich, PUT alias).

    Презареждането е ЕДНО за всички чакащи. При вече зареден кеш се чака най-много STALE_WAIT_S от началото
    му; ако последното презареждане е било по-бавно от това, не се чака изобщо (иначе всяко известие в
    опашката би плащало по секунда) — тече отзад, а дотогава важи последното известно име."""

    def __init__(self, pool):
        self.pool = pool
        self._cache: dict[str, dict] = {}
        self._loaded = False
        self._loaded_at = 0.0
        self._ver = 0                 # расте при всеки запис
        self._loaded_ver = -1         # версията, която кешът вече съдържа
        self._task: asyncio.Task | None = None
        self._task_at = 0.0
        self._failed_at: float | None = None
        self.last_reload_s = 0.0      # колко е траяло последното презареждане

    def invalidate(self) -> None:
        self._ver += 1

    def _fresh(self) -> bool:
        return self._loaded and self._loaded_ver == self._ver and time.monotonic() - self._loaded_at < CACHE_TTL_S

    async def _reload(self) -> None:
        ver, t0 = self._ver, time.monotonic()     # запис по време на четенето вдига _ver → кешът не е пресен
        try:
            rows = await self.pool.fetch(NAMES_SQL)
        except Exception:
            self._failed_at = time.monotonic()
            raise
        self._cache = {r["node_id"]: dict(r) for r in rows}
        self._loaded_at = time.monotonic()
        self._loaded_ver, self._loaded, self._failed_at = ver, True, None
        self.last_reload_s = self._loaded_at - t0
        if self.last_reload_s > STALE_WAIT_S:
            log.warning("names: презареждането на %d възела трая %.1f s", len(rows), self.last_reload_s)

    async def _ensure(self) -> None:
        for _ in range(2):           # втори кръг: записът е дошъл, докато презареждането вече е четяло
            if self._fresh():
                return
            if self._task is None or self._task.done():
                if self._loaded and self._failed_at is not None and time.monotonic() - self._failed_at < RETRY_S:
                    return
                self._task_at = time.monotonic()
                self._task = asyncio.create_task(self._reload(), name="names-reload")
                self._task.add_done_callback(self._done)
            task = self._task
            if not self._loaded:
                await asyncio.wait({task})
                await task           # първо зареждане: грешката стига до викащия, както преди
                continue
            left = 0.0 if self.last_reload_s > STALE_WAIT_S else self._task_at + STALE_WAIT_S - time.monotonic()
            if left <= 0:
                return
            await asyncio.wait({task}, timeout=left)
            if not task.done():
                return

    async def stop(self) -> None:
        if self._task is not None and not self._task.done():
            self._task.cancel()
            await asyncio.wait({self._task})

    @staticmethod
    def _done(t: asyncio.Task) -> None:
        if not t.cancelled() and t.exception() is not None:
            log.warning("names: презареждането пропадна (%s) — важат последните известни имена",
                        type(t.exception()).__name__)

    async def info(self, node_id: str | None, lang: str = "bg") -> dict:
        await self._ensure()
        nid = (node_id or "").lower()
        row = self._cache.get(nid)
        return resolve_entry(nid, row, lang=lang)

    async def hw_role(self, node_id: str | None) -> tuple[str | None, str | None]:
        """(hw_model, role) от регистъра — за шаблоните/условията на автоматизацията."""
        await self._ensure()
        row = self._cache.get((node_id or "").lower()) or {}
        return row.get("hw_model"), row.get("role")

    def known(self, node_id: str | None) -> bool:
        return (node_id or "").lower() in self._cache

    async def title(self, node_id: str | None) -> str:
        return (await self.info(node_id))["title"]

    async def display(self, node_id: str | None) -> str:
        """"{long} ({short})" за HA / чат; без short -> само заглавието."""
        i = await self.info(node_id)
        if i["origin"] == "alias":
            return i["title"]
        if i["long_name"] and i["short_name"] and i["origin"] == "nodeinfo":
            return f"{i['long_name']} ({i['short_name']})"
        return i["title"]

    async def text(self, s: str | None, lang: str = "bg") -> str | None:
        """Текст със „гол“ възел-ID (!xxxxxxxx) -> същият текст с имена вместо ID (за обяснения на
        аномалии, имена на правила, известия). Непознатото ID става временно име."""
        if not s or "!" not in s:
            return s
        await self._ensure()

        def sub(m):
            nid = m.group(0).lower()
            row = self._cache.get(nid)
            return resolve_entry(nid, row, lang=lang)["title"]
        return BARE_ID_RE.sub(sub, s)

    async def many(self, node_ids, lang: str = "bg") -> dict[str, dict]:
        await self._ensure()
        return {n: resolve_entry(n, self._cache.get(n.lower()), lang=lang) for n in node_ids}
