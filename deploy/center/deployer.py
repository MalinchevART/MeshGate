#!/usr/bin/env python3
"""center-deployer (ADR-012) — малкият sidecar на N&M Control Center.

САМО стандартната библиотека на Python. Няма отворени портове: само изходящи
HTTP заявки към MeshGate API (http://api:8000) със споделения токен
CENTER_DEPLOYER_TOKEN. Цикъл:
  heartbeat → claim (взима една queued заявка) → изпълнява я → докладва.

Границата на сигурността е ТУК: от заявката се ползват само ключовете
(product, action) и се търсят в собствения бял списък (WHITELIST по-долу);
argv се строи само от него, без shell. Всичко друго → отказ. Ядрото на стека
(api, postgres, emqx, traefik, web, самият deployer) не е в списъка."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

VERSION = "1.0.0"

# ДЪРЖИ В СИНХРОН с apps/api/app/center/jobs.py (unit тестът ги сравнява)
WHITELIST: dict[str, dict] = {
    "n8n": {
        "profile": "n8n",
        "services": ["n8n"],
        "menu_start": "n8n-start",
        "menu_stop": "n8n-stop",
        "requires_env": ["N8N_ENCRYPTION_KEY", "N8N_DB_PASSWORD"],
    },
}
ACTIONS = ("up", "stop", "restart", "pull")

API = os.environ.get("CENTER_API", "http://api:8000").rstrip("/")
TOKEN = os.environ.get("CENTER_DEPLOYER_TOKEN", "")
DEPLOY_DIR = os.environ.get("CENTER_DEPLOY_DIR", "/deploy")           # read-only mount на deploy/
HOST_DIR = os.environ.get("MESHGATE_HOST_DEPLOY_DIR", "")             # същата папка, както я вижда Docker на хоста
PROJECT = os.environ.get("COMPOSE_PROJECT_NAME", "meshgate")
DOCKER = os.environ.get("DEPLOYER_DOCKER_BIN", "docker")
POLL_S = float(os.environ.get("DEPLOYER_POLL_S", "3"))
JOB_TIMEOUT_S = 15 * 60
MAX_LINES = 150


class Refused(ValueError):
    pass


def compose_args(product: str, action: str) -> list[str]:
    """Същото като в API-то: argv след `docker compose`, само от белия списък."""
    if action not in ACTIONS:
        raise Refused(f"действието {action!r} не е позволено")
    spec = WHITELIST.get(product)
    if spec is None:
        raise Refused(f"продуктът {product!r} не е в белия списък")
    prof = ["--profile", spec["profile"]]
    svcs = list(spec["services"])
    if action == "up":
        return prof + ["up", "-d", "--no-recreate"] + svcs
    if action == "stop":
        return prof + ["stop"] + svcs
    if action == "restart":
        return prof + ["restart"] + svcs
    return prof + ["pull"] + svcs


def read_env(path: str) -> dict:
    out: dict[str, str] = {}
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip().strip('"').strip("'")
    except OSError:
        pass
    return out


def missing_env(product: str, env: dict) -> list[str]:
    return [k for k in WHITELIST[product].get("requires_env", []) if not env.get(k)]


def build_argv(product: str, action: str) -> list[str]:
    args = compose_args(product, action)
    base = [DOCKER, "compose", "-p", PROJECT, "-f", os.path.join(DEPLOY_DIR, "docker-compose.yml")]
    env_file = os.path.join(DEPLOY_DIR, ".env")
    if os.path.exists(env_file):
        base += ["--env-file", env_file]
    # относителните bind пътища в compose файла се решават спрямо папката НА ХОСТА
    base += ["--project-directory", HOST_DIR or DEPLOY_DIR]
    return base + args


# ------------------------------------------------------------------ HTTP към API

def call(path: str, body: dict | None = None) -> dict:
    data = json.dumps(body or {}).encode("utf-8")
    req = urllib.request.Request(API + path, data=data, method="POST", headers={
        "Content-Type": "application/json", "X-Center-Deployer-Token": TOKEN})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read().decode("utf-8") or "{}")


def report(jid: str, event: str, line: str | None = None, error: str | None = None) -> None:
    try:
        call(f"/v1/center/deployer/jobs/{jid}", {"event": event, "line": line, "error": error})
    except (urllib.error.URLError, OSError, ValueError) as exc:
        log(f"докладът за {jid} не стигна до API ({exc})")


def log(msg: str) -> None:
    print(time.strftime("%H:%M:%S"), msg, flush=True)


# ------------------------------------------------------------------ изпълнение

def run_job(job: dict) -> str:
    jid, product, action = str(job.get("id")), str(job.get("product")), str(job.get("action"))
    try:
        argv = build_argv(product, action)   # собственият бял списък; compose_args от API се игнорира
    except Refused as exc:
        report(jid, "fail", error=f"отказано от deployer-а: {exc}")
        return "failed"
    miss = missing_env(product, read_env(os.path.join(DEPLOY_DIR, ".env")))
    if action in ("up", "restart") and miss:
        report(jid, "fail", error=(f"липсват {', '.join(miss)} в deploy/.env — пусни веднъж "
                                   f"deploy\\meshgate.cmd {WHITELIST[product]['menu_start']} (дописва ключовете)"))
        return "failed"
    report(jid, "progress", line="$ docker compose " + " ".join(argv[argv.index("compose") + 1:]))
    log(f"{jid}: {' '.join(argv)}")
    try:
        p = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                             encoding="utf-8", errors="replace")
    except OSError as exc:
        report(jid, "fail", error=f"docker не се стартира: {exc}")
        return "failed"
    sent = 0
    # часовникът е отделен от четенето: мълчаливо увиснал docker не блокира deployer-а завинаги
    timed_out = threading.Event()

    def _expire() -> None:
        timed_out.set()
        p.kill()

    timer = threading.Timer(JOB_TIMEOUT_S, _expire)
    timer.daemon = True
    timer.start()
    assert p.stdout is not None
    for line in p.stdout:
        line = line.rstrip()
        if line and sent < MAX_LINES:
            report(jid, "progress", line=line[:500])
            sent += 1
    rc = p.wait()
    timer.cancel()
    if timed_out.is_set():
        report(jid, "fail", error="таймаут")
        return "failed"
    if rc == 0:
        report(jid, "succeed", line="готово")
        return "succeeded"
    report(jid, "fail", error=f"docker compose излезе с код {rc}")
    return "failed"


def once() -> str | None:
    call("/v1/center/deployer/heartbeat", {"version": VERSION,
                                           "whitelist": {k: v["services"] for k, v in WHITELIST.items()}})
    job = (call("/v1/center/deployer/claim").get("data") or {}).get("job")
    if not job:
        return None
    return run_job(job)


def main() -> int:
    if not TOKEN:
        log("CENTER_DEPLOYER_TOKEN липсва — изход (пусни center/ensure-env.sh)")
        return 2
    log(f"center-deployer {VERSION}: API={API} проект={PROJECT} папка на хоста={HOST_DIR or '(няма)'}")
    if not HOST_DIR:
        log("ВНИМАНИЕ: MESHGATE_HOST_DEPLOY_DIR не е зададен — bind пътищата (n8n/init-db.sh) може да не се намерят")
    backoff = POLL_S
    while True:
        try:
            once()
            backoff = POLL_S
        except urllib.error.HTTPError as exc:
            log(f"API върна {exc.code} — проверете токена")
            backoff = min(backoff * 2, 60)
        except (urllib.error.URLError, OSError, ValueError) as exc:
            log(f"API недостъпно ({exc})")
            backoff = min(backoff * 2, 60)
        time.sleep(backoff)


if __name__ == "__main__":
    sys.exit(main())
