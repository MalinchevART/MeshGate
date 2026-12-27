"""Етап 3: фабрични филтри по ниво (зона) — стълбата 0–7 започва да действа.

Всяко ниво има свой набор правила за трафика НАВЪТРЕ (от точката към нас). Правилата
са ПО НИВО, не по точка: едно правило носи всички гейтове (или мостове) на нивото.
  1–2 вътрешна висока/вътрешна  — без фабрични правила (пълно доверие; само вашите филтри)
  3   вътрешна ограничена        — лимит на гейт
  4–6 DMZ / външна               — спри админ пакети · спри непознат канал · лимит на гейт
  7   непозната                  — нищо не влиза; трафикът само се събира за статистика
Навън (от нас към точката) фабрични правила няма: по плана всичко наше е разрешено към
тях (какво се рекламира — етап 7). Етап 4: локалните мостове (личен акаунт) влизат
в същите правила по ниво — хващат се по MQTT потребителя си (usernames).

Задължително първо в НАБЛЮДЕНИЕ: всяко ниво започва в dry_run (брои „щеше да спре“).
„Спира наистина“ — само администратор и чак след WATCH_MIN_H часа наблюдение.
Приоритет 900+ — ръчните филтри (100) решават първи."""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass

from .learning import _chunks

log = logging.getLogger("meshgate.factory")

WATCH_MIN_H = 24
PRIO_BASE = 900
ADMIN_PORTS = [6, 2]          # ADMIN_APP, REMOTE_HARDWARE_APP — управление на чужд нод
RATE_PER_MIN = {3: 300, 4: 120, 5: 120, 6: 60}


@dataclass(frozen=True)
class Tpl:
    key: str                  # admin | unknown_ch | rate | all
    action: str               # deny | rate
    prio: int


TEMPLATES: dict[int, list[Tpl]] = {
    1: [],
    2: [],
    3: [Tpl("rate", "rate", 20)],
    4: [Tpl("admin", "deny", 0), Tpl("unknown_ch", "deny", 10), Tpl("rate", "rate", 20)],
    5: [Tpl("admin", "deny", 0), Tpl("unknown_ch", "deny", 10), Tpl("rate", "rate", 20)],
    6: [Tpl("admin", "deny", 0), Tpl("unknown_ch", "deny", 10), Tpl("rate", "rate", 20)],
    7: [Tpl("all", "deny", 30)],
}

NAMES = {
    "admin": "спри админ пакети",
    "unknown_ch": "спри непознат канал",
    "rate": "лимит {n}/мин на гейт",
    "all": "нищо не влиза (само се събира)",
}
LEVEL_NAMES = {1: "вътрешна висока", 2: "вътрешна", 3: "вътрешна ограничена", 4: "DMZ",
               5: "външна позната", 6: "външна недоверена", 7: "външна непозната"}
VARIANTS = {"gw": ("core", "gateway_ids", "гейтове"), "br": ("edge", "bridge_ids", "мостове"),
            "lb": ("core", "usernames", "локални мостове")}
KIND_VARIANT = {"gateway": "gw", "remote_bridge": "br", "local_bridge": "lb"}


def factory_key(level: int, tpl_key: str, variant: str) -> str:
    return f"L{level}:{tpl_key}:{variant}"


MAX_IDS = 2000          # едно правило приема до 4096 точки; над това зареждането го пропуска и нивото остава без правило


def desired_rules(level: int, gateways: list[str], bridges: list[str], known: list[str],
                  mode: str, enabled: bool, local_users: list[str] | None = None,
                  suite_users: list[str] | None = None, read_all: set[str] | None = None,
                  friends: list[str] | None = None) -> list[dict]:
    """Чисто: правилата, които нивото трябва да има сега.
    Празен списък точки → правилото не съществува (празно gateway_ids би хванало ВСИЧКО)."""
    out: list[dict] = []
    members = {"gw": sorted({g.lower() for g in gateways}), "br": sorted(set(bridges)),
               "lb": sorted(set(local_users or []))}
    for tpl in TEMPLATES.get(level, []):
        if tpl.key == "unknown_ch" and not known:
            continue          # без списък с познати канали всеки канал би бил „непознат“
        for var, (stage, field, who) in VARIANTS.items():
            ids = members[var]
            # „Четем всичко“: спират се само командите за управление; каналите и лимитът не важат навътре
            if tpl.key != "admin" and read_all:
                ids = [i for i in ids if i not in read_all]
            if not ids:
                continue
            base: dict = {}
            if var == "gw" and suite_users:
                # етап 7: радиото зад локален мост е „гейт“ по темата — пакетите му с личния акаунт
                # на моста се пазят от правата на акаунта (вариант lb), не от правилата за гейтове
                base["usernames_not"] = sorted(set(suite_users))
            params: dict = {}
            if tpl.key == "admin":
                base["portnums"] = list(ADMIN_PORTS)
            elif tpl.key == "unknown_ch":
                base["channels_not"] = sorted(set(known))
            elif tpl.key == "rate":
                params = {"per_min": RATE_PER_MIN[level], "per": "gateway"}
            name = NAMES[tpl.key].format(n=RATE_PER_MIN.get(level, ""))
            for suf, part in _chunks(ids, MAX_IDS):      # първата част е без наставка → ключът не се сменя
                out.append({
                    "factory_key": factory_key(level, tpl.key + suf, var),
                    "factory_level": level,
                    "tpl": tpl.key,
                    "name": (f"Фабрично · ниво {level} {LEVEL_NAMES[level]} · {name} ({who})"[:96 - len(suf) - 1]
                             + (f" {suf}" if suf else "")),
                    "stage": stage,
                    "priority": PRIO_BASE + tpl.prio,
                    "match": {field: part, **base},
                    "action": tpl.action,
                    "params": dict(params),
                    "mode": mode,
                    "enabled": enabled,
                })
    if level <= 3 and friends and known:
        # приятелски гейт във вътрешната зона: списък 1 и 2 влизат веднага, непознат канал — само ръчно
        for suf, part in _chunks(sorted({f.lower() for f in friends}), MAX_IDS):
            out.append({
                "factory_key": factory_key(level, "friend_ch" + suf, "gw"), "factory_level": level, "tpl": "unknown_ch",
                "name": f"Фабрично · ниво {level} · приятели · {NAMES['unknown_ch']} (гейтове)"[:96] + (f" {suf}" if suf else ""),
                "stage": "core", "priority": PRIO_BASE + 10, "match": {"gateway_ids": part, "channels_not": sorted(set(known))},
                "action": "deny", "params": {}, "mode": mode, "enabled": enabled})
    return out


def _same(row, want: dict) -> bool:
    m = row["match"]
    p = row["params"]
    m = json.loads(m) if isinstance(m, str) else dict(m)
    p = json.loads(p) if isinstance(p, str) else dict(p)
    return (row["name"] == want["name"] and row["stage"] == want["stage"] and row["mode"] == want["mode"]
            and row["enabled"] == want["enabled"] and row["priority"] == want["priority"]
            and row["action"] == want["action"] and m == want["match"] and p == want["params"])


async def refresh_known_auto(conn) -> int:
    """Каналите, видени през точка от вътрешната зона (1–3) за 30 дни, стават познати (auto)."""
    r = await conn.execute(
        "INSERT INTO known_channels (channel, source)"
        " SELECT DISTINCT gc.channel, 'auto' FROM gateway_channels gc"
        "   JOIN endpoints e ON e.kind = 'gateway' AND e.ref_id = gc.gateway_id"
        "  WHERE e.trust_level <= 3 AND gc.last_ts > now() - interval '30 days'"
        "    AND gc.channel IS NOT NULL AND gc.channel <> ''"
        " ON CONFLICT (channel) DO NOTHING")
    try:
        return int(r.split()[-1])
    except (ValueError, IndexError, AttributeError):
        return 0


async def sync_factory(conn) -> dict:
    """Привежда фабричните правила в filter_rules към нивата на точките. Пише само при
    промяна (иначе policy runtime-ът би презареждал всяка минута). Връща броячи."""
    await refresh_known_auto(conn)
    levels = {r["level"]: r for r in await conn.fetch(
        "SELECT level, mode, enabled, learn_list1_h, learn_list2_h FROM zone_levels")}
    krows = await conn.fetch("SELECT channel, list_no FROM known_channels ORDER BY channel")
    known = [r["channel"] for r in krows]
    gws: dict[int, list[str]] = {}
    brs: dict[int, list[str]] = {}
    lbs: dict[int, list[str]] = {}
    open_: set[str] = set()                # „Четем всичко“
    fr: dict[int, list[str]] = {}          # гейтове с акаунт на приятел
    for e in await conn.fetch(
            "SELECT e.kind, e.ref_id, e.trust_level, e.read_all, (e.kind = 'gateway' AND EXISTS (SELECT 1 FROM gateways g"
            "   LEFT JOIN mqtt_credentials c ON c.owner = 'friend' AND (c.id = g.credential_id OR (g.credential_id IS NULL AND c.username = g.last_user))"
            "  WHERE g.gateway_id = e.ref_id AND coalesce(g.owner, c.owner) = 'friend')) AS friend FROM endpoints e WHERE NOT e.factory_off"
            " AND e.kind IN ('gateway', 'remote_bridge')"):
        if e["read_all"]:
            open_.add(e["ref_id"].lower() if e["kind"] == "gateway" else e["ref_id"])
        if e["friend"]:
            fr.setdefault(e["trust_level"], []).append(e["ref_id"])
        (gws if e["kind"] == "gateway" else brs).setdefault(e["trust_level"], []).append(e["ref_id"])
    # етап 4: локалните мостове се хващат по MQTT потребителя на личния акаунт
    suite = [r["username"] for r in await conn.fetch(
        "SELECT username FROM mqtt_credentials WHERE kind = 'suite' AND username IS NOT NULL")]
    for e in await conn.fetch(
            "SELECT e.trust_level, c.username FROM endpoints e"
            "  JOIN mqtt_credentials c ON c.id::text = e.ref_id AND c.kind = 'suite'"
            " WHERE NOT e.factory_off AND e.kind = 'local_bridge'"):
        lbs.setdefault(e["trust_level"], []).append(e["username"])
    want: dict[str, dict] = {}
    for lv in range(1, 8):
        z = levels.get(lv)
        mode = z["mode"] if z else "dry_run"
        enabled = z["enabled"] if z else True
        for w in desired_rules(lv, gws.get(lv, []), brs.get(lv, []), known, mode, enabled, lbs.get(lv, []), suite, open_, fr.get(lv)):
            want[w["factory_key"]] = w
    # етап 7: опознаване (навътре по фаза) и профили навън — същата таблица, същият режим на нивото
    for w in await learning_rules(conn, levels, krows, suite):
        want[w["factory_key"]] = w
    have = {r["factory_key"]: r for r in await conn.fetch(
        "SELECT id, factory_key, name, stage, mode, enabled, priority, action, match, params"
        "  FROM filter_rules WHERE factory_key IS NOT NULL")}
    stats = {"created": 0, "updated": 0, "deleted": 0, "total": len(want)}
    for k, w in want.items():
        row = have.get(k)
        if row is None:
            await conn.execute(
                "INSERT INTO filter_rules (name, enabled, mode, stage, priority, match, action, params,"
                " origin_context, created_by, factory_key, factory_level)"
                " VALUES ($1, $2, $3, $4, $5, $6::jsonb, $7, $8::jsonb, $9::jsonb, 'system', $10, $11)",
                w["name"], w["enabled"], w["mode"], w["stage"], w["priority"], json.dumps(w["match"]),
                w["action"], json.dumps(w["params"]),
                json.dumps({"factory": {"level": w["factory_level"], "tpl": w["tpl"]}}), k, w["factory_level"])
            stats["created"] += 1
        elif not _same(row, w):
            await conn.execute(
                "UPDATE filter_rules SET name = $2, enabled = $3, mode = $4, stage = $5, priority = $6,"
                " match = $7::jsonb, action = $8, params = $9::jsonb, updated_at = now() WHERE id = $1",
                row["id"], w["name"], w["enabled"], w["mode"], w["stage"], w["priority"],
                json.dumps(w["match"]), w["action"], json.dumps(w["params"]))
            stats["updated"] += 1
    gone = [r["id"] for k, r in have.items() if k not in want]
    if gone:
        await conn.execute("DELETE FROM filter_rules WHERE id = ANY($1::uuid[])", gone)
        stats["deleted"] = len(gone)
    if stats["created"] or stats["updated"] or stats["deleted"]:
        log.info("фабрични правила: %s", stats)
    return stats


async def learning_points(conn, levels: dict, now=None) -> list[dict]:
    """Точките с фазата на опознаване и действащия профил навън (за правилата и за API-то)."""
    from datetime import datetime, timezone

    from .learning import effective_profile, level_hours, phase_of
    now = now or datetime.now(timezone.utc)
    air = {r["g"] for r in await conn.fetch(
        "SELECT DISTINCT lower(gateway_id) AS g FROM outbound_targets WHERE enabled AND bridge_id IS NULL")}
    rows = await conn.fetch(
        "SELECT e.id::text AS id, e.kind, e.ref_id, e.name, e.trust_level, e.learn_since, e.learn_hold,"
        "       e.learn_full_at, e.learn_by, e.list2_block, e.profile_out, e.factory_off, e.read_all, c.username,"
        "       (e.kind = 'gateway' AND EXISTS (SELECT 1 FROM gateways g LEFT JOIN mqtt_credentials f ON f.owner = 'friend'"
        "          AND (f.id = g.credential_id OR (g.credential_id IS NULL AND f.username = g.last_user)) WHERE g.gateway_id = e.ref_id AND coalesce(g.owner, f.owner) = 'friend')) AS friend"
        "  FROM endpoints e LEFT JOIN mqtt_credentials c ON e.kind = 'local_bridge' AND c.id::text = e.ref_id"
        " WHERE e.kind IN ('gateway', 'remote_bridge', 'local_bridge')")
    out = []
    for r in rows:
        lv = int(r["trust_level"])
        z = levels.get(lv)
        h1, h2 = level_hours(lv, dict(z) if z is not None else None)
        ph = phase_of(lv, r["learn_since"], now, h1, h2, r["learn_hold"], r["learn_full_at"] is not None or r["read_all"])
        member = r["username"] if r["kind"] == "local_bridge" else r["ref_id"]
        out.append({**dict(r), "member": member, "h1": h1, "h2": h2, "phase": ph,
                    "profile": effective_profile(lv, r["profile_out"] or ("friends" if r["friend"] else None)),
                    "air": r["kind"] == "gateway" and r["ref_id"].lower() in air})
    return out


async def learning_rules(conn, levels: dict, krows, suite: list[str] | None = None) -> list[dict]:
    from .learning import Point, desired_rules as learn_desired
    pts = []
    for p in await learning_points(conn, levels):
        if p["factory_off"] or not p["member"]:
            continue
        pts.append(Point(id=p["id"], kind=p["kind"], member=p["member"], level=int(p["trust_level"]),
                         phase=p["phase"].phase, profile=p["profile"], list2_block=tuple(p["list2_block"] or ()),
                         air=p["air"]))
    modes = {lv: ((z["mode"], z["enabled"]) if z is not None else ("dry_run", True)) for lv, z in
             ((x, levels.get(x)) for x in range(1, 8))}
    l1 = [r["channel"] for r in krows if r["list_no"] == 1]
    l2 = [r["channel"] for r in krows if r["list_no"] != 1]
    return learn_desired(pts, l1, l2, modes, PRIO_BASE, suite)


def applies_to(level: int, kind: str, known: bool = True) -> list[str]:
    """Кои шаблони важат за точка от този вид на това ниво (за картата на точката)."""
    if kind not in KIND_VARIANT:
        return []
    return [t.key for t in TEMPLATES.get(level, []) if t.key != "unknown_ch" or known]
