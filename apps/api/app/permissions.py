"""Права: екран × (вижда, управлява, настройва), с нива като в Linux.

За всеки екран едно число от 0 до 7: 4 = вижда, 2 = настройва, 1 = управлява (пуска, спира, потвърждава); 7 = всичко, 0 = не
вижда екрана. Правата идват от ролята; отделен акаунт може да има свои (users.perms), които я заменят.
В базата и в интерфейса пътуват като имена на действия ("view", "operate", "configure", "admin"); "admin" = пълното 7.

Екранът „accounts“ (акаунти за вход, роли, права, MQTT потребители, ключове за програми) е САМО на администратора: не се дава на
оператор нито през ролята, нито през собствени права — реже се и при запис, и при всяка проверка (`effective`).
Администраторът винаги има всичко: правата му не се пипат от интерфейса."""
from __future__ import annotations

import json

MODULES = (
    "dashboard", "bridges", "gateways", "zones", "nodes", "packets", "map",
    "filters", "routing", "automation", "integrations", "broker", "sessions", "audit", "admin", "accounts",
)
ACTIONS = ("view", "operate", "configure", "admin")
_BIT = {"view": 4, "operate": 1, "configure": 2, "admin": 7}
ADMIN_ONLY = ("accounts",)          # не се дават на никого под администратор

# модул → какво покрива (за документация и UI)
MODULE_NOTES = {
    "routing": "правила за рутиране и изход към ефира (outbound)",
    "sessions": "кой е влязъл; прекъсване и блокиране на по-ниски нива",
    "admin": "настройки на системата и сигурност",
    "accounts": "акаунти, роли и права, MQTT потребители, ключове за програми",
}


def level(actions) -> int:
    """Действия → число 0–7. Каквото и да е право включва „вижда“."""
    n = 0
    for a in actions or ():
        n |= _BIT.get(a, 0)
    return n | 4 if n else 0


def actions_of(n: int) -> list[str]:
    """Число 0–7 → действия. 1, 2 и 3 без „вижда“ нямат смисъл и стават 5, 6 и 7."""
    n = int(n) & 7
    if not n:
        return []
    n |= 4
    return ["view"] + (["operate"] if n & 1 else []) + (["configure"] if n & 2 else []) + (["admin"] if n == 7 else [])


def normalize_perms(raw: dict | None) -> dict[str, list[str]]:
    """Чисти непознати модули и действия; приема и числа, и имена на действия."""
    out: dict[str, list[str]] = {}
    for module, v in (raw or {}).items():
        if module not in MODULES:
            continue
        if isinstance(v, bool):
            continue
        acts = actions_of(v) if isinstance(v, int) else actions_of(level(v)) if isinstance(v, (list, tuple, set)) else []
        if acts:
            out[module] = acts
    return out


def levels(perms: dict | None) -> dict[str, int]:
    return {m: level((perms or {}).get(m)) for m in MODULES}


def within(perms: dict, owner: dict) -> bool:
    """Всички права от `perms` ги има и `owner` — никой не дава и не управлява повече, отколкото има самият той."""
    return all(set(acts) <= set((owner or {}).get(m) or ()) for m, acts in (perms or {}).items())


def cap(base: str, perms: dict) -> dict:
    """Каквото и да пише в базата, акаунт под администратор няма право над акаунти."""
    return perms if base == "admin" else {m: a for m, a in perms.items() if m not in ADMIN_ONLY}


def _builtin() -> dict[str, dict[str, list[str]]]:
    screens = [m for m in MODULES if m not in ("audit", "admin", "accounts")]
    seen = ("dashboard", "bridges", "gateways", "nodes", "packets", "map")      # „само четене“ не вижда настройките
    return {
        "admin": {m: actions_of(7) for m in MODULES},
        "operator": {m: actions_of(5) for m in screens},
        "viewer": {m: actions_of(4) for m in seen},
    }


BUILTIN = _builtin()


def allows(perms: dict[str, list[str]] | None, module: str, action: str) -> bool:
    return action in ((perms or {}).get(module) or ())


def perms_from_db(value) -> dict[str, list[str]]:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            value = {}
    return normalize_perms(value if isinstance(value, dict) else {})


def effective(base: str, role_perms, own_perms) -> dict[str, list[str]]:
    """Правата, с които се работи: администратор — всичко; иначе собствените на акаунта, ако има; иначе на ролята."""
    if base == "admin":
        return BUILTIN["admin"]
    src = own_perms if own_perms is not None else role_perms
    return cap(base, perms_from_db(src) if src is not None else BUILTIN.get(base, {}))


async def sync_builtin_roles(pool) -> None:
    """Вградените роли идват от кода, освен ако администраторът вече ги е нагласил по себе си."""
    for rid, perms in BUILTIN.items():
        await pool.execute(
            "UPDATE roles SET perms = $2::jsonb WHERE id = $1 AND builtin AND NOT customized", rid, json.dumps(perms)
        )


# акаунти: всичко, с което някой или нещо може да влезе. Гледа се преди общата таблица.
_ACCOUNT_PATHS = ("/v1/users", "/v1/admin/users", "/v1/admin/roles", "/v1/admin/rights", "/v1/broker/credentials", "/v1/net/accounts", "/v1/integration/tokens",
                  "/v1/integration/scopes", "/v1/integrations/clean-stream/credential", "/v1/home-assistant/credential", "/v1/integrations/n8n/token", "/v1/integrations/n8n/mqtt-credential", "/v1/automation/hooks", "/v1/auth/ticket")

# адрес → модул за местата, пазени само по ниво (require_viewer/operator/admin)
_PATH_MODULE = (
    ("/v1/packets", "packets"), ("/v1/devices", "nodes"), ("/v1/nodes", "nodes"), ("/v1/names", "nodes"), ("/v1/fleet", "nodes"),
    ("/v1/gateways", "gateways"), ("/v1/zones", "zones"), ("/v1/zone-levels", "zones"), ("/v1/routing", "routing"), ("/v1/outbound", "routing"),
    ("/v1/automation", "automation"), ("/v1/channels", "automation"), ("/v1/notification", "automation"), ("/v1/simple-notif", "automation"),
    ("/v1/integration", "integrations"), ("/v1/home-assistant", "integrations"), ("/v1/center", "integrations"),
    ("/v1/broker", "broker"), ("/v1/bridges", "bridges"), ("/v1/local-bridges", "bridges"),
    ("/v1/net/noise", "filters"), ("/v1/net/try-packet", "filters"), ("/v1/net/accounts", "broker"), ("/v1/net/denied", "broker"), ("/v1/net/test-message", "broker"), ("/v1/net", "zones"),
    ("/v1/links", "routing"), ("/v1/filters", "filters"), ("/v1/audit", "audit"), ("/v1/admin/audit", "audit"), ("/v1/system", "admin"),
    ("/v1/profiles", "admin"), ("/v1/settings", "admin"), ("/v1/critical-events", "dashboard"),
    ("/v1/monitoring/favorites", "nodes"), ("/v1/monitoring/services", "broker"), ("/v1/monitoring", "dashboard"),
    ("/v1/dashboard/digest", "dashboard"), ("/v1/advisor", "dashboard"), ("/v1/analytics", "dashboard"), ("/v1/measure", "dashboard"),
)
# Четенето се пази само там, където има съдържание или настройки; имена, възли и обобщения се ползват от всяка
# страница и остават достъпни за всеки влязъл.
_READ_GUARDED = {"packets", "routing", "automation", "integrations", "broker", "audit"}
_ROLE_ACTION = {"viewer": "view", "operator": "operate", "admin": "configure"}


# състояние „работи ли“ и списъкът с канали: ползват ги страници на други модули
_READ_OPEN = ("/v1/integrations/n8n/status", "/v1/integrations/grafana/status", "/v1/packets/facets", "/v1/broker/status", "/v1/monitoring/services")


def path_perm(path: str, role: str, method: str = "") -> tuple[str, str] | None:
    if role == "viewer" and path in _READ_OPEN:
        return None
    if role != "viewer":
        # личният акаунт на локален мост също е акаунт за MQTT: създава се и се сменя само от администратор
        if path.startswith(_ACCOUNT_PATHS) or (path.startswith("/v1/local-bridges") and method != "GET"):
            return "accounts", "configure"
    module = next((m for p, m in _PATH_MODULE if path.startswith(p)), None)
    if module is None or (role == "viewer" and module not in _READ_GUARDED):
        return None
    return module, _ROLE_ACTION[role]
