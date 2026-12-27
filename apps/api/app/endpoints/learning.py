"""Етап 7a/7b: опознаване на нова точка (навътре) и профили навън — чисто, без I/O.

Идеята на собственика (20.11.2026): правилата на точките пазят вътрешната система. Нова точка
първо само слуша; после по време и според нивото се пускат навътре общите канали
(списък 1), после вторичните познати (списък 2); непознат канал — само ръчно, винаги.
Навън всяка точка получава профил: „общ“ (само списък 1), „приятели“ (списък 1 + 2)
или „наш“ (всичко). Всичко различно от профила по подразбиране се пуска ръчно.

Правилата се правят ПО НИВО и ФАЗА (едно правило носи всички точки в тази фаза), както
фабричните от етап 3 — затова и при стотици гейтове са няколко. Режимът (наблюдение /
спира наистина) е режимът на нивото — „Спира наистина“ пак решава администраторът."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

LEARN_LEVELS = (4, 5, 6)          # 1–3 не се опознават (доверени); 7 — „нищо не влиза“ остава
PHASES = ("listen", "list1", "list2")
PROFILES = ("common", "friends", "own")
# подразбиране по плана Е1 (04.12.2026), ако нивото няма записани срокове
DEFAULT_HOURS: dict[int, tuple[int | None, int | None]] = {4: (24, 48), 5: (48, 72), 6: (48, None)}
PRIO_LEARN = 2                    # 900 + 2 — след „спри админ пакети“ (900), преди „непознат канал“ (910) и лимита (920)
PRIO_L2BLOCK = 5
PRIO_OUT = 50
MAX_ZONES = 400                   # dst_zones на едно правило навън (над тях правилото се дели, не се реже)
MAX_IDS = 2000                    # членове на едно правило навътре (MeshMatch приема до 4096)


def _chunks(xs: list, n: int) -> list[tuple[str, list]]:
    """Дели дълъг списък на части; първата част е без наставка (ключът не се сменя), следващите — „.2“, „.3“…"""
    return [("" if i == 0 else f".{i // n + 1}", xs[i:i + n]) for i in range(0, len(xs), n)] or []


@dataclass(frozen=True)
class Phase:
    phase: int                     # 0 слуша · 1 списък 1 · 2 списък 1 + 2 · -1 не се опознава
    reason: str                    # auto | hold | released | not_learning
    next_at: datetime | None       # кога идва следващата стъпка (None = няма автоматична)
    next_phase: int | None


def default_profile(level: int) -> str:
    """Подразбиращият се профил навън: вътрешната зона — „наш“; DMZ и външната — „общ“."""
    return "own" if level <= 3 else "common"


def effective_profile(level: int, profile: str | None) -> str:
    return profile if profile in PROFILES else default_profile(level)


def phase_of(level: int, since: datetime, now: datetime, h1: int | None, h2: int | None,
             hold: bool = False, released: bool = False) -> Phase:
    """Във коя фаза е точката сега. h1/h2 — часове до списък 1 / списък 2 (None = само ръчно)."""
    if level not in LEARN_LEVELS:
        return Phase(-1, "not_learning", None, None)
    if released:
        return Phase(2, "released", None, None)
    if hold:
        return Phase(0, "hold", None, None)
    age_h = (now - since).total_seconds() / 3600.0
    t1 = since + timedelta(hours=h1) if h1 is not None else None
    t2 = since + timedelta(hours=h2) if h2 is not None else None
    if t2 is not None and age_h >= h2:
        return Phase(2, "auto", None, None)
    if t1 is not None and age_h >= h1:
        return Phase(1, "auto", t2, 2 if t2 else None)
    # още слуша: следващата стъпка е по-ранната от двете
    if t1 is not None:
        return Phase(0, "auto", t1, 1)
    if t2 is not None:
        return Phase(0, "auto", t2, 2)
    return Phase(0, "auto", None, None)


def level_hours(level: int, row: dict | None) -> tuple[int | None, int | None]:
    """Сроковете на нивото от zone_levels (ред може да липсва → подразбиране)."""
    if row is None:
        return DEFAULT_HOURS.get(level, (None, None))
    return row.get("learn_list1_h"), row.get("learn_list2_h")


@dataclass
class Point:
    id: str
    kind: str                      # gateway | remote_bridge | local_bridge
    member: str                    # gateway_id | bridge id | MQTT потребител (локален мост)
    level: int
    phase: int                     # от phase_of
    profile: str                   # действащият профил навън
    list2_block: tuple = ()
    air: bool = False              # гейтът е цел на изхода към ефира (само тогава има „навън“)


VAR = {"gateway": ("gw", "core", "gateway_ids"), "remote_bridge": ("br", "edge", "bridge_ids"),
       "local_bridge": ("lb", "core", "usernames")}
PHASE_NAMES = {0: "опознаване: само слуша (нищо не влиза)", 1: "опознаване: влиза само списък 1"}
PROFILE_NAMES = {"common": "профил „общ“: навън само списък 1", "friends": "профил „приятели“: навън списък 1 + 2"}
WHO = {"gw": "гейтове", "br": "мостове", "lb": "локални мостове", "air": "ефир през гейт"}


def desired_rules(points: list[Point], list1: list[str], list2: list[str], modes: dict[int, tuple[str, bool]],
                  prio_base: int = 900, suite_users: list[str] | None = None) -> list[dict]:
    """Чисто: правилата на опознаването и профилите навън.

    Навътре (фаза 0 и 1) — по ниво, фаза и вид точка: ключ L<ниво>:learn<фаза>:<вид>.
    Стесняване на списък 2 — по точка: ключ L<ниво>:l2block_<id>:<вид>.
    Навън (профил „общ“ и „приятели“) — по ниво и профил: L<ниво>:out_<профил>:br|air.
    Празен списък точки → правилото не съществува (празно *_ids би хванало ВСИЧКО).
    suite_users — личните акаунти на локалните мостове: правилата за гейтове не хващат техните пакети
    (радиото зад MeshControl е „гейт“ по темата, но го пази правото на акаунта, не опознаването)."""
    sx = sorted(set(suite_users or []))
    out: list[dict] = []
    known = sorted(set(list1) | set(list2))
    lst1 = sorted(set(list1))
    groups: dict[tuple[int, int, str], list[str]] = {}
    outs: dict[tuple[int, str, str], list[str]] = {}
    for p in points:
        if p.kind not in VAR:
            continue
        var, stage, field = VAR[p.kind]
        if p.phase in (0, 1):
            groups.setdefault((p.level, p.phase, var), []).append(p.member)
        if p.phase in (-1, 2) and p.list2_block:
            block = sorted(set(p.list2_block) & set(list2))
            if block:
                mode, enabled = modes.get(p.level, ("dry_run", True))
                out.append({
                    "factory_key": f"L{p.level}:l2block_{p.id}:{var}", "factory_level": p.level, "tpl": "l2block",
                    "name": f"Списък 2 стеснен · {p.member} · спри {', '.join(block)}"[:96],
                    "stage": stage, "priority": prio_base + PRIO_L2BLOCK,
                    "match": {field: [p.member.lower() if var == "gw" else p.member], "channels": block,
                              **({"usernames_not": sx} if var == "gw" and sx else {})},
                    "action": "deny", "params": {}, "mode": mode, "enabled": enabled,
                })
        if p.profile in ("common", "friends"):
            if p.kind == "remote_bridge":
                outs.setdefault((p.level, p.profile, "br"), []).append(f"bridge:{p.member}")
            elif p.kind == "gateway" and p.air:
                outs.setdefault((p.level, p.profile, "air"), []).append(f"air:{p.member.lower()}")
    for (lv, ph, var), ids in sorted(groups.items()):
        _v, stage, field = next(x for x in VAR.values() if x[0] == var)
        mode, enabled = modes.get(lv, ("dry_run", True))
        ids = sorted({i.lower() for i in ids} if var == "gw" else set(ids))
        for suf, part in _chunks(ids, MAX_IDS):
            match: dict = {field: part}
            if var == "gw" and sx:
                match["usernames_not"] = sx
            if ph == 1 and lst1:
                match["channels_not"] = lst1     # всичко извън списък 1 (пакет без канал минава към останалите правила)
            out.append({
                "factory_key": f"L{lv}:learn{ph}{suf}:{var}", "factory_level": lv, "tpl": f"learn{ph}",
                "name": f"Фабрично · ниво {lv} · {PHASE_NAMES[ph]} ({WHO[var]}){' ' + suf if suf else ''}"[:96],
                "stage": stage, "priority": prio_base + PRIO_LEARN, "match": match,
                "action": "deny", "params": {}, "mode": mode, "enabled": enabled,
            })
    for (lv, prof, var), zones in sorted(outs.items()):
        allowed = lst1 if prof == "common" else known
        mode, enabled = modes.get(lv, ("dry_run", True))
        for suf, part in _chunks(sorted(set(zones)), MAX_ZONES):
            match = {"dst_zones": part}
            if allowed:
                # без списък → нищо не е разрешено навън (правилото спира всичко);
                # пакет без канал (карта, не-меш тема) също не е в профила → спира се
                match["channels_not"] = allowed
                match["nochan"] = True
            out.append({
                "factory_key": f"L{lv}:out_{prof}{suf}:{var}", "factory_level": lv, "tpl": f"out_{prof}",
                "name": f"Фабрично · ниво {lv} · {PROFILE_NAMES[prof]} ({WHO[var]}){' ' + suf if suf else ''}"[:96],
                "stage": "egress", "priority": prio_base + PRIO_OUT, "match": match,
                "action": "deny", "params": {}, "mode": mode, "enabled": enabled,
            })
    return out


def explain(phase: Phase, h1: int | None, h2: int | None) -> dict:
    """Кратко описание за интерфейса (без часовника — той е в next_at)."""
    return {"phase": phase.phase, "reason": phase.reason, "next_phase": phase.next_phase,
            "next_at": phase.next_at.isoformat() if phase.next_at else None, "h1": h1, "h2": h2}
