"""Заявки за разгръщане (ADR-012) — чисти функции.

API-то НИКОГА не пипа Docker: то записва заявка (center_jobs). Изпълнява я
отделният sidecar `center-deployer` (профил `center`), който познава САМО
бял списък от действия. Същият бял списък е и тук (за ръчната команда и за
ранно отхвърляне) — `deploy/center/deployer.py` държи свое копие; unit тестът
пази двете копия еднакви.

Машина на състоянията:
    queued --claim--> running --succeed--> succeeded
       |                  |----fail------> failed
       |                  '----timeout---> failed
       |--no_deployer / timeout--> manual   (показва точната ръчна команда)
       '--cancel--> canceled                 (manual --cancel--> canceled)
"""

from __future__ import annotations

# продукт → compose профил и услуги, които deployer-ът има право да пипа.
# Нищо от ядрото (api, postgres, emqx, traefik, web) НЕ е тук — по замисъл.
WHITELIST: dict[str, dict] = {
    "n8n": {
        "profile": "n8n",
        "services": ["n8n"],
        "menu_start": "n8n-start",
        "menu_stop": "n8n-stop",
        # без тези ключове в deploy/.env n8n-db-init/n8n не тръгват — deployer-ът
        # отказва с подсказка (менюто ги дописва: n8n/ensure-env.sh)
        "requires_env": ["N8N_ENCRYPTION_KEY", "N8N_DB_PASSWORD"],
    },
}
ACTIONS = ("up", "stop", "restart", "pull")
# действие от API пътя → действие на deployer-а
API_ACTIONS = {"deploy": "up", "stop": "stop", "restart": "restart", "pull": "pull"}

STATES = ("queued", "running", "succeeded", "failed", "manual", "canceled")
TERMINAL = ("succeeded", "failed", "canceled")
TRANSITIONS: dict[str, dict[str, str]] = {
    "queued": {"claim": "running", "no_deployer": "manual", "timeout": "manual", "cancel": "canceled"},
    "running": {"progress": "running", "succeed": "succeeded", "fail": "failed", "timeout": "failed"},
    "manual": {"cancel": "canceled"},
}
QUEUED_TIMEOUT_S = 60       # никой не я взе → ръчно
RUNNING_TIMEOUT_S = 15 * 60  # pull на голям образ може да е бавен


class JobError(ValueError):
    pass


def transition(state: str, event: str) -> str:
    """Следващото състояние или JobError (непозволен преход)."""
    nxt = TRANSITIONS.get(state, {}).get(event)
    if nxt is None:
        raise JobError(f"преходът {state} --{event}--> не е позволен")
    return nxt


def check(product: str, action: str) -> dict:
    """→ записа от белия списък или JobError."""
    if action not in ACTIONS:
        raise JobError(f"действието {action!r} не е позволено (само {', '.join(ACTIONS)})")
    spec = WHITELIST.get(product)
    if spec is None:
        raise JobError(f"продуктът {product!r} не може да се разгръща от Центъра")
    return spec


def compose_args(product: str, action: str) -> list[str]:
    """argv след `docker compose` — без shell, само от белия списък. `up` е с
    --no-recreate: зависимостите (postgres) никога не се пресъздават от deployer-а,
    дори ако compose види различен конфиг (напр. друг вид на пътя до папката)."""
    spec = check(product, action)
    prof = ["--profile", spec["profile"]]
    svcs = list(spec["services"])
    if action == "up":
        return prof + ["up", "-d", "--no-recreate"] + svcs
    if action == "stop":
        return prof + ["stop"] + svcs
    if action == "restart":
        return prof + ["restart"] + svcs
    return prof + ["pull"] + svcs  # pull


def manual_command(product: str, action: str) -> str:
    """Точната команда, когато deployer-ът не работи (Windows меню + чист compose)."""
    spec = check(product, action)
    compose = "docker compose " + " ".join(compose_args(product, action))
    menu = {"up": spec.get("menu_start"), "stop": spec.get("menu_stop")}.get(action)
    if action == "restart" and spec.get("menu_stop") and spec.get("menu_start"):
        return (f"ръчно: пусни deploy\\meshgate.cmd {spec['menu_stop']} и после "
                f"deploy\\meshgate.cmd {spec['menu_start']}  (или в папка deploy: {compose})")
    if menu:
        return f"ръчно: пусни deploy\\meshgate.cmd {menu}  (или в папка deploy: {compose})"
    return f"ръчно: в папка deploy пусни {compose}"
