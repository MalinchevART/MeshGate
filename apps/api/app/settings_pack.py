"""№29: пакет настройки (без данни и БЕЗ тайните) — износ/внос на правила, филтри, зони, защити, мостове,
канали за известия, цели на изхода и автоматизации като един JSON; преглед на разликите преди внос.
Внос = само admin + запис в одита. Липсващите отсреща елементи НЕ се трият; новите идват изключени."""
from __future__ import annotations

import json
import re

FORMAT = "meshgate-settings-pack"
VERSION = 1

# секция → {table, key (естествен ключ), cols (износвани), json (jsonb колони), enabled (колона за „включено“)}
SECTIONS: dict[str, dict] = {
    "routing_rules": {"table": "routing_rules", "key": ["name"], "enabled": "enabled",
                      "cols": ["name", "description", "enabled", "priority", "execution_mode", "definition"], "json": ["definition"]},
    "filter_rules": {"table": "filter_rules", "key": ["name"], "enabled": "enabled",
                     "where": "COALESCE(origin_context->>'draft','') <> 'true' AND factory_key IS NULL",   # фабричните се правят сами
                     "cols": ["name", "enabled", "mode", "stage", "priority", "match", "action", "params", "active"],
                     "json": ["match", "params"], "defaults": {"mode": "dry_run"}},
    "zone_policy": {"table": "zone_policy", "key": ["src_zone", "dst_zone"],
                    "cols": ["src_zone", "dst_zone", "action", "params", "note", "active"], "json": ["params"]},
    "bridges": {"table": "bridge_configs", "key": ["name"], "enabled": "enabled",
                "cols": ["name", "enabled", "direction", "remote_host", "remote_port", "tls_mode", "allow_internal",
                         "topic_map", "rate_limit_per_min", "remote_username"], "json": ["topic_map"]},
    "notification_channels": {"table": "notification_channels", "key": ["name"], "enabled": "enabled",
                              "cols": ["name", "kind", "topic_pattern", "config", "min_interval_s", "enabled"], "json": ["config"]},
    "outbound_targets": {"table": "outbound_targets", "key": ["name"], "enabled": "enabled",
                         "cols": ["name", "enabled", "channel", "channel_index", "gateway_id", "root_topic", "preset",
                                  "ha_allowed", "nodered_allowed", "n8n_allowed", "ext_allowed", "notes"], "json": []},
    "automation_rules": {"table": "automation_rules", "key": ["name"], "enabled": "enabled",
                         "where": "origin = 'user'",
                         "cols": ["name", "description", "enabled", "trigger", "conditions", "actions", "limits"],
                         "json": ["trigger", "conditions", "actions", "limits"]},
}
# bridge_guards се обработват отделно (ключ = име на моста + защита)
GUARDS = "bridge_guards"
ALL = list(SECTIONS) + [GUARDS]

_SECRET = re.compile(r"(token|password|passwd|secret|api[_-]?key|apikey|psk|private|credential|auth|webhook|url|smtp)", re.I)


def scrub(obj):
    """Маха тайните от config (по име на ключа). webhook „url“ също се маха — често носи токен."""
    if isinstance(obj, dict):
        return {k: scrub(v) for k, v in obj.items() if not _SECRET.search(str(k))}
    if isinstance(obj, list):
        return [scrub(v) for v in obj]
    return obj


def _jv(v):
    if isinstance(v, str):
        try:
            return json.loads(v)
        except Exception:
            return v
    return v


def row_out(sec: str, r: dict) -> dict:
    spec = SECTIONS[sec]
    out = {}
    for c in spec["cols"]:
        v = r.get(c)
        if c in spec["json"]:
            v = _jv(v)
        if hasattr(v, "isoformat"):
            v = v.isoformat()
        out[c] = v
    if sec == "notification_channels":
        out["config"] = scrub(out.get("config") or {})
    elif sec in MASKED:
        out[MASKED[sec]] = mask(out.get(MASKED[sec]))
    return out


# адресите на webhook/HTTP често носят токен → в пакета излиза само „скрито“; при внос остава този отсам
MASKED = {"routing_rules": "definition", "automation_rules": "actions"}
HIDDEN_URL = "https://hidden.invalid/"


def mask(obj):
    if isinstance(obj, dict):
        return {k: (HIDDEN_URL if k == "url" and v else mask(v)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [mask(v) for v in obj]
    return obj


def unmask(new, old):
    """Връща местните адреси на скритите места (по същото място в структурата)."""
    if isinstance(new, dict):
        o = old if isinstance(old, dict) else {}
        return {k: (o.get(k) or v) if v == HIDDEN_URL else unmask(v, o.get(k)) for k, v in new.items()}
    if isinstance(new, list):
        o = old if isinstance(old, list) else []
        return [unmask(v, o[i] if i < len(o) else None) for i, v in enumerate(new)]
    return new


def key_of(sec: str, row: dict) -> str:
    if sec == GUARDS:
        return f"{row['bridge']}|{row['guard']}"
    return "|".join(str(row.get(k)) for k in SECTIONS[sec]["key"])


def diff_section(sec: str, current: list[dict], incoming: list[dict]) -> dict:
    """Чиста функция: {added, changed:[{key, fields}], same, only_here}."""
    cur = {key_of(sec, r): r for r in current}
    seen, added, changed, same = set(), [], [], 0
    for r in incoming:
        k = key_of(sec, r)
        seen.add(k)
        c = cur.get(k)
        if c is None:
            added.append(k)
            continue
        fields = [f for f in r if f in c and r[f] != c[f] and not (sec == "notification_channels" and f == "config" and _cfg_same(r[f], c[f]))]
        if fields:
            changed.append({"key": k, "fields": fields})
        else:
            same += 1
    return {"added": added, "changed": changed, "same": same, "only_here": sorted(set(cur) - seen)}


def _cfg_same(a, b) -> bool:
    return scrub(a or {}) == scrub(b or {})


def validate(pack) -> str | None:
    if not isinstance(pack, dict) or pack.get("format") != FORMAT:
        return "не е пакет настройки на MeshGate (липсва format)"
    if int(pack.get("version") or 0) > VERSION:
        return "пакетът е от по-нова версия на Гейта"
    if not isinstance(pack.get("sections"), dict):
        return "липсват секции"
    for k, v in pack["sections"].items():
        if k not in ALL:
            return f"непозната секция: {k}"
        if not isinstance(v, list) or not all(isinstance(x, dict) for x in v):
            return f"секция {k}: очаква се списък от обекти"
    return None


async def export_pack(pool, sections: list[str] | None = None) -> dict:
    sel = [s for s in (sections or ALL) if s in ALL]
    out: dict[str, list] = {}
    for sec in sel:
        if sec == GUARDS:
            rows = await pool.fetch("SELECT b.name AS bridge, g.guard, g.enabled, g.mode, g.params FROM bridge_guards g"
                                    " JOIN bridge_configs b ON b.id = g.bridge_id ORDER BY b.name, g.guard")
            out[sec] = [{"bridge": r["bridge"], "guard": r["guard"], "enabled": r["enabled"], "mode": r["mode"], "params": _jv(r["params"])} for r in rows]
            continue
        spec = SECTIONS[sec]
        where = f" WHERE {spec['where']}" if spec.get("where") else ""
        rows = await pool.fetch(f"SELECT {', '.join(spec['cols'])} FROM {spec['table']}{where} ORDER BY {', '.join(spec['key'])}")
        out[sec] = [row_out(sec, dict(r)) for r in rows]
    return {"format": FORMAT, "version": VERSION, "secrets": "excluded", "sections": out}


async def preview(pool, pack: dict) -> dict:
    cur = (await export_pack(pool, list(pack["sections"])))["sections"]
    secs = {}
    for sec, rows in pack["sections"].items():
        secs[sec] = diff_section(sec, cur.get(sec, []), rows)
    tot = {"added": sum(len(d["added"]) for d in secs.values()), "changed": sum(len(d["changed"]) for d in secs.values())}
    return {"sections": secs, "totals": tot, "note": "Липсващите тук елементи не се трият; новите се внасят изключени."}


def _cast(spec, col, i):
    return f"${i}::jsonb" if col in spec["json"] else f"${i}"


async def apply_pack(conn, pack: dict, *, apply_enabled: bool = False, only: list[str] | None = None) -> dict:
    """Изпълнява се в транзакция от извикващия. Нови → изключени (освен apply_enabled)."""
    res: dict[str, dict] = {}
    for sec, rows in pack["sections"].items():
        if only is not None and sec not in only:
            continue
        added = updated = 0
        if sec == GUARDS:
            for r in rows:
                bid = await conn.fetchval("SELECT id FROM bridge_configs WHERE name = $1", r.get("bridge"))
                if bid is None:
                    continue                                   # мостът го няма — пропуска се
                ex = await conn.fetchval("SELECT 1 FROM bridge_guards WHERE bridge_id=$1 AND guard=$2", bid, r["guard"])
                mode = r.get("mode") if r.get("mode") in ("enforce", "monitor") else "monitor"
                await conn.execute(
                    "INSERT INTO bridge_guards (bridge_id, guard, enabled, mode, params) VALUES ($1,$2,$3,$4,$5::jsonb)"
                    " ON CONFLICT (bridge_id, guard) DO UPDATE SET enabled=EXCLUDED.enabled, mode=EXCLUDED.mode, params=EXCLUDED.params",
                    bid, r["guard"], bool(r.get("enabled", True)), mode, json.dumps(r.get("params") or {}))
                updated, added = (updated + 1, added) if ex else (updated, added + 1)
            res[sec] = {"added": added, "updated": updated}
            continue
        spec = SECTIONS[sec]
        cols = [c for c in spec["cols"]]
        for r in rows:
            vals = {c: r.get(c) for c in cols if c in r}
            for c in spec["json"]:
                if c in vals:
                    vals[c] = json.dumps(vals[c] if vals[c] is not None else ({} if c != "conditions" and c != "actions" and c != "topic_map" else []))
            if sec == "notification_channels":
                vals["config"] = json.dumps(scrub(r.get("config") or {}))
            kc = spec["key"]
            where = " AND ".join(f"{k} = ${i + 1}" for i, k in enumerate(kc))
            ex = await conn.fetchrow(f"SELECT * FROM {spec['table']} WHERE {where} LIMIT 1", *[vals.get(k) for k in kc])
            if ex is None:
                ins = dict(vals)
                en = spec.get("enabled")
                hidden = sec in MASKED and HIDDEN_URL in str(ins.get(MASKED[sec]))
                if en and (not apply_enabled or hidden):         # без истинския адрес правилото не тръгва
                    ins[en] = False
                for k, v in spec.get("defaults", {}).items():
                    if not apply_enabled:
                        ins[k] = v
                names = list(ins)
                ph = ", ".join(_cast(spec, c, i + 1) for i, c in enumerate(names))
                await conn.execute(f"INSERT INTO {spec['table']} ({', '.join(names)}) VALUES ({ph})", *[ins[c] for c in names])
                added += 1
            else:
                upd = {c: v for c, v in vals.items() if c not in kc}
                en = spec.get("enabled")
                if en and not apply_enabled:
                    upd.pop(en, None)                           # състоянието „включено“ на този компютър се пази
                    for k in spec.get("defaults", {}):
                        upd.pop(k, None)                        # и режимът: наблюдение не става „спира наистина“ тихо
                if sec in MASKED and MASKED[sec] in upd:
                    upd[MASKED[sec]] = json.dumps(unmask(json.loads(upd[MASKED[sec]]), _jv(ex[MASKED[sec]])))
                if sec == "automation_rules" and "limits" in upd and not apply_enabled:
                    lim, was = json.loads(upd["limits"]) or {}, _jv(ex["limits"]) or {}
                    lim["dry_run"] = bool(was.get("dry_run", False))
                    upd["limits"] = json.dumps(lim)
                if sec == "notification_channels" and "config" in upd:
                    old = _jv(ex["config"]) or {}
                    merged = {**old, **json.loads(upd["config"])}   # тайните отсам остават
                    upd["config"] = json.dumps(merged)
                if upd:
                    names = list(upd)
                    sets = ", ".join(f"{c} = {_cast(spec, c, i + 1)}" for i, c in enumerate(names))
                    n = len(names)
                    cond = " AND ".join(f"{k} = ${n + i + 1}" for i, k in enumerate(kc))
                    await conn.execute(f"UPDATE {spec['table']} SET {sets} WHERE {cond}", *[upd[c] for c in names], *[vals.get(k) for k in kc])
                updated += 1
        res[sec] = {"added": added, "updated": updated}
    return res
