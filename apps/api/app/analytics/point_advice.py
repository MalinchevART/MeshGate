"""Автоматични правила за точките на връзка (етап 1, пълна разработка).

Същият принцип като останалите авто-предложения: правилото само ПРЕДЛАГА —
с доказателство и обяснение „защо“. Нищо не се сменя без клик на човек.

Правила (чисти функции, без I/O):
  pt_new              — нова недоверена точка през последните 24 ч → прегледай нивото
                        (над 5 наведнъж → едно общо pt_new_many);
  pt_trust_no_account — точка на общ акаунт, преместена ръчно във вътрешната зона (1–3);
  pt_silent_trusted   — доверена точка (ниво 1–2), която мълчи над 24 ч;
  pt_trust_candidate  — гейт на общ акаунт, който от седмица носи стабилен и
                        полезен трафик → кандидат за собствен акаунт и ниво 1."""
from __future__ import annotations

import datetime as dt
import json

CFG = {
    "new_h": 24,
    "new_max_single": 5,      # повече нови наведнъж → едно общо предложение
    "silent_h": 24,
    "cand_min_days": 7,
    "cand_min_packets": 200,
    "cand_min_unique_share": 0.20,
}

KIND_BG = {"gateway": "гейт", "local_bridge": "локален мост", "remote_bridge": "външен мост", "iot": "IoT"}
KIND_EN = {"gateway": "gateway", "local_bridge": "local bridge", "remote_bridge": "remote bridge", "iot": "IoT"}


def _subject(p: dict) -> dict | None:
    if p["kind"] == "gateway":
        return {"type": "gateway", "id": p["ref_id"]}
    if p["kind"] == "remote_bridge":
        return {"type": "bridge", "id": p["ref_id"]}
    return None


def _hours(a, b) -> float:
    return (a - b).total_seconds() / 3600.0


def build_point_advice(points: list[dict], gws: dict, now: dt.datetime, cfg: dict | None = None) -> list[dict]:
    c = {**CFG, **(cfg or {})}
    out: list[dict] = []
    # „нова“ = самият гейт/мост/акаунт се е появил скоро (born), а не редът в endpoints
    fresh = [p for p in points if p.get("born") and _hours(now, p["born"]) <= c["new_h"]
             and p["trust_level"] >= 4 and not p.get("custom")]
    if len(fresh) > c["new_max_single"]:
        n = len(fresh)
        out.append({
            "key": "pt_new_many|*", "kind": "pt_new_many", "subject": None, "severity": "info",
            "title": {"bg": f"{n} нови точки за последните {c['new_h']} ч", "en": f"{n} new points in the last {c['new_h']} h"},
            "body": {"bg": "Всички са получили безопасно (недоверено) ниво. Отвори списъка, подреден по ниво, и прегледай новите.",
                     "en": "All got a safe (untrusted) level. Open the list ordered by level and review the new ones."},
            "why": {"bg": "Показвам ги наведнъж, защото отделно предложение за всяка нова точка би затрупало екрана. Нищо не им е разрешено повече, докато не решиш.",
                    "en": "Shown together because one suggestion per new point would flood the screen. Nothing is allowed more until you decide."},
            "evidence": {"period_h": c["new_h"], "numbers": {"points": n}},
            "action": {"type": "navigate", "to": "/points"},
        })
        fresh_ids: set = set()
    else:
        fresh_ids = {p["id"] for p in fresh}
    for p in points:
        nm = p.get("name") or p["ref_id"]
        lv, kind = p["trust_level"], p["kind"]
        kb, ke = KIND_BG.get(kind, kind), KIND_EN.get(kind, kind)
        if kind == "gateway":   # гейт на собствен акаунт е „собствен“, всеки друг е external
            kb, ke = ("собствен гейт", "own gateway") if p["account"] == "own" else ("external гейт", "external gateway")
        to = f"/points/{p['id']}"

        # 1. нова недоверена точка
        if p["id"] in fresh_ids:
            out.append({
                "key": f"pt_new|{p['id']}", "kind": "pt_new", "subject": _subject(p), "severity": "info",
                "title": {"bg": f"Нова точка: {nm} ({kb}) — прегледай нивото ѝ",
                          "en": f"New point: {nm} ({ke}) — review its level"},
                "body": {"bg": f"Появи се през последните {c['new_h']} ч и системата ѝ даде ниво {lv}. Отвори картата и реши дали нивото е вярно.",
                         "en": f"It appeared in the last {c['new_h']} h and the system gave it level {lv}. Open the card and decide whether the level is right."},
                "why": {"bg": "Показвам го, защото всяко ново място, през което влиза трафик, трябва да мине пред очите на човек. Предложеното ниво е безопасно (недоверено) — нищо не се пуска повече, докато не решиш.",
                        "en": "Shown because every new place traffic enters through should pass before a human. The suggested level is safe (untrusted) — nothing gets more access until you decide."},
                "evidence": {"period_h": c["new_h"], "numbers": {"trust_level": lv}},
                "action": {"type": "navigate", "to": to},
            })

        # 2. доверие, което противоречи на акаунта
        # точка без собствен акаунт във вътрешната зона (1–3): не знаем кой е от другата страна
        bad = p["account"] == "common" and lv <= 3
        if p.get("custom") and bad:
            out.append({
                "key": f"pt_trust_no_account|{p['id']}", "kind": "pt_trust_no_account", "subject": _subject(p), "severity": "warn",
                "title": {"bg": f"{nm}: ниво {lv} без основание", "en": f"{nm}: level {lv} without grounds"},
                "body": {"bg": f"Точката е преместена ръчно във вътрешната зона (ниво {lv}), но е на общ акаунт — не знаем със сигурност кой е от другата страна.",
                         "en": f"The point was moved by hand into the inside zone (level {lv}) but uses the common account — we cannot be sure who is on the other side."},
                "why": {"bg": f"Показвам го, защото доверието идва от собствения акаунт. Предлагам да върнеш предложеното ниво {p['trust_default']}. Ако точката е твоя — първо ѝ дай собствен акаунт, после вдигни нивото.",
                        "en": f"Shown because trust comes from an own account. I suggest going back to the suggested level {p['trust_default']}. If the point is yours, give it an own account first, then raise the level."},
                "evidence": {"period_h": 0, "numbers": {"trust_level": lv, "trust_default": p["trust_default"]}},
                "action": {"type": "endpoint_reset", "endpoint_id": p["id"], "to": to},
            })

        # 3. доверена точка, която мълчи
        if kind == "gateway" and lv <= 2 and p.get("last_heard") and _hours(now, p["last_heard"]) >= c["silent_h"]:
            h = int(_hours(now, p["last_heard"]))
            out.append({
                "key": f"pt_silent_trusted|{p['id']}", "kind": "pt_silent_trusted", "subject": _subject(p), "severity": "warn",
                "title": {"bg": f"Доверената точка {nm} мълчи от {h} ч", "en": f"Trusted point {nm} silent for {h} h"},
                "body": {"bg": "Точка на високо ниво на доверие не е чута над денонощие. Провери захранването, интернета или акаунта ѝ.",
                         "en": "A highly trusted point has not been heard for over a day. Check its power, internet or account."},
                "why": {"bg": "Показвам го, защото доверените точки носят нашия собствен трафик — тишината им означава дупка в мрежата, а не просто тих гейт.",
                        "en": "Shown because trusted points carry our own traffic — their silence means a hole in the network, not just a quiet gateway."},
                "evidence": {"period_h": h, "numbers": {"silent_h": h, "trust_level": lv}},
                "action": {"type": "navigate", "to": to},
            })

        # 4. кандидат за доверен гейт
        g = gws.get(p["ref_id"]) if kind == "gateway" else None
        if (g and lv == 4 and p["account"] == "common" and p.get("quarantine") != "active"
                and p.get("first_seen") and _hours(now, p["first_seen"]) >= 24 * c["cand_min_days"]
                and p.get("last_heard") and _hours(now, p["last_heard"]) < 1
                and g["packets"] >= c["cand_min_packets"] and g["unique_pkts"] >= g["packets"] * c["cand_min_unique_share"]):
            share = round(100.0 * g["unique_pkts"] / g["packets"], 1)
            days = int(_hours(now, p["first_seen"]) // 24)
            out.append({
                "key": f"pt_trust_candidate|{p['id']}", "kind": "pt_trust_candidate", "subject": _subject(p), "severity": "info",
                "title": {"bg": f"{nm} е кандидат за доверен гейт", "en": f"{nm} is a candidate for a trusted gateway"},
                "body": {"bg": f"Чува се от {days} дни, за 24 ч е донесъл {g['packets']} пакета, {share}% от тях не е чул никой друг гейт. Ако е твой или на познат — дай му собствен акаунт и той ще мине на ниво 1.",
                         "en": f"Heard for {days} days, delivered {g['packets']} packets in 24 h, {share}% of them heard by no other gateway. If it is yours or a friend's, give it an own account and it moves to level 1."},
                "why": {"bg": f"Показвам го, защото гейт с поне {c['cand_min_packets']} пакета и над {int(c['cand_min_unique_share']*100)}% уникални носи част от мрежата, която иначе не виждаме. Доверието се дава само със собствен акаунт — това става от екрана на гейта.",
                        "en": f"Shown because a gateway with at least {c['cand_min_packets']} packets and over {int(c['cand_min_unique_share']*100)}% unique carries a part of the network we would not see otherwise. Trust is given only with an own account — that is done on the gateway screen."},
                "evidence": {"period_h": 24, "numbers": {"packets": g["packets"], "unique_pkts": g["unique_pkts"], "unique_pct": share, "days": days},
                             "chart": [{"key": "unique_pkts", "value": g["unique_pkts"]}, {"key": "duplicate_pkts", "value": g["packets"] - g["unique_pkts"]}]},
                "action": {"type": "navigate", "to": f"/gateways/{p['ref_id']}#gw-mode"},
            })
    return out


async def gather_points(pool) -> list[dict]:
    rows = await pool.fetch(
        "SELECT e.id::text AS id, e.kind, e.ref_id, e.trust_level, e.trust_default,"
        "       (e.trust_set_by IS NOT NULL) AS custom, e.credential_id, e.created_at,"
        "       coalesce(g.first_seen, bc.created_at, s.created_at) AS born,"
        "       coalesce(r.long_name, r.short_name, bc.name, s.product, e.name) AS name,"
        "       g.first_seen, g.last_heard, g.quarantine_state"
        "  FROM endpoints e"
        "  LEFT JOIN gateways g ON e.kind = 'gateway' AND g.gateway_id = e.ref_id"
        "  LEFT JOIN node_registry r ON e.kind = 'gateway' AND r.node_id = lower(e.ref_id)"
        "  LEFT JOIN bridge_configs bc ON e.kind = 'remote_bridge' AND bc.id::text = e.ref_id"
        "  LEFT JOIN mqtt_credentials s ON e.kind = 'local_bridge' AND s.id::text = e.ref_id")
    return [{**dict(r), "account": "own" if r["credential_id"] else "common", "quarantine": r["quarantine_state"]}
            for r in rows]


# ---------------- етап 3: стълбата действа ----------------
#   pt_level_ready      — ниво с фабрични правила е в наблюдение ≥ 24 ч → виж какво щеше
#                         да спре и реши дали да спира наистина (само предлага);
#   pt_unknown_channels — непознати канали, чути за 24 ч → едно общо предложение.

def build_zone_advice(levels: list[dict], unknown: list[dict], now: dt.datetime, watch_h: int = 24) -> list[dict]:
    out: list[dict] = []
    for z in levels:
        if z["mode"] != "dry_run" or not z["enabled"] or not z["rules"]:
            continue
        if _hours(now, z["watch_since"]) < watch_h:
            continue
        lv, would, passed = z["level"], int(z["would_deny"]), int(z["pass"])
        out.append({
            "key": f"pt_level_ready|{lv}", "kind": "pt_level_ready", "subject": None,
            "severity": "warn" if would else "info",
            "title": {"bg": f"Ниво {lv} е в наблюдение {watch_h} ч — щеше да спре {would} пакета",
                      "en": f"Level {lv} has been watching for {watch_h} h — it would have stopped {would} packets"},
            "body": {"bg": "Отвори стълбата, виж кои фабрични правила щяха да спрат и реши дали нивото да спира наистина.",
                     "en": "Open the ladder, see which factory rules would have stopped traffic and decide whether the level should really stop."},
            "why": {"bg": f"Фабричните правила започват задължително в наблюдение. Минаха {watch_h} ч — има достатъчно числа за решение. Нищо не се сменя без твой клик.",
                    "en": f"Factory rules always start in watch mode. {watch_h} h have passed — there are enough numbers to decide. Nothing changes without your click."},
            "evidence": {"period_h": 24, "numbers": {"level": lv, "would_stop": would, "passed": passed}},
            "action": {"type": "navigate", "to": f"/points?level={lv}"},
        })
    if unknown:
        n = len(unknown)
        top = ", ".join(f"{u['channel']} ({u['packets']})" for u in unknown[:4])
        out.append({
            "key": "pt_unknown_channels|*", "kind": "pt_unknown_channels", "subject": None, "severity": "info",
            "title": {"bg": f"{n} непознати канала за 24 ч — прегледай ги", "en": f"{n} unknown channels in 24 h — review them"},
            "body": {"bg": f"Най-шумните: {top}. От DMZ и външната зона непознат канал се спира. Ако някой е наш — направи го познат.",
                     "en": f"Loudest: {top}. From the DMZ and outside zones an unknown channel is stopped. If one is ours — make it known."},
            "why": {"bg": "Показвам ги заедно, за да не затрупвам екрана. Познат канал е такъв, който вече съществува у нас; останалите чакат решение на човек.",
                    "en": "Shown together so the screen is not flooded. A known channel is one that already exists here; the rest wait for a human decision."},
            "evidence": {"period_h": 24, "numbers": {"channels": n}},
            "action": {"type": "navigate", "to": "/points#known"},
        })
    return out


async def gather_zone(pool) -> tuple[list[dict], list[dict]]:
    levels = []
    for z in await pool.fetch("SELECT level, mode, enabled, watch_since FROM zone_levels ORDER BY level"):
        rows = await pool.fetch(
            "SELECT f.id, coalesce(sum(c.n) FILTER (WHERE c.verdict = 'would_deny'), 0) AS w,"
            "       coalesce(sum(c.n) FILTER (WHERE c.verdict = 'pass'), 0) AS p"
            "  FROM filter_rules f LEFT JOIN filter_counters_1m c ON c.rule_id = f.id AND c.minute > now() - interval '24 hours'"
            " WHERE f.factory_level = $1"
            "   AND split_part(f.factory_key, ':', 2) !~ '^(learn|l2block_|out_)'"   # етап 7 се брои отделно
            " GROUP BY f.id", z["level"])
        levels.append({**dict(z), "rules": [r["id"] for r in rows],
                       "would_deny": sum(int(r["w"]) for r in rows), "pass": sum(int(r["p"]) for r in rows)})
    unknown = [{"channel": r["channel"], "packets": int(r["n"])} for r in await pool.fetch(
        "SELECT gc.channel, sum(gc.packets)::bigint AS n FROM gateway_channels gc"
        "  JOIN endpoints e ON e.kind = 'gateway' AND e.ref_id = gc.gateway_id AND e.trust_level >= 4"
        " WHERE gc.last_ts > now() - interval '24 hours' AND gc.channel IS NOT NULL AND gc.channel <> ''"
        "   AND EXISTS (SELECT 1 FROM known_channels)"
        "   AND NOT EXISTS (SELECT 1 FROM known_channels k WHERE k.channel = gc.channel)"
        " GROUP BY gc.channel ORDER BY n DESC LIMIT 50")]
    return levels, unknown


# ---------------------------------------------------------------- етап 4: локален мост

LB_NO_WRITE_H = 24      # копие на линия, без нито един канал за писане, след толкова часа → предложи


def build_lb_advice(rows: list[dict], now: dt.datetime) -> list[dict]:
    """pt_lb_acl      — правата на личния акаунт не са записани в брокера (EMQX върна грешка);
    pt_lb_no_write — копието е свързано, но няма канал, по който да пише (само чете).
    Само предлагат: „Отвори“ води до картата на точката, нищо не се сменя само."""
    out: list[dict] = []
    for r in rows:
        name = r["label"]
        to = f"/points/{r['eid']}"
        if r["acl_error"]:
            out.append({
                "key": f"pt_lb_acl|{r['eid']}", "kind": "pt_lb_acl", "subject": None, "severity": "warn",
                "title": {"bg": f"{name}: правата не са записани в брокера", "en": f"{name}: rights are not stored in the broker"},
                "body": {"bg": "Брокерът (EMQX) не прие списъка за достъп. Докато не се запише, важат старите права. Отвори точката → „Акаунт и права“ → „Запиши правата отново“.",
                         "en": "The broker (EMQX) did not accept the access list. Until it is stored, the old rights apply. Open the point → \"Account and rights\" → \"Store rights again\"."},
                "why": {"bg": "Защитната стена на локалния мост е в брокера — ако правата не са там, MeshGate не може да гарантира кои канали пише копието.",
                        "en": "The local bridge's firewall lives in the broker — without the rights there MeshGate cannot guarantee which channels the copy writes."},
                "evidence": {"period_h": 0, "numbers": {}, "error": str(r["acl_error"])[:200]},
                "action": {"type": "navigate", "to": to + "#lb-account"},
            })
        elif (r["connected"] and not r["write"] and r["created_at"]
              and _hours(now, r["created_at"]) >= LB_NO_WRITE_H):
            out.append({
                "key": f"pt_lb_no_write|{r['eid']}", "kind": "pt_lb_no_write", "subject": None, "severity": "info",
                "title": {"bg": f"{name} само чете — няма канал за писане", "en": f"{name} only reads — no channel to write"},
                "body": {"bg": "Копието е свързано, но не може да внася трафик в мрежата. Ако искаш радиото му да е гейт, отвори „Акаунт и права“ и отметни каналите, по които да пише.",
                         "en": "The copy is connected but cannot bring traffic into the network. If its radio should act as a gateway, open \"Account and rights\" and tick the channels it may write."},
                "why": {"bg": f"Новият акаунт по подразбиране само чете (безопасно). Показвам го, защото е на линия повече от {LB_NO_WRITE_H} ч без нито един канал за писане.",
                        "en": f"A new account only reads by default (safe). Shown because it has been online over {LB_NO_WRITE_H} h without a single write channel."},
                "evidence": {"period_h": LB_NO_WRITE_H, "numbers": {"write_channels": 0}},
                "action": {"type": "navigate", "to": to + "#lb-account"},
            })
    return out


async def gather_lb(pool, connected: set[str] | None) -> list[dict]:
    import json as _json
    rows = []
    for r in await pool.fetch(
            "SELECT e.id AS eid, c.username, c.product, c.instance, c.write_channels, c.acl_error, c.created_at"
            "  FROM endpoints e JOIN mqtt_credentials c ON c.id::text = e.ref_id AND c.kind = 'suite'"
            " WHERE e.kind = 'local_bridge' AND c.instance IS NOT NULL"):
        w = r["write_channels"]
        w = _json.loads(w) if isinstance(w, str) else list(w or [])
        rows.append({"eid": str(r["eid"]), "label": f"{r['product']} · {r['instance']}", "write": w,
                     "acl_error": r["acl_error"], "created_at": r["created_at"],
                     "connected": bool(connected and r["username"] in connected)})
    return rows


# ---------------- етап 5: филтър в ядрото ----------------
#   pt_core_dominant — един гейт носи огромна част от канал, който и други гейтове чуват
#   (случаят Турну-Мъгуреле: гейт спами с канал София) → предложи „спри канал от гейта“.

DOM_MIN_PACKETS = 300
DOM_SHARE = 0.6


def build_core_advice(rows: list[dict], stopped: set[tuple[str, str]]) -> list[dict]:
    """rows: [{gateway, channel, packets, total, gateways, name?}] за 24 ч.
    stopped: (гейт, канал), за които вече има включен филтър в ядрото."""
    out = []
    for r in rows:
        if r["packets"] < DOM_MIN_PACKETS or r["gateways"] < 3 or r["total"] <= 0:
            continue
        share = r["packets"] / r["total"]
        if share < DOM_SHARE or (r["gateway"], r["channel"]) in stopped:
            continue
        who = r.get("name") or r["gateway"]
        pct = round(100 * share)
        out.append({
            "key": f"pt_core_dominant|{r['gateway']}|{r['channel']}", "kind": "pt_core_dominant",
            "subject": {"type": "gateway", "id": r["gateway"]}, "severity": "warn",
            "title": {"bg": f"{who} носи {pct}% от канал {r['channel']} — да го спра ли само от този гейт?",
                      "en": f"{who} carries {pct}% of channel {r['channel']} — stop it from this gateway only?"},
            "body": {"bg": f"{r['packets']} от {r['total']} пакета за 24 ч в канала идват от този гейт, а канала го чуват {r['gateways']} гейта. Филтър в ядрото спира само този канал от този гейт — останалият му трафик продължава.",
                     "en": f"{r['packets']} of {r['total']} packets in the channel in 24 h come from this gateway, while {r['gateways']} gateways hear the channel. A core filter stops only this channel from this gateway — the rest of its traffic goes on."},
            "why": {"bg": "Когато един гейт носи по-голямата част от канал, който и други чуват, най-често повтаря или спами. Предлагам — нищо не се спира без твой клик, а новият филтър започва в наблюдение.",
                    "en": "When one gateway carries most of a channel that others hear too, it usually repeats or spams. This is a suggestion — nothing stops without your click, and a new filter starts in watch mode."},
            "evidence": {"period_h": 24, "numbers": {"packets": r["packets"], "channel_total": r["total"],
                                                     "share_pct": pct, "gateways": r["gateways"]}},
            "action": {"type": "navigate", "to": f"/filters?src={r['gateway']}&ch={r['channel']}#build"},
        })
    return out[:5]


async def gather_core(pool) -> tuple[list[dict], set]:
    rows = await pool.fetch(
        "WITH c AS (SELECT gateway_id, channel, packets FROM gateway_channels"
        "            WHERE last_ts > now() - interval '24 hours' AND channel IS NOT NULL AND channel <> ''),"
        "     t AS (SELECT channel, sum(packets) AS total, count(*) AS gws FROM c GROUP BY channel)"
        " SELECT c.gateway_id, c.channel, c.packets, t.total, t.gws, nr.long_name FROM c JOIN t USING (channel)"
        " LEFT JOIN node_registry nr ON nr.node_id = lower(c.gateway_id)"
        " WHERE c.packets >= $1 AND t.gws >= 3 ORDER BY c.packets DESC LIMIT 50", DOM_MIN_PACKETS)
    stopped = set()
    for r in await pool.fetch("SELECT origin_context FROM filter_rules WHERE enabled AND origin_context ? 'core'"):
        oc = r["origin_context"] if isinstance(r["origin_context"], dict) else json.loads(r["origin_context"])
        if oc["core"].get("to") != "all":
            continue      # спрян само към един мост — в ядрото още тече
        for ch in oc["core"]["channels"]:
            stopped.add((oc["core"]["source"]["id"], ch))
    return ([{"gateway": r["gateway_id"].lower(), "channel": r["channel"], "packets": int(r["packets"]),
              "total": int(r["total"]), "gateways": int(r["gws"]),
              # истинското име; фабричното „Meshtastic xxxx“ = без име → ID
              "name": r["long_name"] if r["long_name"] and not r["long_name"].lower().startswith("meshtastic ") else None}
             for r in rows], stopped)



RELAY_WATCH_H = 24
RELAY_REFUSED_MIN = 5


# ---------------------------------------------------------------- етап 7: опознаване

def build_learn_advice(points: list[dict], now: dt.datetime, list1_n: int | None = None) -> list[dict]:
    """pt_learn_manual — точки, които са минали автоматичните стъпки и чакат човек за списък 2
    (ниво 6: списък 2 се пуска само ръчно). Събрани в един съвет, за да не затрупват екрана.
    pt_learn_held — задържани да слушат по-дълго от 7 дни (забравено „Задръж“)."""
    out: list[dict] = []
    learning = [p for p in points if p["phase"].phase in (0, 1)]
    if list1_n == 0 and learning:
        out.append({
            "key": "pt_list1_empty|*", "kind": "pt_list1_empty", "subject": None, "severity": "warn",
            "title": {"bg": "Списък 1 (общи канали) е празен", "en": "List 1 (common channels) is empty"},
            "body": {"bg": f"{len(learning)} точки се опознават. След първия срок те пускат само общите канали — а такива няма, затова няма да пуснат нищо. Добави общите канали (България, София, LongFast…) в картата „Опознаване и профили“.",
                     "en": f"{len(learning)} points are being learned. After the first deadline they let in only the common channels — there are none, so they will let nothing in. Add the common channels (Bulgaria, Sofia, LongFast…) in the “Learning and profiles” card."},
            "why": {"bg": "Списък 1 се попълва от човек — системата не решава кои канали са общи.",
                    "en": "List 1 is filled in by a person — the system does not decide which channels are common."},
            "evidence": {"period_h": 0, "numbers": {"points": len(learning)}},
            "action": {"type": "navigate", "to": "/points#learn"},
        })
    wait = [p for p in points if p["phase"].phase == 1 and p["phase"].next_phase is None and p["phase"].reason == "auto"]
    if wait:
        n = len(wait)
        top = ", ".join((p.get("name") or p["ref_id"]) for p in wait[:4])
        out.append({
            "key": "pt_learn_manual|*", "kind": "pt_learn_manual", "subject": None, "severity": "info",
            "title": {"bg": f"{n} точки чакат теб за списък 2", "en": f"{n} points wait for you for list 2"},
            "body": {"bg": f"Например: {top}. Общите канали (списък 1) вече влизат. Вторичните (списък 2) на това ниво се пускат само ръчно — „Пусни веднага“ в картата „Опознаване и профили“.",
                     "en": f"For example: {top}. The common channels (list 1) already enter. On this level the secondary ones (list 2) are let in only by hand — “Let in now” in the “Learning and profiles” card."},
            "why": {"bg": "На ниво 6 (външна недоверена) системата не пуска списък 2 сама. Нищо не се сменя без твой клик.",
                    "en": "On level 6 (outside untrusted) the system does not let list 2 in by itself. Nothing changes without your click."},
            "evidence": {"period_h": 0, "numbers": {"points": n}},
            "action": {"type": "navigate", "to": "/points?learn=list1#learn"},
        })
    held = [p for p in points if p["phase"].reason == "hold" and p.get("learn_since")
            and (now - p["learn_since"]).total_seconds() > 7 * 86400]
    for p in held[:10]:
        nm = p.get("name") or p["ref_id"]
        out.append({
            "key": f"pt_learn_held|{p['id']}", "kind": "pt_learn_held", "subject": _subject(p), "severity": "info",
            "title": {"bg": f"„{nm}“ е задържана да слуша повече от 7 дни", "en": f"“{nm}” has been held listening for more than 7 days"},
            "body": {"bg": "Трафикът ѝ не влиза. Ако вече ѝ вярваш — „Опознавай по срока“ или „Пусни веднага“.",
                     "en": "Its traffic does not enter. If you trust it now — “Learn on schedule” or “Let in now”."},
            "why": {"bg": "Задържането е ръчно и няма край — напомням, за да не е забравено.",
                    "en": "Holding is manual and has no end — a reminder so it is not forgotten."},
            "evidence": {"period_h": 168, "numbers": {}},
            "action": {"type": "navigate", "to": f"/points?learn=listen#learn"},
        })
    return out


async def gather_learn(pool) -> list[dict]:
    from ..endpoints.factory import learning_points
    levels = {r["level"]: r for r in await pool.fetch(
        "SELECT level, mode, enabled, learn_list1_h, learn_list2_h FROM zone_levels")}
    async with pool.acquire() as conn:
        pts = await learning_points(conn, levels)
    return [p for p in pts if not p["factory_off"]]
