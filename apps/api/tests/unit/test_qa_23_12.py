"""Находките от прегледа на 23.12 — по един тест за всяка поправка (без база и мрежа)."""
import asyncio
import importlib.util
import json
import pathlib
import time
from collections import deque
from types import SimpleNamespace

import asyncpg
import pytest

from app.cleanjson import clean_json


def test_6_nan_infinity_and_broken_text_do_not_reach_postgres():
    d = {"t": float("nan"), "l": [float("inf"), 1.5, "a\ud800b"], "k\x00": {"x\ud800": float("-inf")}, "ok": "Ямбол 📡"}
    clean_json(d)
    assert d == {"t": None, "l": [None, 1.5, "a?b"], "k": {"x?": None}, "ok": "Ямбол 📡"}
    json.dumps(d, allow_nan=False).encode("utf-8")


def test_6_center_event_is_cleaned():
    from app.center.registry import parse_event
    e = parse_event("nm/meshcontrol/x1/events/alert", '{"title": "т\\ud800", "data": {"t": NaN}}')
    assert e and e["data"] == {"t": None} and e["title"] == "т?"


def test_3_factory_rule_is_split_before_the_loader_limit():
    from app.endpoints.factory import desired_rules
    from app.policy.match import MeshMatch
    ids = [f"!{i:08x}" for i in range(4097)]
    rules = [r for r in desired_rules(7, ids, [], ["София"], "enforce", True) if r["factory_key"].endswith(":gw")]
    assert rules
    seen = {}
    for r in rules:
        MeshMatch(**r["match"])                       # гърмеше → правилото изчезваше
        seen.setdefault(r["tpl"], []).extend(r["match"]["gateway_ids"])
        assert len(r["name"]) <= 96
    assert all(sorted(v) == ids for v in seen.values())
    assert len({r["factory_key"] for r in rules}) == len(rules)
    # малка мрежа: ключът е същият като досега
    assert all("." not in r["factory_key"] for r in desired_rules(7, ids[:3], [], ["София"], "enforce", True))


def _center(pool):
    from app.center.service import CenterService
    s = CenterService.__new__(CenterService)
    s.pool = pool
    ev = {"ts": None, "product": "p", "instance": "i", "kind": "k", "severity": "info", "title": None,
          "subject": None, "links": None, "topic": "t"}
    s.q = deque([{**ev, "id": "1", "data": {}}, {**ev, "id": "лошо", "data": {}}, {**ev, "id": "3", "data": {}}])
    return s


async def test_7_one_bad_event_does_not_lose_the_batch():
    saved = []

    class P:
        async def executemany(self, sql, rows):
            raise asyncpg.DataError("лошо")

        async def execute(self, sql, *a):
            if a[0] == "лошо":
                raise asyncpg.DataError("лошо")
            saved.append(a[0])
    assert await _center(P()).flush() == 2 and saved == ["1", "3"]


async def test_7_short_db_outage_keeps_events():
    class P:
        async def executemany(self, sql, rows):
            raise ConnectionError("няма база")
    s = _center(P())
    with pytest.raises(ConnectionError):
        await s.flush()
    assert [e["id"] for e in s.q] == ["1", "лошо", "3"]


def test_9_geofence_stays_open_until_return():
    from app.critical import detect_geofence
    z = [{"name": "Дом", "lat": 42.0, "lng": 23.0, "radius_m": 500}]
    out = {"node": "!a", "ts": 2, "lat": 43.0, "lng": 23.0}
    inn = {"node": "!a", "ts": 1, "lat": 42.0, "lng": 23.0}
    key = "geofence:Дом:!a"
    assert [d.event_key for d in detect_geofence([out, inn], z)] == [key]
    assert detect_geofence([out, out], z) == []                       # никога не е бил вътре
    assert [d.event_key for d in detect_geofence([out, out], z, {key})] == [key]
    assert detect_geofence([inn, out], z, {key}) == []                # върна се


async def test_8_node_crossing_the_limit_gets_its_own_rhythm_at_once():
    from datetime import datetime, timedelta, timezone
    from app.critical import CriticalEngine
    now = datetime.now(timezone.utc)
    asked = []

    class Stop(Exception):
        pass

    e = CriticalEngine.__new__(CriticalEngine)

    async def thresholds():
        return {"silence_hours": 12, "battery_pct": 1, "deadletter_24h": 1}

    async def rows():
        return [{"node": n, "last_seen": now - timedelta(hours=13), "first_seen": now - timedelta(days=9),
                 "muted": False, "blocked": False} for n in nodes]

    async def rhythms(ns):
        asked.append(list(ns))
        return {n: 9 * 3600.0 for n in ns}
    e._thresholds, e._silence_rows, e._rhythms = thresholds, rows, rhythms

    async def fetchrow(*a):
        raise Stop
    e.pool = SimpleNamespace(fetchrow=fetchrow)
    for nodes in (["!a"], ["!a", "!b"], ["!a", "!b"]):
        with pytest.raises(Stop):
            await e.run_once()
    assert asked == [["!a"], ["!b"]] and set(e._rhythm_cache) == {"!a", "!b"}


def _trace(name, **out):
    from app.routing.engine import Output, Trace
    o = Output(dest_id=None, **{"type": "mqtt", "target": "local", "topic": "x", "qos": 0, "retain": False,
                                "payload": b"{}", **out})
    return Trace(rule_id="11111111-1111-1111-1111-111111111111", rule_name=name, decision="match_forward"), o


def test_11_dead_letter_topic_is_publishable_and_hides_the_url():
    from app.routing.service import RoutingEngine, url_hash
    topic, _ = RoutingEngine._dead_letter(*_trace("Правило #1 + архив"), "x")
    assert topic == "deadletter/Правило _1 _ архив"
    url = "https://n8n.example/webhook/tajno?token=SECRET123"
    _, msg = RoutingEngine._dead_letter(*_trace("Н8Н", type="http", target=url), "x")
    doc = json.loads(msg)
    assert "SECRET123" not in msg.decode() and "tajno" not in msg.decode()
    assert doc["type"] == "http" and doc["target_hash"] == url_hash(url) and doc["rule_id"]


async def test_22_held_deliveries_leave_by_themselves_and_failures_return():
    from app.routing import service as rs
    r = rs.RoutingEngine(None, None)
    res = {"ok": True}
    sent = []

    async def deliver(rule_id, out):
        sent.append(out)
        return res["ok"], None if res["ok"] else "няма връзка"
    r._deliver = deliver
    try:
        r._hold("r", "нова")
        r.held_back.insert(0, ("r", "стара", time.monotonic() - rs.HOLD_MAX_S - 1, 0))
        await r.flush_held(rs.HOLD_MAX_S)
        assert sent == ["стара"] and [h[1] for h in r.held_back] == ["нова"]
        res["ok"] = False
        for _ in range(rs.HOLD_TRIES):
            await r.flush_held()
        assert r.held_back == []                                      # след три опита отпада, не вечно
        r.held_back = [("r", i, time.monotonic(), 0) for i in range(rs.HOLD_CAP + 5)]
        res["ok"] = True
        await r.flush_held(rs.HOLD_MAX_S)
        assert len(r.held_back) == rs.HOLD_CAP
    finally:
        r.held_back.clear()
        await r.stop()


def test_15_16_settings_pack_hides_urls_and_restores_local_ones():
    from app import settings_pack as sp
    row = {"name": "a", "actions": [{"type": "webhook", "params": {"url": "https://x/?token=SECRET123", "n": 1}}]}
    out = sp.row_out("automation_rules", row)
    assert "SECRET123" not in json.dumps(out)
    assert sp.unmask(out["actions"], row["actions"]) == row["actions"]
    assert sp.unmask(out["actions"], None)[0]["params"]["url"] == sp.HIDDEN_URL


def test_17_custom_role_matrix_on_level_guarded_paths():
    from app.permissions import path_perm
    assert path_perm("/v1/packets", "viewer") == ("packets", "view")
    assert path_perm("/v1/automation/x/run", "operator") == ("automation", "operate")
    assert path_perm("/v1/devices", "viewer") is None and path_perm("/v1/devices/1", "operator") == ("nodes", "operate")


@pytest.mark.parametrize("role_id,perms,flag,want", [
    ("viewer", None, False, None), ("само-табло", {"dashboard": ["view"]}, False, 403),
    ("с-пакети", {"packets": ["view"]}, False, None), ("viewer", None, True, 403)])
async def test_17_23_require_viewer(monkeypatch, role_id, perms, flag, want):
    from fastapi import HTTPException
    from app import security
    from app.permissions import BUILTIN
    u = security.CurrentUser(id="1", username="u", role="viewer", role_id=role_id, kind="user",
                             perms=perms or BUILTIN["viewer"], must_change_password=flag)

    async def cur(request):
        return u
    monkeypatch.setattr(security, "current_user", cur)
    req = SimpleNamespace(url=SimpleNamespace(path="/v1/packets"))
    try:
        got = None
        await security.require("viewer")(req)
    except HTTPException as exc:
        got = exc.status_code
    assert got == want


async def test_18_telegram_offset_is_saved_before_the_command_runs():
    from app import tgbot
    log = []

    class Pool:
        async def fetchval(self, *a):
            return 0

        async def execute(self, sql, *a):
            log.append(("offset", a[1]))

    class Resp:
        def raise_for_status(self): pass
        def json(self): return {"result": [{"update_id": 7}, {"update_id": 8}]}

    class Cl:
        async def post(self, *a, **k): return Resp()
    b = tgbot.TelegramInbound.__new__(tgbot.TelegramInbound) if hasattr(tgbot, "TelegramInbound") else None
    cls = b.__class__ if b else next(c for c in vars(tgbot).values() if isinstance(c, type) and hasattr(c, "_poll"))
    b = cls.__new__(cls)
    b.app = SimpleNamespace(state=SimpleNamespace(pool=Pool()))
    b._client, b.stats = Cl(), {"errors": 0}

    async def ch(cid):
        return {"config": {}}

    async def handle(ch, u):
        log.append(("run", u["update_id"]))
        raise asyncio.CancelledError                    # „рестарт“ по средата
    b._channel, b.handle_update = ch, handle
    with pytest.raises(asyncio.CancelledError):
        await b._poll("c")
    assert log == [("offset", 8), ("run", 7)]


@pytest.mark.parametrize("v", ["nan", "inf", "-Infinity"])
def test_19_round_never_throws(v):
    from app.automation.template import _apply
    assert _apply("round", "1", v, 0.0) == (True, v)


def test_1_backup_that_cannot_run_is_a_warning():
    from app import selfhealth as sh
    m = {"db_bytes": 1, "backup": {"enabled": False, "scheduled": True, "age_s": None, "last_error": None}}
    c = {x["check"] if "check" in x else x.get("id"): x for x in sh.evaluate(m)}
    assert c["backup"]["status"] == "warn"


def test_24_silent_docker_does_not_block_the_deployer(tmp_path, monkeypatch):
    p = pathlib.Path(__file__).resolve()
    f = next((d / "deploy/center/deployer.py" for d in p.parents if (d / "deploy/center/deployer.py").exists()), None)
    if f is None:
        pytest.skip("deploy/ го няма в образа")
    spec = importlib.util.spec_from_file_location("deployer_t", f)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    sh = tmp_path / "docker"
    sh.write_text("#!/bin/sh\nexec sleep 30\n")
    sh.chmod(0o755)
    monkeypatch.setattr(m, "DOCKER", str(sh))
    monkeypatch.setattr(m, "JOB_TIMEOUT_S", 0.5)
    got = []
    monkeypatch.setattr(m, "report", lambda jid, ev, line=None, error=None: got.append((ev, error)))
    t = time.monotonic()
    assert m.run_job({"id": "1", "product": "n8n", "action": "pull"}) == "failed"
    assert time.monotonic() - t < 5 and got[-1] == ("fail", "таймаут")


def test_automatic_rotation_never_touches_manual_archives(tmp_path):
    import os
    from app import backup as bk
    for i in range(10):
        f = tmp_path / f"meshgate-2026120{i}-030000.dump"          # от backup.sh / upgrade.sh
        f.write_bytes(b"x")
        os.utime(f, (i, i))
    for i in range(9):
        f = tmp_path / f"{bk.PREFIX}2026121{i}-033000.dump"
        f.write_bytes(b"x")
        os.utime(f, (100 + i, 100 + i))
    assert len(bk.rotate(tmp_path, 7)) == 2
    names = [f.name for f in tmp_path.glob("*.dump")]
    assert sum(not n.startswith(bk.PREFIX) for n in names) == 10 and len(names) == 17


async def test_22_stop_in_the_middle_keeps_untried_and_sends_them():
    from app.routing import service as rs
    r = rs.RoutingEngine(None, None)
    sent, gate = [], asyncio.Event()

    async def deliver(rule_id, out):
        if out == 1 and not gate.is_set():
            await gate.wait()
        sent.append(out)
        return True, None
    r._deliver = deliver
    for i in range(5):
        r._hold("r", i)
    t = asyncio.create_task(r.flush_held())
    await asyncio.sleep(0.05)
    t.cancel()
    await asyncio.gather(t, return_exceptions=True)
    assert [h[1] for h in r.held_back] == [1, 2, 3, 4]
    gate.set()
    await r.stop()
    assert sent == [0, 1, 2, 3, 4] and r.held_back == []


def test_22_held_leave_before_the_receiver_is_cancelled():
    src = (pathlib.Path(__file__).resolve().parents[2] / "app/main.py").read_text(encoding="utf-8")
    end = src[src.index("    finally:\n        await routing.release_held()"):]
    assert end.index("release_held") < end.index("t.cancel()")


def test_17_every_level_guarded_write_belongs_to_a_module():
    """Адрес, пазен само по ниво, без модул = собствената роля го заобикаля (така беше /v1/channels)."""
    from app.main import app
    from app.permissions import path_perm

    def level(dep):
        out = []
        for d in dep.dependencies:
            c = getattr(d.call, "__closure__", None) or ()
            if getattr(d.call, "__qualname__", "").startswith("require.<locals>"):
                out += [x.cell_contents for x in c if x.cell_contents in ("viewer", "operator", "admin")]
            out += level(d)
        return out
    miss = {r.path for r in app.routes if getattr(r, "dependant", None) and getattr(r, "methods", set()) - {"GET", "HEAD"}
            for lv in level(r.dependant) if path_perm(r.path, lv) is None}
    assert not miss, miss
