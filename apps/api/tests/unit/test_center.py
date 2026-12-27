"""N&M Control Center: регистър/здраве, nm.event парсер, машина на заявките,
бял списък на deployer-а (ADR-012)."""

import json
from datetime import datetime, timezone

import pytest

from app.center import jobs, registry
from app.center.registry import CATALOG_BY_KEY, aggregate, parse_event, parse_status, suite_health


# ------------------------------------------------------------------ статус

def test_status_flat_format():
    p = json.dumps({"product": "netsight", "instance": "lab", "version": "1.2.0",
                    "ui_url": "http://10.0.0.5:8080/", "api_url": "http://10.0.0.5:8080/api",
                    "health": "ok", "ts": "2026-11-11T10:00:00Z"})
    s = parse_status("nm/netsight/lab/status", p.encode())
    assert s["product"] == "netsight" and s["instance"] == "lab"
    assert s["state"] == "online" and s["health"] == "ok" and s["version"] == "1.2.0"
    assert s["ui_url"].startswith("http://10.0.0.5") and s["ts"].year == 2026


def test_status_fz_format_and_lwt():
    on = json.dumps({"schema": "nm.status.v1", "state": "online",
                     "source": {"product": "meshgate", "instance": "main", "version": "0.1.0"},
                     "ts": "2026-11-11T10:00:00.000Z"})
    s = parse_status("nm/meshgate/main/status", on)
    assert s["state"] == "online" and s["version"] == "0.1.0"
    off = json.dumps({"schema": "nm.status.v1", "state": "offline", "source": {"product": "meshgate"}})
    assert parse_status("nm/meshgate/main/status", off)["state"] == "offline"


def test_status_topic_is_authoritative():
    # плик, който твърди друг продукт, не може да се представи за него
    p = json.dumps({"product": "meshgate", "instance": "main", "health": "ok"})
    s = parse_status("nm/netsight/x1/status", p)
    assert (s["product"], s["instance"]) == ("netsight", "x1")


def test_status_health_down_means_offline_and_bad_inputs():
    assert parse_status("nm/nvr/a/status", json.dumps({"health": "down"}))["state"] == "offline"
    assert parse_status("nm/nvr/a/status", b"")["state"] == "removed"
    assert parse_status("nm/nvr/a/status", b"offline")["state"] == "offline"
    assert parse_status("nm/nvr/a/status", b"{not json") is None
    assert parse_status("nm/nvr/a/b/status", b"{}") is None
    assert parse_status("nm/NV R/a/status", b"{}") is None
    # опасни URL-и не минават
    s = parse_status("nm/nvr/a/status", json.dumps({"ui_url": "javascript:alert(1)"}))
    assert s["ui_url"] is None


# ------------------------------------------------------------------ nm.event.v1

def test_event_parse_full():
    ev = {"schema": "nm.event.v1", "id": "5d0f7a2e-8c1b-4b0e-9a55-0c2f6f3d1a11",
          "ts": "2026-11-11T12:00:00.123Z",
          "source": {"product": "netsight", "instance": "lab", "version": "1"},
          "kind": "link.down", "severity": "critical", "title": "Линкът до гейта падна",
          "subject": {"type": "host", "id": "gw1"}, "data": {"host": "gw1", "loss": 100, "x": {"nested": 1}},
          "links": {"ui": "http://x/"}}
    r = parse_event("nm/netsight/lab/events/link.down", json.dumps(ev))
    assert r["id"] == ev["id"] and r["kind"] == "link.down" and r["severity"] == "critical"
    assert r["title"] == "Линкът до гейта падна" and r["data"] == {"host": "gw1", "loss": 100}
    assert r["ts"] == datetime(2026, 11, 11, 12, 0, 0, 123000, tzinfo=timezone.utc)


def test_event_parse_defaults_and_rejects():
    r = parse_event("nm/nvr/cam/events/detection", json.dumps({"severity": "warning", "data": {"text": "човек"}}))
    assert r["kind"] == "detection" and r["severity"] == "warn" and r["title"] == "човек"
    assert len(r["id"]) == 36
    assert parse_event("nm/nvr/cam/events/x", json.dumps({"schema": "nm.event.v2"})) is None
    assert parse_event("nm/nvr/cam/events/x", b"[1,2]") is None
    assert parse_event("nm/nvr/cam/status", b"{}") is None
    assert parse_event("nm/nvr/cam/events/x", json.dumps({"kind": "bad kind!"})) is None
    assert parse_event("nm/nvr/cam/events/x", json.dumps({"severity": "panic"}))["severity"] == "info"


# ------------------------------------------------------------------ здраве

def _svc(status="online", health="ok", product="netsight", instance="a", reason=None, seen=True):
    return {"product": product, "instance": instance, "status": status, "health": health, "reason": reason,
            "last_seen": "2026-11-11T10:00:00Z" if seen else None}


def test_aggregate_states():
    ns = CATALOG_BY_KEY["netsight"]
    assert aggregate(ns, []).status == "absent"
    assert aggregate(CATALOG_BY_KEY["nvr"], []).status == "planned"
    assert aggregate(ns, [_svc()]).status == "up"
    h = aggregate(ns, [_svc(), _svc("offline", None, instance="b", reason="LWT")])
    assert h.status == "degraded" and "netsight/b: офлайн (LWT)" in h.reasons
    h = aggregate(ns, [_svc("offline", None), _svc("unknown", None, instance="b")])
    assert h.status == "down" and len(h.reasons) == 2
    assert aggregate(ns, [_svc(health="degraded")]).status == "degraded"
    assert aggregate(ns, [_svc(health="down")]).status == "down"
    # никога не е виждан → не е „паднал“, а не е разгърнат
    h = aggregate(CATALOG_BY_KEY["n8n"], [_svc("offline", "down", product="n8n", seen=False)])
    assert (h.status, h.reasons) == ("absent", ["не е разгърнат"])


def test_suite_health_ignores_absent():
    H = registry.Health
    assert suite_health({"a": H("up"), "b": H("absent"), "c": H("planned")}) == "up"
    assert suite_health({"a": H("up"), "b": H("down")}) == "degraded"
    assert suite_health({"a": H("down")}) == "down"
    assert suite_health({"b": H("absent")}) == "down"


# ------------------------------------------------------------------ заявки

def test_job_state_machine():
    t = jobs.transition
    assert t("queued", "claim") == "running"
    assert t("running", "progress") == "running"
    assert t("running", "succeed") == "succeeded"
    assert t("running", "fail") == "failed"
    assert t("queued", "no_deployer") == "manual"
    assert t("queued", "timeout") == "manual"
    assert t("running", "timeout") == "failed"
    assert t("manual", "cancel") == "canceled"
    for bad in [("succeeded", "claim"), ("failed", "succeed"), ("canceled", "claim"),
                ("manual", "claim"), ("running", "claim"), ("queued", "succeed")]:
        with pytest.raises(jobs.JobError):
            t(*bad)


def test_whitelist_and_compose_args():
    assert jobs.compose_args("n8n", "up") == ["--profile", "n8n", "up", "-d", "--no-recreate", "n8n"]
    assert jobs.compose_args("n8n", "stop") == ["--profile", "n8n", "stop", "n8n"]
    assert jobs.compose_args("n8n", "pull") == ["--profile", "n8n", "pull", "n8n"]
    for product, action in [("api", "up"), ("postgres", "stop"), ("n8n", "down"), ("n8n", "rm"),
                            ("n8n", "exec"), ("n8n; rm -rf /", "up"), ("meshgate", "restart")]:
        with pytest.raises(jobs.JobError):
            jobs.compose_args(product, action)


def test_manual_command():
    m = jobs.manual_command("n8n", "up")
    assert "deploy\\meshgate.cmd n8n-start" in m and "docker compose --profile n8n up -d --no-recreate n8n" in m
    assert "n8n-stop" in jobs.manual_command("n8n", "stop")
    assert "n8n-stop" in jobs.manual_command("n8n", "restart") and "n8n-start" in jobs.manual_command("n8n", "restart")


# ------------------------------------------------------------------ deployer (stdlib sidecar)

import importlib.util
import pathlib

_DEP = pathlib.Path(__file__).resolve().parents[4] / "deploy" / "center" / "deployer.py"


@pytest.fixture(scope="module")
def deployer():
    spec = importlib.util.spec_from_file_location("center_deployer", _DEP)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_deployer_whitelist_in_sync(deployer):
    assert deployer.WHITELIST == jobs.WHITELIST
    assert tuple(deployer.ACTIONS) == tuple(jobs.ACTIONS)
    for product in jobs.WHITELIST:
        for action in jobs.ACTIONS:
            assert deployer.compose_args(product, action) == jobs.compose_args(product, action)


@pytest.mark.parametrize("product,action", [
    ("api", "up"), ("postgres", "stop"), ("emqx", "restart"), ("traefik", "pull"), ("web", "up"),
    ("center-deployer", "up"), ("n8n", "down"), ("n8n", "rm"), ("n8n", "exec"), ("n8n", "run"),
    ("n8n", "up -d api"), ("n8n --profile x", "up"), ("", ""), ("n8n", ""),
])
def test_deployer_rejects_non_whitelisted(deployer, product, action):
    with pytest.raises(deployer.Refused):
        deployer.build_argv(product, action)


def test_deployer_argv_and_env(deployer, tmp_path, monkeypatch):
    (tmp_path / "docker-compose.yml").write_text("services: {}\n")
    (tmp_path / ".env").write_text("N8N_ENCRYPTION_KEY=abc\nN8N_DB_PASSWORD=\n# x\n")
    monkeypatch.setattr(deployer, "DEPLOY_DIR", str(tmp_path))
    monkeypatch.setattr(deployer, "HOST_DIR", "/srv/meshgate/deploy")
    argv = deployer.build_argv("n8n", "up")
    assert argv[:2] == ["docker", "compose"] and "-p" in argv and "--env-file" in argv
    assert argv[argv.index("--project-directory") + 1] == "/srv/meshgate/deploy"
    assert argv[-6:] == ["--profile", "n8n", "up", "-d", "--no-recreate", "n8n"]
    env = deployer.read_env(str(tmp_path / ".env"))
    assert deployer.missing_env("n8n", env) == ["N8N_DB_PASSWORD"]


def test_deployer_run_job_refuses_and_ignores_api_args(deployer, monkeypatch, tmp_path):
    reports = []
    monkeypatch.setattr(deployer, "report", lambda jid, ev, line=None, error=None: reports.append((ev, line, error)))
    monkeypatch.setattr(deployer, "DEPLOY_DIR", str(tmp_path))
    # API (или атакуващ с токена) подава чужд product/argv → отказ, нищо не се пуска
    st = deployer.run_job({"id": "j1", "product": "postgres", "action": "stop",
                           "compose_args": ["down", "-v"]})
    assert st == "failed" and reports[-1][0] == "fail" and "белия списък" in reports[-1][2]
    # липсващи ключове за n8n → отказ с подсказка към менюто
    reports.clear()
    (tmp_path / ".env").write_text("X=1\n")
    assert deployer.run_job({"id": "j2", "product": "n8n", "action": "up"}) == "failed"
    assert "meshgate.cmd n8n-start" in reports[-1][2]


def test_deployer_run_job_with_fake_docker(deployer, monkeypatch, tmp_path):
    fake = tmp_path / "docker"
    fake.write_text("#!/bin/sh\necho \"fake $*\"\nexit 0\n")
    fake.chmod(0o755)
    (tmp_path / ".env").write_text("N8N_ENCRYPTION_KEY=a\nN8N_DB_PASSWORD=b\n")
    reports = []
    monkeypatch.setattr(deployer, "report", lambda jid, ev, line=None, error=None: reports.append((ev, line, error)))
    monkeypatch.setattr(deployer, "DEPLOY_DIR", str(tmp_path))
    monkeypatch.setattr(deployer, "DOCKER", str(fake))
    assert deployer.run_job({"id": "j3", "product": "n8n", "action": "up"}) == "succeeded"
    lines = [l for ev, l, _ in reports if ev == "progress"]
    assert lines[0].startswith("$ docker compose -p meshgate") and any("fake compose" in l for l in lines)
    assert reports[-1][0] == "succeed"


# ------------------------------------------------------------------ тригер nm.event

from app.automation.engine import CompiledRule, RuleState, evaluate  # noqa: E402
from app.automation.events import AutoEvent  # noqa: E402
from app.automation.model import Action, Limits, RuleDefinition, Trigger, validate_rule  # noqa: E402


def _nm_rule(params):
    return CompiledRule(id="r1", name="nm", enabled=True, origin="user", kind="nm.event", params=params,
                        conditions=[], actions=[{"type": "webhook", "params": {"url": "http://x/"}}],
                        limits=Limits())


def _nm_ev(product="netsight", kind="link.down", sev="critical"):
    return AutoEvent("nm.event", 1.0, None, {"product": product, "instance": "lab", "type": kind,
                                             "severity": sev, "title": "t", "text": "t"},
                     "nm/netsight/lab/events/link.down", "suite:netsight", source="center")


@pytest.mark.parametrize("params,ev_args,fires", [
    ({"product": "netsight"}, {}, True),
    ({"product": "nvr"}, {}, False),
    ({"type": "link.*"}, {}, True),
    ({"type": "host.*"}, {}, False),
    ({"severity": "warn"}, {"sev": "critical"}, True),
    ({"severity": "critical"}, {"sev": "warn"}, False),
    ({"severities": ["info"]}, {"sev": "critical"}, False),
    ({"product": "netsight", "type": "link.down", "severity": "critical"}, {}, True),
])
def test_nm_event_trigger(params, ev_args, fires):
    ev = _nm_ev(**ev_args)
    d = evaluate(_nm_rule(params), ev, dict(ev.vars), RuleState(), 10.0, channels={}, gate=None)
    assert d.fired is fires
    if fires:
        assert d.actions[0]["type"] == "webhook"


def test_nm_event_validation():
    def rule(params):
        return RuleDefinition(name="nm rule", trigger=Trigger(kind="nm.event", params=params),
                              actions=[Action(type="webhook", params={"url": "http://x/"})])
    assert validate_rule(rule({"product": "netsight", "severity": "warn"}))["valid"]
    assert not validate_rule(rule({"severity": "panic"}))["valid"]
    assert not validate_rule(rule({"severities": []}))["valid"]
    assert not validate_rule(rule({"product": "a b/c"}))["valid"]
    r = validate_rule(rule({}))
    assert r["valid"] and r["warnings"]
