"""/v1/measure/* — „MeshGate като измервателен уред“. Всичко за четене е viewer; ръчното
преизчисляване е admin. Имената са през резолвера (безименен = ID-то му). Числата носят
период и флаг `approx`, когато са приблизителни."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request

import datetime as dt
import re

from ..measure import capture, counter, findings, hops, keystone, photometry, reach, roles, runner
from ..measure.common import WINDOWS, node_hex, node_int
from ..names import role_name
from ..security import CurrentUser, require_admin, require_viewer

GW_RE = re.compile(r"^![0-9a-f]{8}$")
router = APIRouter(prefix="/v1/measure", tags=["measure"])


def _win(w: str) -> str:
    if w not in WINDOWS:
        raise HTTPException(status_code=422, detail="bad_window")
    return w


async def _label(request: Request, ids: list[str]) -> dict[str, dict]:
    names = getattr(request.app.state, "names", None)
    if names is None:
        return {i: {"id": i, "title": i} for i in ids}
    info = await names.many(ids)
    return {i: {"id": i, "title": info[i]["title"], "badge": info[i].get("badge"),
                "origin": info[i].get("origin")} for i in ids}


def _delivery_row(r, lab: dict) -> dict:
    return {"node": lab, "window": r["win"], "packets": r["pkts"], "heard": r["pairs"],
            "missed": r["holes"], "breaks": r["breaks"],
            "counter_share": round(float(r["share_counter"]), 3), "has_counter": r["has_counter"],
            "delivery": None if r["delivery"] is None else round(float(r["delivery"]), 4),
            "approx": True, "note": counter.APPROX_NOTE,
            "computed_at": r["computed_at"].isoformat()}


@router.get("/delivery")
async def delivery(request: Request, window: str = "24h", limit: int = 200,
                   user: CurrentUser = Depends(require_viewer)):
    """Процент доставка по подател (горна граница). Само податели с брояч и ≥50 пакета."""
    w = _win(window)
    limit = min(max(limit, 1), 2000)
    rows = await request.app.state.pool.fetch(
        "SELECT * FROM measure_delivery WHERE win = $1 AND has_counter ORDER BY delivery ASC, pkts DESC LIMIT $2", w, limit)
    labs = await _label(request, [node_hex(r["mesh_from"]) for r in rows])
    return {"data": {"window": w, "min_packets": counter.MIN_PKTS, "approx": True,
                     "explain": _EXPLAIN_DELIVERY,
                     "items": [_delivery_row(r, labs[node_hex(r["mesh_from"])]) for r in rows]}}


@router.get("/delivery/{node_id}")
async def delivery_node(request: Request, node_id: str, user: CurrentUser = Depends(require_viewer)):
    try:
        n = node_int(node_id)
    except ValueError:
        raise HTTPException(status_code=422, detail="bad_node_id")
    rows = await request.app.state.pool.fetch(
        "SELECT * FROM measure_delivery WHERE mesh_from = $1 ORDER BY win", n)
    lab = (await _label(request, [node_hex(n)]))[node_hex(n)]
    return {"data": {"node": lab, "min_packets": counter.MIN_PKTS, "approx": True,
                     "explain": _EXPLAIN_DELIVERY,
                     "windows": {r["win"]: _delivery_row(r, lab) for r in rows}}}


_EXPLAIN_DELIVERY = (
    "Фърмуерът номерира пакетите с брояч. Пропуск в номерата е пакет, излъчен от нода, "
    "но нечут от нито един гейт. Доставка = чути / излъчени. Приблизително: горна граница, "
    "защото нодът праща и по други канали, които не виждаме; смята се само при поне "
    f"{counter.MIN_PKTS} пакета за периода.")


@router.get("/status")
async def status(request: Request, user: CurrentUser = Depends(require_viewer)):
    rows = await request.app.state.pool.fetch("SELECT * FROM measure_runs ORDER BY job")
    return {"data": {"jobs": [{"job": r["job"], "last_ok": r["last_ok"].isoformat() if r["last_ok"] else None,
                               "last_error": r["last_error"], "duration_s": r["duration_s"], "rows": r["rows"]}
                              for r in rows]}}


@router.post("/run")
async def run_now(request: Request, only: str | None = None, user: CurrentUser = Depends(require_admin)):
    """Ръчно преизчисляване (всички задачи или само с това име/префикс)."""
    res = await runner.run_once({"pool": request.app.state.pool, "names": getattr(request.app.state, "names", None),
                                 "on_anomaly": getattr(request.app.state, "measure_on_anomaly", None)},
                                only=only, force=True)
    return {"data": res}


_EXPLAIN_HEARING = (
    "За един и същ пакет, чут от два гейта на хоп 0, разликата в SNR не зависи от подателя — "
    "остава само разликата между двата приемника. Стабилната дневна разлика е нормата; ако един "
    f"гейт се отклони с повече от {photometry.THRESH_DB:.0f} dB спрямо няколко партньора едновременно, "
    "той е оглушал (антена, конектор, нов шум).")


def _ref() -> dt.date:
    return dt.datetime.now(dt.timezone.utc).date()


@router.get("/hearing")
async def hearing(request: Request, user: CurrentUser = Depends(require_viewer)):
    """Слух на всеки гейт спрямо съседите: най-новото отклонение от нормата и флаг „оглушал“."""
    ev = photometry.evaluate(await photometry.load_series(request.app.state.pool), _ref())
    labs = await _label(request, sorted(ev["gateways"]))
    items = [{"gateway": labs[g], "deaf": d["deaf"], "deaf_db": d["deaf_db"], "partners": d["n_partners"],
              "partners_off": d["n_dev"],
              "worst_db": round(-d["partners"][0]["dev"], 1) if d["partners"] and d["partners"][0]["dev"] < 0 else 0.0}
             for g, d in ev["gateways"].items()]
    items.sort(key=lambda x: (not x["deaf"], -x["worst_db"]))
    return {"data": {"threshold_db": photometry.THRESH_DB, "min_common_per_day": photometry.MIN_N,
                     "explain": _EXPLAIN_HEARING, "items": items}}


@router.get("/gateways/{gw}/hearing")
async def gateway_hearing(request: Request, gw: str, days: int = 14,
                          user: CurrentUser = Depends(require_viewer)):
    """„Слух спрямо съседите“: по партньор — дневна медиана SNR(този гейт) − SNR(партньора), нормата и
    отклонението на най-новия ден."""
    gw = gw.lower()
    if not GW_RE.match(gw):
        raise HTTPException(status_code=422, detail="bad_gateway_id")
    days = min(max(days, 3), 90)
    series = await photometry.load_series(request.app.state.pool, days=max(days, photometry.BASE_DAYS + 1), gw=gw)
    ev = photometry.evaluate(series, _ref())
    me = ev["gateways"].get(gw)
    partners = sorted({b if a == gw else a for (a, b) in series})
    labs = await _label(request, [gw] + partners)
    cutoff = _ref() - dt.timedelta(days=days)
    out = []
    for p in partners:
        a, b = (gw, p) if gw < p else (p, gw)
        sign = 1.0 if a == gw else -1.0
        hist = [{"day": d.isoformat(), "n": n, "diff_db": round(sign * m, 2)}
                for d, (n, m) in sorted(series[(a, b)].items()) if d >= cutoff]
        dv = next((x for x in (me or {}).get("partners", []) if x["partner"] == p), None)
        if len(hist) < 2:
            continue
        out.append({"partner": labs[p], "history": hist,
                    "baseline_db": round(dv["baseline"], 2) if dv else None,
                    "latest_db": round(dv["latest"], 2) if dv else None,
                    "deviation_db": round(dv["dev"], 2) if dv else None,
                    "latest_day": dv["day"].isoformat() if dv else None})
    return {"data": {"gateway": labs[gw], "days": days, "threshold_db": photometry.THRESH_DB,
                     "deaf": bool(me and me["deaf"]), "deaf_db": me["deaf_db"] if me else None,
                     "explain": _EXPLAIN_HEARING, "partners": out}}


_EXPLAIN_HOPS = (
    "Колко НОВИ гейта чуват пакета на всеки следващ скок (hop_start − hop_limit) и колко ефирно време "
    "струва той. След някой скок ползата пада към нула, а цената остава. Приблизително: слушател е гейт, "
    "ефирът е оценка по Semtech и долна граница за скоковете над 0.")


@router.get("/hops")
async def hops_marginal(request: Request, window: str = "24h", user: CurrentUser = Depends(require_viewer)):
    w = _win(window)
    rows = await request.app.state.pool.fetch(
        "SELECT hop, new_ears, pkts_reaching, airtime_ms, computed_at FROM measure_hops WHERE win = $1 ORDER BY hop", w)
    table = [{"hop": r["hop"], "new_ears": r["new_ears"], "pkts_reaching": r["pkts_reaching"],
              "airtime_ms": float(r["airtime_ms"])} for r in rows]
    total = sum(t["new_ears"] for t in table) or 1
    air = sum(t["airtime_ms"] for t in table) or 1.0
    cum = 0
    items = []
    for t in table:
        cum += t["new_ears"]
        items.append({**t, "share": round(t["new_ears"] / total, 4), "cum_share": round(cum / total, 4),
                      "airtime_share": round(t["airtime_ms"] / air, 4)})
    rec = hops.recommend(table)
    return {"data": {"window": w, "approx": True, "explain": _EXPLAIN_HOPS, "items": items,
                     "recommendation": rec, "sentence": hops.sentence(rec),
                     "computed_at": rows[0]["computed_at"].isoformat() if rows else None}}


_EXPLAIN_CAPTURE = (
    "Двама гейта са два „улова“ на едни и същи пакети (хоп 0). От чутите само от единия, само от другия и "
    "от двата следва колко пакета никой от двамата не е чул. Чао е долна граница при различна чуваемост на "
    "пакетите; Chapman е консервативната оценка. Приблизително; само при поне "
    f"{capture.MIN_BOTH['packets']} общи пакета ({capture.MIN_BOTH['nodes']} нода).")


@router.get("/capture")
async def capture_pairs(request: Request, unit: str = "packets", limit: int = 50,
                        user: CurrentUser = Depends(require_viewer)):
    if unit not in capture.MIN_BOTH:
        raise HTTPException(status_code=422, detail="bad_unit")
    limit = min(max(limit, 1), 100)
    rows = await request.app.state.pool.fetch(
        "SELECT * FROM measure_capture WHERE unit = $1 ORDER BY in_both DESC LIMIT $2", unit, limit)
    labs = await _label(request, sorted({r["gw_a"] for r in rows} | {r["gw_b"] for r in rows}))
    period = "24h" if unit == "packets" else "7d"
    items = [{"gateway_a": labs[r["gw_a"]], "gateway_b": labs[r["gw_b"]], "only_a": r["only_a"],
              "only_b": r["only_b"], "both": r["in_both"], "seen": r["seen"],
              "estimate_total": round(float(r["chao"])), "unseen": round(float(r["unseen"])),
              "conservative_total": round(float(r["chapman"])),
              "unseen_conservative": max(round(float(r["chapman"]) - r["seen"]), 0),
              "third_gateway_gain": None if r["third_gain"] is None else round(float(r["third_gain"]), 3)}
             for r in rows]
    return {"data": {"unit": unit, "period": period, "approx": True, "explain": _EXPLAIN_CAPTURE,
                     "min_common": capture.MIN_BOTH[unit], "items": items,
                     "computed_at": rows[0]["computed_at"].isoformat() if rows else None}}


def _node_q(node: str | None) -> str | None:
    if node is None:
        return None
    try:
        return node_hex(node_int(node))
    except ValueError:
        raise HTTPException(status_code=422, detail="bad_node_id")


@router.get("/roles")
async def relay_roles(request: Request, node: str | None = None, limit: int = 200,
                      user: CurrentUser = Depends(require_viewer)):
    """Кой рутер пречи: обхватът на пакетите през всеки ретранслатор срещу същите податели без него."""
    items, meta, at = await findings.load(request.app.state.pool, "roles", _node_q(node), min(max(limit, 1), 1000))
    ids = {i["subject"] for i in items if i["identified"]} | {c for i in items for c in i["candidates"]}
    labs = await _label(request, sorted(ids))
    out = [{**i, "node": labs.get(i["subject"]), "role_name": role_name(i["role"]),
            "candidates": [labs[c] for c in i["candidates"]]} for i in items]
    return {"data": {"approx": True, "items": out, "meta": meta, "computed_at": at,
                     "min_packets": roles.MIN_PKTS, "min_hours": roles.MIN_SPAN_H, "min_sources": roles.MIN_SOURCES}}


@router.get("/keystone")
async def keystone_nodes(request: Request, node: str | None = None, limit: int = 200,
                         user: CurrentUser = Depends(require_viewer)):
    """Какво губиш, ако възел падне: кой изчезва и кой минава по-дълъг път, когато възелът мълчи."""
    items, meta, at = await findings.load(request.app.state.pool, "keystone", _node_q(node), min(max(limit, 1), 1000))
    ids = {i["subject"] for i in items} | {x["node"] for i in items for x in i["lost"] + i["longer"]}
    labs = await _label(request, sorted(ids))
    out = [{**i, "node": labs[i["subject"]], "role_name": role_name(i["role"]),
            "lost": [{**x, "node": labs[x["node"]]} for x in i["lost"]],
            "longer": [{**x, "node": labs[x["node"]]} for x in i["longer"]]} for i in items]
    return {"data": {"approx": True, "items": out, "meta": meta, "computed_at": at,
                     "min_episodes": keystone.MIN_EPISODES}}


@router.get("/fingerprint")
async def radio_fingerprint(request: Request, node: str | None = None, limit: int = 300,
                            user: CurrentUser = Depends(require_viewer)):
    """Радио-отпечатък: звучи ли възелът като себе си. Кои гейтове са чули различните пакети не се казва (място)."""
    items, meta, at = await findings.load(request.app.state.pool, "fingerprint", _node_q(node), min(max(limit, 1), 1000))
    labs = await _label(request, [i["subject"] for i in items])
    out = [{**i, "node": labs[i["subject"]],
            "last_odd": dt.datetime.fromtimestamp(i["last_odd"], dt.timezone.utc).isoformat() if i["last_odd"] else None}
           for i in items]
    return {"data": {"approx": True, "items": out, "meta": meta, "computed_at": at}}


@router.get("/collisions")
async def collision_pairs(request: Request, limit: int = 100, user: CurrentUser = Depends(require_viewer)):
    """Кой кого заглушава: при кой гейт чуждите пакети се губят, докато даден възел предава."""
    items, meta, at = await findings.load(request.app.state.pool, "collisions", None, min(max(limit, 1), 200))
    ids = {i[k] for i in items for k in ("node", "gateway")} | {v["node"] for i in items for v in i["victims"]}
    labs = await _label(request, sorted(ids))
    out = [{**i, "node": labs[i["node"]], "gateway": labs[i["gateway"]],
            "victims": [{**v, "node": labs[v["node"]]} for v in i["victims"]]} for i in items]
    return {"data": {"approx": True, "items": out, "meta": meta, "computed_at": at}}


@router.get("/witnesses")
async def gateway_witnesses(request: Request, user: CurrentUser = Depends(require_viewer)):
    """Гейтовете се проверяват един друг: кой често не е съгласен с останалите за един и същ пакет."""
    items, meta, at = await findings.load(request.app.state.pool, "witnesses", None, 1000)
    labs = await _label(request, [i["subject"] for i in items])
    return {"data": {"approx": False, "items": [{**i, "gateway": labs[i["subject"]]} for i in items],
                     "meta": meta, "computed_at": at}}


@router.get("/reach")
async def send_reach(request: Request, node: str | None = None, user: CurrentUser = Depends(require_viewer)):
    """През кой гейт да се изпрати. С `node` — гейтовете за този възел; без — планът по целите на изхода."""
    pool = request.app.state.pool
    items, meta, at = await findings.load(pool, "reach", None, 5000)
    node = _node_q(node)
    if node is not None:
        gws, clear = reach.for_node((i["subject"], n) for i in items for n in i["nodes"] if n["n"] == node)
        gws = gws[:8]
        labs = await _label(request, [g["gateway"] for g in gws])
        own = {r["gateway_id"] for r in await pool.fetch(
            "SELECT gateway_id FROM gateways WHERE trust = 'trusted' AND gateway_id = ANY($1::text[])", [g["gateway"] for g in gws])}
        return {"data": {"approx": True, "computed_at": at, "meta": meta, "clear": clear,
                         "items": [{**g, "own": g["gateway"] in own, "gateway": labs[g["gateway"]]} for g in gws]}}
    cover = {i["subject"]: {n["n"] for n in i["nodes"]} for i in items}
    chans: dict[str, list[dict]] = {}
    for r in await pool.fetch("SELECT id::text AS id, name, channel, gateway_id FROM outbound_targets WHERE enabled ORDER BY name"):
        chans.setdefault(r["channel"], []).append(dict(r))
    return {"data": {"approx": True, "computed_at": at, "meta": meta,
                     "channels": [{"channel": c, **reach.plan(ts, cover)} for c, ts in chans.items()]}}


def _iso(ts: float | None) -> str | None:
    return dt.datetime.fromtimestamp(ts, dt.timezone.utc).isoformat() if ts else None


@router.get("/beacons")
async def beacon_nodes(request: Request, node: str | None = None, limit: int = 500,
                       user: CurrentUser = Depends(require_viewer)):
    """Маяци: очакваните периодични пакети — кой мълчи, чии се губят и кой гейт е спрял да ги чува."""
    items, meta, at = await findings.load(request.app.state.pool, "beacons", _node_q(node), min(max(limit, 1), 1000))
    ids = {i["gateway"] if i["kind"] == "gateway" else i["subject"] for i in items} | {
        g["gateway"] for i in items for g in i.get("gateways", ())}
    labs = await _label(request, sorted(ids))
    out = [{**i, "last": _iso(i["last"]),
            **({"gateway": labs[i["gateway"]]} if i["kind"] == "gateway" else
               {"node": labs[i["subject"]], "gateways": [{**g, "gateway": labs[g["gateway"]]} for g in i["gateways"]]})}
           for i in items]
    return {"data": {"approx": True, "items": out, "meta": meta, "computed_at": at}}


@router.get("/chorus")
async def chorus_groups(request: Request, user: CurrentUser = Depends(require_viewer)):
    """Възли в хор: групи, които предават в едни и същи секунди, с план за разместване."""
    items, meta, at = await findings.load(request.app.state.pool, "chorus", None, 100)
    labs = await _label(request, sorted({p["node"] for i in items for p in i["plan"]} | {g for i in items for g in i["gateways"]}))
    out = [{**i, "gateways": [labs[g] for g in i["gateways"]],
            "plan": [{**p, "node": labs[p["node"]]} for p in i["plan"]]} for i in items]
    return {"data": {"approx": True, "items": out, "meta": meta, "computed_at": at}}


@router.get("/power")
async def power_outages(request: Request, user: CurrentUser = Depends(require_viewer)):
    """Спрян ток: общи рестарти около един гейт. Кои възли са били не се пази и не се връща."""
    items, meta, at = await findings.load(request.app.state.pool, "power", None, 100)
    labs = await _label(request, sorted({g for i in items for g in i["gateways"]}))
    return {"data": {"approx": True, "items": [{**i, "gateways": [labs[g] for g in i["gateways"]], "back": _iso(i["back"])} for i in items],
                     "meta": meta, "computed_at": at}}


@router.get("/spill")
async def mqtt_spill(request: Request, user: CurrentUser = Depends(require_viewer)):
    """Изливане от интернет в ефира: кой гейт излъчва по радиото пакети, дошли през MQTT."""
    items, meta, at = await findings.load(request.app.state.pool, "spill", None, 200)
    ids = {i["subject"] for i in items if i["identified"]} | {c for i in items for c in (*i["candidates"], *i["gateways"])}
    labs = await _label(request, sorted(ids))
    out = [{**i, "node": labs.get(i["subject"]), "last": _iso(i["last"]), "candidates": [labs[c] for c in i["candidates"]],
            "gateways": [labs[g] for g in i["gateways"]]} for i in items]
    return {"data": {"approx": True, "items": out, "meta": meta, "computed_at": at}}
