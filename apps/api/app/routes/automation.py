"""API на автоматизацията (Ф11/8): /v1/automation. RBAC: viewer чете, operator
създава/редактира (изключени) правила + dry-run/validate, admin включва/изключва,
изтрива включени, управлява hook-ове и режима на паритет. Всичко се одитира."""
import json
import secrets as pysecrets
import uuid

from ..testnet.catalog import reserved_name_problem
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from ..automation.model import (ACTION_TYPES, COND_OPS, KNOWN_FIELDS, SEVERITIES, TELEMETRY_METRICS,
                                TRIGGER_KINDS, RuleDefinition, validate_rule)
from ..automation.template import FILTERS, PART_BYTES, VAR_NAMES, render, tokens
from ..channels.secrets import encrypt
from ..security import CurrentUser, audit, may_set, require_admin, require_operator, require_viewer

router = APIRouter(prefix="/v1/automation", tags=["automation"])

SAMPLE_VARS = {
    "long_name": "Хълм север", "short_name": "ХС", "name": "Хълм север", "node_id": "!a1b2c3d4",
    "node": "!a1b2c3d4", "hw_model": "HELTEC_V3", "role": "ROUTER", "text": "Здравей, свят! 👋",
    "channel": "LongFast", "hops": 1, "snr": 5.5, "rssi": -92, "gateway": "!0badcafe",
    "gateway_name": "Гейт покрив", "bridge": "direct", "battery": 18, "voltage": 3.62,
    "temperature": 21.4, "channel_util": 12.5, "lat": 42.6977, "lng": 23.3219,
    "maps_url": "https://www.openstreetmap.org/?mlat=42.6977&mlon=23.3219#map=16/42.6977/23.3219",
    "zone": "двор", "rule_name": "пример", "value": 18, "threshold": 20, "metric": "battery",
    "nodes_online": 23, "time": "14:05", "date": "11.11.2026", "chat_user": "operator",
    "topic": "msh/EU_868/2/e/LongFast/!a1b2c3d4", "severity": "info", "origin": "local",
    "kind": "mesh.telemetry", "digest_daily": "(дневният бриф)", "digest_weekly": "(седмичният бриф)", "link": "http://gate.local/nodes/!a1b2c3d4",
}


def _jl(v, d):
    if isinstance(v, str):
        try:
            return json.loads(v)
        except ValueError:
            return d
    return v if v is not None else d


def _is_admin(u: CurrentUser) -> bool:
    return may_set(u, "automation")


def _out(r, stats: dict | None = None) -> dict:
    s = (stats or {}).get(str(r["id"]), {})
    return {
        "id": str(r["id"]), "name": r["name"], "description": r["description"],
        "enabled": r["enabled"], "origin": r["origin"],
        "trigger": _jl(r["trigger"], {}), "conditions": _jl(r["conditions"], []),
        "actions": _jl(r["actions"], []), "limits": _jl(r["limits"], {}),
        "created_by": r["created_by"], "created_at": r["created_at"].isoformat(),
        "updated_at": r["updated_at"].isoformat(),
        "last_run": s.get("last_run"), "fires_24h": s.get("fires_24h", 0),
    }


async def _stats(pool) -> dict:
    out: dict[str, dict] = {}
    for r in await pool.fetch(
            "SELECT rule_id, count(*) FILTER (WHERE status IN ('fired','shadow','dry_run')) AS n"
            " FROM automation_runs WHERE ts > now() - interval '24 hours' GROUP BY rule_id"):
        out.setdefault(str(r["rule_id"]), {})["fires_24h"] = int(r["n"])
    for r in await pool.fetch(
            "SELECT a.id AS rule_id, x.ts, x.status FROM automation_rules a CROSS JOIN LATERAL"
            " (SELECT ts, status FROM automation_runs WHERE rule_id = a.id ORDER BY ts DESC LIMIT 1) x"):
        out.setdefault(str(r["rule_id"]), {})["last_run"] = {"ts": r["ts"].isoformat(), "status": r["status"]}
    return out


def _check(defn: RuleDefinition) -> dict:
    v = validate_rule(defn)
    if not v["valid"]:
        raise HTTPException(status_code=422, detail="; ".join(v["errors"]))
    return v


def _dump(defn: RuleDefinition) -> tuple:
    return (json.dumps(defn.trigger.model_dump(), ensure_ascii=False),
            json.dumps([c.model_dump() for c in defn.conditions], ensure_ascii=False),
            json.dumps([a.model_dump() for a in defn.actions], ensure_ascii=False),
            json.dumps(defn.limits.model_dump()))


# ------------------------------------------------------------------ статични пътища (преди /{id})

@router.get("/meta")
async def meta(user: CurrentUser = Depends(require_viewer)):
    return {"data": {
        "triggers": list(TRIGGER_KINDS), "condition_ops": list(COND_OPS), "condition_fields": list(KNOWN_FIELDS),
        "actions": list(ACTION_TYPES), "severities": list(SEVERITIES), "metrics": list(TELEMETRY_METRICS),
        "template_vars": list(VAR_NAMES), "template_filters": list(FILTERS), "part_bytes": PART_BYTES,
        "unavailable": {}}}


RULE_TEMPLATES = [
    {"id": "battery-low", "title": "Батерия под 20% (веднъж, с хистерезис)",
     "rule": {"name": "Батерия под 20%", "trigger": {"kind": "mesh.telemetry", "params": {
         "metric": "battery", "op": "lt", "threshold": 20, "hysteresis": 3}},
         "conditions": [], "limits": {"cooldown_s": 3600},
         "actions": [{"type": "notify", "params": {"channel_id": "", "severity": "important",
                                                   "template": "🔋 {name}: батерия {battery}% (праг {threshold}%)"}}]}},
    {"id": "new-node", "title": "Нов възел в мрежата",
     "rule": {"name": "Нов възел", "trigger": {"kind": "node.new", "params": {}}, "conditions": [],
              "actions": [{"type": "notify", "params": {"channel_id": "", "template": "🆕 Нов възел: {name} ({node_id}) през {gateway_name}"}}]}},
    {"id": "sos-text", "title": "Съобщение със „SOS“",
     "rule": {"name": "SOS в текст", "trigger": {"kind": "mesh.text", "params": {}},
              "conditions": [{"field": "text", "op": "contains", "value": "SOS"}],
              "actions": [{"type": "notify", "params": {"channel_id": "", "severity": "critical", "template": "🆘 {name}: {text|trunc:120}"}}]}},
    {"id": "daily-brief", "title": "Дневен бриф в 06:00 (Europe/Sofia)",
     "rule": {"name": "Дневен бриф 06:00", "trigger": {"kind": "schedule", "params": {"cron": "0 6 * * *"}}, "conditions": [],
              "actions": [{"type": "notify", "params": {"channel_id": "", "template": "{digest_daily}"}}]}},
    {"id": "weekly-brief", "title": "Седмичен бриф, понеделник 07:00",
     "rule": {"name": "Седмичен бриф", "trigger": {"kind": "schedule", "params": {"cron": "0 7 * * mon"}}, "conditions": [],
              "actions": [{"type": "notify", "params": {"channel_id": "", "template": "{digest_weekly}"}}]}},
    {"id": "weekly-report", "title": "Седмичен отчет (HTML по имейл, текст в Telegram), понеделник 08:00",
     "rule": {"name": "Седмичен отчет", "trigger": {"kind": "schedule", "params": {"cron": "0 8 * * mon"}}, "conditions": [],
              "actions": [{"type": "notify", "params": {"channel_id": "", "title": "MeshGate — седмичен отчет",
                                                        "template": "{weekly_report}"}}]}},
    {"id": "critical-open", "title": "Критично събитие (отворено)",
     "rule": {"name": "Критично събитие", "trigger": {"kind": "critical.opened", "params": {}}, "conditions": [],
              "actions": [{"type": "notify", "params": {"channel_id": "", "severity": "critical"}}]}},
]


@router.get("/templates")
async def templates(user: CurrentUser = Depends(require_viewer)):
    """Готови правила за „създай от шаблон“ (channel_id се избира в UI)."""
    return {"data": RULE_TEMPLATES}


@router.get("/stats")
async def stats(request: Request, user: CurrentUser = Depends(require_viewer)):
    return {"data": request.app.state.automation.stats()}


class RenderIn(BaseModel):
    template: str = Field(max_length=4000)
    node_id: str | None = Field(default=None, max_length=32)
    vars: dict = Field(default_factory=dict)


@router.post("/render")
async def render_preview(body: RenderIn, request: Request, user: CurrentUser = Depends(require_viewer)):
    """Текст + брой UTF-8 байтове + оценка на частите (200 B). С node_id имената и
    последните метрики са на реалния възел; иначе — примерни стойности."""
    v = dict(SAMPLE_VARS)
    pool, auto = request.app.state.pool, request.app.state.automation
    if body.node_id:
        nid = body.node_id.lower()
        from ..automation.events import AutoEvent
        rows = await pool.fetch(
            "SELECT e.payload->'decoded' AS d FROM events e JOIN devices d ON d.id = e.device_id"
            " WHERE d.external_id = $1 ORDER BY e.ts DESC LIMIT 30", nid)
        vals: dict = {}
        for r in reversed(rows):
            d = _jl(r["d"], {})
            if isinstance(d, dict):
                vals.update({k: x for k, x in d.items() if x is not None and not isinstance(x, (dict, list))})
        ev = AutoEvent("render", node_id=nid, vars={k: vals.get(k) for k in (
            "battery", "voltage", "temperature", "channel_util", "snr", "rssi", "lat", "lng", "text", "channel", "gateway")})
        real = await auto.enrich(ev)
        v.update({k: x for k, x in real.items() if x is not None})
    v.update({k: x for k, x in (body.vars or {}).items() if isinstance(k, str)})
    r = render(body.template, v)
    out = r.as_dict()
    out["vars_used"] = {t.strip("{}").split("|")[0]: v.get(t.strip("{}").split("|")[0]) for t in tokens(body.template)
                        if t.strip("{}").split("|")[0] in v}
    return {"data": out}


@router.post("/validate")
async def validate(defn: RuleDefinition, user: CurrentUser = Depends(require_operator)):
    return {"data": validate_rule(defn)}


class DryRunIn(BaseModel):
    rule: RuleDefinition
    hours: int = Field(default=24, ge=1, le=168)
    limit: int = Field(default=500, ge=10, le=2000)


@router.post("/dry-run")
async def dry_run(body: DryRunIn, request: Request, user: CurrentUser = Depends(require_operator)):
    """Върху последните подходящи събития, БЕЗ странични ефекти (нищо не се праща,
    не се записва състояние/журнал)."""
    v = validate_rule(body.rule)
    if not v["valid"]:
        raise HTTPException(status_code=422, detail="; ".join(v["errors"]))
    res = await request.app.state.automation.dry_run(body.rule, body.hours, body.limit)
    return {"data": {**res, "warnings": v["warnings"]}}


@router.get("/parity")
async def parity(request: Request, hours: int = 24, user: CurrentUser = Depends(require_viewer)):
    return {"data": await request.app.state.automation.parity_stats(min(max(hours, 1), 168))}


class ModeIn(BaseModel):
    mode: str = Field(pattern=r"^(legacy|new)$")


@router.post("/parity/mode")
async def set_parity_mode(body: ModeIn, request: Request, user: CurrentUser = Depends(require_admin)):
    pool, auto = request.app.state.pool, request.app.state.automation
    cur = await pool.fetchval("SELECT value FROM settings WHERE key='automation'")
    cfg = _jl(cur, {}) if cur else {}
    cfg["parity_mode"] = body.mode
    await pool.execute(
        "INSERT INTO settings (key, value) VALUES ('automation', $1::jsonb)"
        " ON CONFLICT (key) DO UPDATE SET value=$1::jsonb, updated_at=now()", json.dumps(cfg))
    await auto.reload()
    await audit(pool, user, "automation.parity_mode", body.mode)
    return {"data": {"mode": auto.mode}}


class EventsOutIn(BaseModel):
    enabled: bool = True
    kinds: list[str] = Field(default_factory=list, max_length=64)


@router.get("/events-out")
async def get_events_out(request: Request, user: CurrentUser = Depends(require_viewer)):
    return {"data": request.app.state.automation.events_out}


@router.put("/events-out")
async def put_events_out(body: EventsOutIn, request: Request, user: CurrentUser = Depends(require_admin)):
    pool, auto = request.app.state.pool, request.app.state.automation
    cur = await pool.fetchval("SELECT value FROM settings WHERE key='automation'")
    cfg = _jl(cur, {}) if cur else {}
    cfg["events_out"] = {"enabled": body.enabled, "kinds": [k[:48] for k in body.kinds]}
    await pool.execute(
        "INSERT INTO settings (key, value) VALUES ('automation', $1::jsonb)"
        " ON CONFLICT (key) DO UPDATE SET value=$1::jsonb, updated_at=now()", json.dumps(cfg))
    await auto.reload()
    await audit(pool, user, "automation.events_out", ",".join(body.kinds)[:200])
    return {"data": auto.events_out}


# ---- hook-ове (A15) ----

class HookIn(BaseModel):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{2,39}$")
    note: str | None = Field(default=None, max_length=200)


@router.get("/hooks")
async def list_hooks(request: Request, user: CurrentUser = Depends(require_viewer)):
    rows = await request.app.state.pool.fetch("SELECT id, enabled, note, created_at FROM automation_hooks ORDER BY id")
    return {"data": [{"id": r["id"], "enabled": r["enabled"], "note": r["note"], "url": f"/v1/hooks/{r['id']}",
                      "created_at": r["created_at"].isoformat()} for r in rows]}


@router.post("/hooks", status_code=201)
async def create_hook(body: HookIn, request: Request, user: CurrentUser = Depends(require_admin)):
    """Тайната се връща САМО сега. Подпис: HMAC-SHA256 над `<X-MeshGate-Timestamp>.<тяло>`
    в `X-MeshGate-Signature: sha256=<hex>` (±5 мин)."""
    pool = request.app.state.pool
    secret = pysecrets.token_urlsafe(32)
    try:
        await pool.execute("INSERT INTO automation_hooks (id, secret_enc, note) VALUES ($1,$2,$3)",
                           body.id, encrypt({"secret": secret}), body.note)
    except Exception:
        raise HTTPException(status_code=409, detail="hook с такова id вече съществува")
    await audit(pool, user, "automation.hook.create", body.id)
    return {"data": {"id": body.id, "secret": secret, "url": f"/v1/hooks/{body.id}",
                     "signing": "X-MeshGate-Signature: sha256=HMAC_SHA256(secret, '<X-MeshGate-Timestamp>.<body>')"}}


@router.delete("/hooks/{hook_id}")
async def delete_hook(hook_id: str, request: Request, user: CurrentUser = Depends(require_admin)):
    n = await request.app.state.pool.execute("DELETE FROM automation_hooks WHERE id=$1", hook_id)
    if n == "DELETE 0":
        raise HTTPException(status_code=404, detail="няма такъв hook")
    await audit(request.app.state.pool, user, "automation.hook.delete", hook_id)
    return {"data": {"deleted": hook_id}}


# ------------------------------------------------------------------ правила

@router.get("")
async def list_rules(request: Request, origin: str = "all", user: CurrentUser = Depends(require_viewer)):
    pool = request.app.state.pool
    rows = await pool.fetch(
        "SELECT * FROM automation_rules WHERE ($1 = 'all' OR origin = $1) ORDER BY origin, created_at", origin)
    st = await _stats(pool)
    return {"data": [_out(r, st) for r in rows]}


@router.post("", status_code=201)
async def create_rule(defn: RuleDefinition, request: Request, user: CurrentUser = Depends(require_operator)):
    bad_name = reserved_name_problem(defn.name, user.username)
    if bad_name:
        raise HTTPException(status_code=422, detail=bad_name)
    v = _check(defn)
    pool = request.app.state.pool
    # операторът създава САМО изключени правила — включването е решение на админ
    enabled = defn.enabled and _is_admin(user)
    t, c, a, lim = _dump(defn)
    try:
        r = await pool.fetchrow(
            "INSERT INTO automation_rules (name, description, enabled, trigger, conditions, actions, limits, created_by)"
            " VALUES ($1,$2,$3,$4::jsonb,$5::jsonb,$6::jsonb,$7::jsonb,$8) RETURNING *",
            defn.name, defn.description, enabled, t, c, a, lim, user.username)
    except Exception:
        raise HTTPException(status_code=409, detail="правило с такова име вече съществува")
    await request.app.state.automation.reload()
    await audit(pool, user, "automation.create", defn.name, str(r["id"]))
    return {"data": {**_out(r), "warnings": v["warnings"],
                     "note": None if enabled == defn.enabled else "създадено изключено — включването е за admin"}}


@router.get("/{rule_id}")
async def get_rule(rule_id: str, request: Request, user: CurrentUser = Depends(require_viewer)):
    r = await _get(request, rule_id)
    return {"data": _out(r, await _stats(request.app.state.pool))}


async def _get(request: Request, rule_id: str):
    try:
        uuid.UUID(rule_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="няма такова правило")
    r = await request.app.state.pool.fetchrow("SELECT * FROM automation_rules WHERE id=$1::uuid", rule_id)
    if r is None:
        raise HTTPException(status_code=404, detail="няма такова правило")
    return r


@router.put("/{rule_id}")
async def update_rule(rule_id: str, defn: RuleDefinition, request: Request,
                      user: CurrentUser = Depends(require_operator)):
    bad_name = reserved_name_problem(defn.name, user.username)
    if bad_name:
        raise HTTPException(status_code=422, detail=bad_name)
    old = await _get(request, rule_id)
    if old["origin"] == "parity":
        raise HTTPException(status_code=409, detail="парити правилата се управляват от каналите")
    if old["origin"] == "simple":
        raise HTTPException(status_code=409, detail="това правило се управлява от Известия → „Кажи ми, когато…“")
    if old["enabled"] and not _is_admin(user):
        raise HTTPException(status_code=403, detail="включено правило се редактира само от admin (първо го изключи)")
    v = _check(defn)
    t, c, a, lim = _dump(defn)
    enabled = old["enabled"] if not _is_admin(user) else defn.enabled
    try:
        r = await request.app.state.pool.fetchrow(
            "UPDATE automation_rules SET name=$2, description=$3, enabled=$4, trigger=$5::jsonb,"
            " conditions=$6::jsonb, actions=$7::jsonb, limits=$8::jsonb, updated_at=now()"
            " WHERE id=$1::uuid RETURNING *", rule_id, defn.name, defn.description, enabled, t, c, a, lim)
    except Exception:
        raise HTTPException(status_code=409, detail="правило с такова име вече съществува")
    # промененият тригер/праг започва начисто (старият хистерезис не важи)
    await request.app.state.pool.execute("DELETE FROM automation_state WHERE scope=$1", rule_id)
    request.app.state.automation.states.pop(rule_id, None)
    await request.app.state.automation.reload()
    await audit(request.app.state.pool, user, "automation.update", defn.name, rule_id)
    return {"data": {**_out(r), "warnings": v["warnings"]}}


@router.delete("/{rule_id}")
async def delete_rule(rule_id: str, request: Request, user: CurrentUser = Depends(require_operator)):
    old = await _get(request, rule_id)
    if old["origin"] == "parity":
        raise HTTPException(status_code=409, detail="парити правилата се махат със самия канал")
    if old["origin"] == "simple":
        raise HTTPException(status_code=409, detail="изключи го от Известия → „Кажи ми, когато…“")
    if old["enabled"] and not _is_admin(user):
        raise HTTPException(status_code=403, detail="включено правило се трие само от admin")
    pool = request.app.state.pool
    await pool.execute("DELETE FROM automation_rules WHERE id=$1::uuid", rule_id)
    await pool.execute("DELETE FROM automation_state WHERE scope=$1", rule_id)
    await pool.execute("DELETE FROM automation_runs WHERE rule_id=$1::uuid", rule_id)
    request.app.state.automation.states.pop(rule_id, None)
    await request.app.state.automation.reload()
    await audit(pool, user, "automation.delete", old["name"], rule_id)
    return {"data": {"deleted": rule_id}}


async def _set_enabled(request: Request, rule_id: str, enabled: bool, user) -> dict:
    old = await _get(request, rule_id)
    if enabled and old["origin"] == "user":
        defn = RuleDefinition.model_validate({
            "name": old["name"], "trigger": _jl(old["trigger"], {}), "conditions": _jl(old["conditions"], []),
            "actions": _jl(old["actions"], []), "limits": _jl(old["limits"], {})})
        _check(defn)
    pool = request.app.state.pool
    r = await pool.fetchrow("UPDATE automation_rules SET enabled=$2, updated_at=now() WHERE id=$1::uuid RETURNING *",
                            rule_id, enabled)
    await request.app.state.automation.reload()
    await audit(pool, user, "automation.enable" if enabled else "automation.disable", old["name"], rule_id)
    return {"data": _out(r)}


@router.post("/{rule_id}/enable")
async def enable_rule(rule_id: str, request: Request, user: CurrentUser = Depends(require_admin)):
    return await _set_enabled(request, rule_id, True, user)


@router.post("/{rule_id}/disable")
async def disable_rule(rule_id: str, request: Request, user: CurrentUser = Depends(require_admin)):
    return await _set_enabled(request, rule_id, False, user)


@router.get("/{rule_id}/runs")
async def rule_runs(rule_id: str, request: Request, limit: int = 50, status: str | None = None,
                    user: CurrentUser = Depends(require_viewer)):
    await _get(request, rule_id)
    rows = await request.app.state.pool.fetch(
        "SELECT id, ts, kind, node_id, status, reason, shadow, trace FROM automation_runs"
        " WHERE rule_id=$1::uuid AND ($3::text IS NULL OR status=$3) ORDER BY id DESC LIMIT $2",
        rule_id, min(max(limit, 1), 500), status)
    names = request.app.state.names
    out = []
    for r in rows:
        title = None
        if r["node_id"] and names is not None:
            try:
                title = (await names.info(r["node_id"]))["title"]
            except Exception:
                pass
        out.append({"id": r["id"], "ts": r["ts"].isoformat(), "kind": r["kind"], "node_id": r["node_id"],
                    "node_name": title, "status": r["status"], "reason": r["reason"], "shadow": r["shadow"],
                    "trace": _jl(r["trace"], {})})
    return {"data": out}
