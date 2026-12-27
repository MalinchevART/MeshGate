"""EMQX 5.8 Management REST API adapter (ADR-001: единственото място, което
знае за EMQX; останалият код говори с този интерфейс)."""

import logging
import time
from urllib.parse import quote

import httpx

from ..config import settings


log = logging.getLogger("meshgate.emqx")


class BrokerUnavailable(Exception):
    pass


class EmqxAdapter:
    def __init__(self) -> None:
        s = settings()
        self._base = f"http://{s.emqx_host}:{s.emqx_api_port}/api/v5"
        self._user = s.emqx_dashboard_user
        self._password = s.emqx_dashboard_password
        self._client = httpx.AsyncClient(timeout=10)
        self._token: str | None = None
        self._token_exp: float = 0

    async def _login(self) -> None:
        r = await self._client.post(
            f"{self._base}/login",
            json={"username": self._user, "password": self._password},
        )
        r.raise_for_status()
        self._token = r.json()["token"]
        # EMQX токените живеят ~1 час; подновяваме на 45 минути
        self._token_exp = time.monotonic() + 45 * 60

    async def _req(
        self, method: str, path: str, json: dict | None = None, params: dict | None = None
    ) -> httpx.Response:
        last_exc: Exception | None = None
        for attempt in range(2):
            try:
                if self._token is None or time.monotonic() > self._token_exp:
                    await self._login()
                r = await self._client.request(
                    method,
                    f"{self._base}{path}",
                    json=json,
                    params=params,
                    headers={"Authorization": f"Bearer {self._token}"},
                )
                if r.status_code == 401 and attempt == 0:
                    self._token = None
                    continue
                return r
            except httpx.HTTPError as exc:
                last_exc = exc
                self._token = None
        raise BrokerUnavailable(str(last_exc))

    # --- статус и наблюдение ---

    async def status(self) -> dict:
        r = await self._req("GET", "/monitor_current")
        r.raise_for_status()
        stats = r.json()
        listeners = await self._req("GET", "/listeners")
        listeners.raise_for_status()
        return {
            "node_up": (stats.get("node_status") or "running") == "running",
            "connections": stats.get("connections", 0),
            "live_connections": stats.get("live_connections", 0),
            "topics": stats.get("topics", 0),
            "subscriptions": stats.get("subscriptions", 0),
            # monitor_current връща скорости (msg/s), не тотали
            "received_msg_rate": stats.get("received_msg_rate", 0),
            "sent_msg_rate": stats.get("sent_msg_rate", 0),
            "retained_msg_count": stats.get("retained_msg_count", 0),
            "listeners": [
                {
                    "id": l.get("id"),
                    "running": (l.get("status") or {}).get("running", False),
                    "bind": l.get("bind"),
                    "current_connections": (l.get("status") or {}).get(
                        "current_connections", 0
                    ),
                }
                for l in listeners.json()
            ],
        }

    async def clients(self, limit: int = 1000) -> list[dict]:
        """Всички връзки (страница по страница, до limit)."""
        out: list[dict] = []
        for page in range(1, 101):
            r = await self._req("GET", "/clients", params={"limit": min(limit, 500), "page": page})
            r.raise_for_status()
            js = r.json()
            rows = js.get("data", []) if isinstance(js, dict) else []
            out += rows
            if len(out) >= limit or len(rows) < min(limit, 500) or not (js.get("meta") or {}).get("hasnext", False):
                break
        return out[:limit]

    async def kick_client(self, client_id: str) -> None:
        r = await self._req("DELETE", f"/clients/{quote(client_id, safe='')}")
        if r.status_code == 404:
            return                              # вече го няма
        if r.status_code not in (200, 204):
            r.raise_for_status()

    async def subscriptions(self, limit: int = 200) -> list[dict]:
        r = await self._req("GET", "/subscriptions", params={"limit": limit})
        r.raise_for_status()
        return r.json().get("data", [])

    # --- операции ---

    async def publish(self, topic: str, payload: str, qos: int = 0) -> None:
        r = await self._req(
            "POST",
            "/publish",
            json={"topic": topic, "payload": payload, "qos": qos, "retain": False},
        )
        if r.status_code not in (200, 204):
            r.raise_for_status()

    # --- MQTT потребители и ACL (built-in database) ---

    async def create_mqtt_user(self, username: str, password: str) -> None:
        r = await self._req(
            "POST",
            "/authentication/password_based:built_in_database/users",
            json={"user_id": username, "password": password, "is_superuser": False},
        )
        if r.status_code not in (200, 201, 204):
            raise BrokerUnavailable(f"create user -> {r.status_code}: {r.text}")

    async def set_mqtt_password(self, username: str, password: str) -> None:
        """Етап 4: нова парола за личния акаунт (старата спира веднага за нови връзки)."""
        r = await self._req(
            "PUT",
            f"/authentication/password_based:built_in_database/users/{username}",
            json={"password": password, "is_superuser": False},
        )
        if r.status_code not in (200, 204):
            raise BrokerUnavailable(f"set password -> {r.status_code}: {r.text}")

    async def set_service_password(self, username: str, password: str) -> None:
        """Служебният потребител на MeshGate след пренасяне на друг компютър: паролата от новия deploy/.env."""
        r = await self._req("PUT", f"/authentication/password_based:built_in_database/users/{username}",
                            json={"password": password, "is_superuser": True})
        if r.status_code == 404:
            r = await self._req("POST", "/authentication/password_based:built_in_database/users",
                                json={"user_id": username, "password": password, "is_superuser": True})
        if r.status_code not in (200, 201, 204):
            raise BrokerUnavailable(f"set service password -> {r.status_code}: {r.text}")

    async def export_data(self) -> tuple[str, bytes]:
        """Архив на потребителите и правата на брокера (името на файла се пази: EMQX внася само със същото име)."""
        r = await self._req("POST", "/data/export", json={})
        if r.status_code != 200:
            raise BrokerUnavailable(f"export -> {r.status_code}: {r.text}")
        name, node = r.json()["filename"], r.json().get("node")
        f = await self._req("GET", f"/data/files/{name}", params={"node": node} if node else None)
        await self._req("DELETE", f"/data/files/{name}", params={"node": node} if node else None)
        if f.status_code != 200:
            raise BrokerUnavailable(f"export file -> {f.status_code}")
        return name, f.content

    async def delete_mqtt_user(self, username: str) -> None:
        r = await self._req(
            "DELETE", f"/authentication/password_based:built_in_database/users/{username}"
        )
        if r.status_code not in (200, 204, 404):
            raise BrokerUnavailable(f"delete user -> {r.status_code}: {r.text}")

    async def set_acl_rules(self, username: str, topics: list[str], action: str = "all") -> None:
        await self.set_acl_rule_list(
            username,
            [{"permission": "allow", "action": action, "topic": t} for t in topics],
        )

    async def set_acl_rule_list(self, username: str, rules: list[dict]) -> None:
        """Явен списък правила (permission/action/topic) — редът се пази:
        EMQX проверява правилата на потребителя отгоре надолу (Ф16a: deny
        publish към msh/# преди разрешенията)."""
        # ФZ (EMQX 5.8): никой потребител не публикува под mg/stamped/ — дори с allow „#“
        rules = [dict(self.STAMP_DENY)] + [x for x in rules if not (
            x.get("permission") == "deny" and x.get("topic") == self.STAMP_DENY["topic"])]
        body = {
            "username": username,
            "rules": [
                {
                    "permission": x["permission"],
                    "action": x["action"],
                    "topic": x["topic"],
                    "qos": x.get("qos") or [0, 1, 2],
                    "retain": x.get("retain", "all"),
                }
                for x in rules
            ],
        }
        r = await self._req("POST", "/authorization/sources/built_in_database/rules/users", json=[body])
        if r.status_code == 409:
            # етап 4: потребителят вече има правила (смяна на правата) — EMQX иска PUT за обновяване
            self.acl_put_after_409 = getattr(self, "acl_put_after_409", 0) + 1   # Е1 т.6: доказателство в теста
            r = await self._req(
                "PUT", f"/authorization/sources/built_in_database/rules/users/{username}", json=body)
        if r.status_code not in (200, 201, 204):
            raise BrokerUnavailable(f"set acl -> {r.status_code}: {r.text}")

    async def get_acl_rules(self, username: str) -> list[dict] | None:
        """Правилата на потребителя, както ги пази EMQX (None — отговорът не е от EMQX)."""
        r = await self._req("GET", f"/authorization/sources/built_in_database/rules/users/{username}")
        if r.status_code != 200:
            return None
        js = r.json()
        return js.get("rules") if isinstance(js, dict) and isinstance(js.get("rules"), list) else None

    async def drop_acl_rules(self, username: str) -> None:
        r = await self._req(
            "DELETE",
            f"/authorization/sources/built_in_database/rules/users/{username}",
        )
        if r.status_code not in (200, 204, 404):
            raise BrokerUnavailable(f"drop acl -> {r.status_code}: {r.text}")

    # --- ФZ: идентичност на публикуващия (ADR-011) ---

    IDENTITY_STAMP = "mg_identity"
    # EMQX 5.8.x (без message transformation): правило с препращане (republish) —
    # копие на всяко msh/… съобщение под STAMP_PREFIX със свойство mg_user = потребителя
    IDENTITY_RULE = "mg_identity_stamp"
    STAMP_PREFIX = "mg/stamped/"
    # анонимен клиент: username е undefined — EMQX тогава ПАДА при изпращане към абоната
    # (frame_serialize_error, проба на 5.8.8) → празен низ вместо undefined
    STAMP_RULE_SQL = (
        "SELECT map_put('mg_user', case when is_null(username) then '' else username end, "
        "map_get('User-Property', pub_props, map_new())) as mg_up, "
        "topic, payload, qos, flags.retain as mg_rt FROM \"msh/#\"")
    STAMP_DENY = {"permission": "deny", "action": "publish", "topic": STAMP_PREFIX + "#"}

    async def ensure_identity_stamp(self) -> str | None:
        """Кой поставя mg_user (потребителя на публикуващия) на всяко съобщение:
        „transform“ — EMQX 5.9+ message transformation (на самото съобщение);
        „rule“ — EMQX 5.8.x: вградено правило с препращане към mg/stamped/<тема>
        (ingest обработва копието, оригиналът под msh/ се пропуска);
        None — нищо не е потвърдено (stub) → класификация по гейт id."""
        if await self._ensure_transform():
            await self._drop_stamp_rule()      # след смяна 5.8 → 5.9 копията не трябват
            return "transform"
        if await self._ensure_stamp_rule():
            return "rule"
        return None

    async def _ensure_transform(self) -> bool:
        body = {
            "name": self.IDENTITY_STAMP, "enable": True,
            "description": "MeshGate: mg_user = потребител на публикуващия (ADR-011)",
            "topics": ["#"], "failure_action": "ignore",
            "payload_decoder": {"type": "none"}, "payload_encoder": {"type": "none"},
            "operations": [{"key": "user_property.mg_user", "value": "username"}],
        }
        r = await self._req("POST", "/message_transformations", json=body)
        if r.status_code == 404:              # EMQX 5.8.x няма тази функция
            return False
        if r.status_code in (400, 409):   # вече съществува → обновяване
            r = await self._req("PUT", "/message_transformations", json=body)
        if r.status_code not in (200, 201, 204):
            return False
        chk = await self._req("GET", "/message_transformations")
        if chk.status_code != 200:
            return False
        try:
            data = chk.json()
        except ValueError:
            return False
        rows = data if isinstance(data, list) else data.get("data", [])
        return any(isinstance(x, dict) and x.get("name") == self.IDENTITY_STAMP
                   and x.get("enable", True) for x in rows)

    def _stamp_rule_body(self) -> dict:
        return {
            "sql": self.STAMP_RULE_SQL, "enable": True,
            "description": "MeshGate: копие с mg_user = потребител на публикуващия (EMQX 5.8, ADR-011)",
            "actions": [{"function": "republish", "args": {
                "topic": self.STAMP_PREFIX + "${topic}", "qos": "${qos}", "retain": "${mg_rt}",
                "payload": "${payload}", "user_properties": "${mg_up}"}}],
        }

    async def _ensure_stamp_rule(self) -> bool:
        """Правилото + забрана за всички да публикуват под mg/stamped/ (иначе всеки би си
        сложил чужд mg_user). Потвърдено само ако EMQX върне правилото с нашия SQL."""
        body = self._stamp_rule_body()
        r = await self._req("PUT", f"/rules/{self.IDENTITY_RULE}", json=body)
        if r.status_code == 404:
            r = await self._req("POST", "/rules", json={"id": self.IDENTITY_RULE, **body})
        if r.status_code not in (200, 201, 204):
            return False
        if not await self._ensure_stamp_deny_all():
            return False
        # правилата на потребителя се проверяват ПРЕДИ „за всички“: потребител отпреди обновяването с
        # allow „#“ би минал покрай забраната → забраната се слага отпред и в неговия списък
        if not await self._ensure_stamp_deny_users():
            return False
        chk = await self._req("GET", f"/rules/{self.IDENTITY_RULE}")
        if chk.status_code != 200:
            return False
        try:
            js = chk.json()
        except ValueError:
            return False
        return (isinstance(js, dict) and js.get("id") == self.IDENTITY_RULE
                and js.get("enable") is True and js.get("sql") == self.STAMP_RULE_SQL)

    async def _ensure_stamp_deny_all(self) -> bool:
        """Правилата „за всички“ във вградената база: deny publish mg/stamped/# (пазят се чуждите)."""
        path = "/authorization/sources/built_in_database/rules/all"
        r = await self._req("GET", path)
        if r.status_code != 200:
            return False
        try:
            rules = r.json().get("rules") or []
        except (ValueError, AttributeError):
            return False
        if any(x.get("permission") == "deny" and x.get("topic") == self.STAMP_DENY["topic"]
               and x.get("action") in ("publish", "all") for x in rules if isinstance(x, dict)):
            return True
        keep = [{k: v for k, v in x.items() if k in ("permission", "action", "topic", "qos", "retain")}
                for x in rules if isinstance(x, dict)]
        r = await self._req("POST", path, json={"rules": [dict(self.STAMP_DENY)] + keep})
        return r.status_code in (200, 201, 204)

    async def _ensure_stamp_deny_users(self) -> bool:
        path = "/authorization/sources/built_in_database/rules/users"
        page = 1
        while page <= 200:                      # таван: 200 × 100 потребители
            r = await self._req("GET", path, params={"page": page, "limit": 100})
            if r.status_code != 200:
                return False
            try:
                js = r.json()
                rows = js.get("data") or []
            except (ValueError, AttributeError):
                return False
            for u in rows:
                if not isinstance(u, dict) or not u.get("username"):
                    continue
                rules = [x for x in (u.get("rules") or []) if isinstance(x, dict)]
                first = rules[0] if rules else {}
                if (first.get("permission") == "deny" and first.get("topic") == self.STAMP_DENY["topic"]
                        and first.get("action") in ("publish", "all")):
                    continue
                try:
                    await self.set_acl_rule_list(u["username"], rules)   # слага забраната отпред, пази реда
                except BrokerUnavailable as exc:      # един потребител не спира идентичността на всички
                    log.warning("emqx: забраната mg/stamped/# не се записа за %s: %s", u["username"], exc)
            if len(rows) < 100:
                return True
            page += 1
        log.warning("emqx: над 20 000 потребители — след първите 20 000 забраната mg/stamped/# идва от „за всички“")
        return True

    DENIED_RULE = "mg_auth_denied"
    DENIED_TOPIC = "mg/denied"

    async def ensure_denied_rule(self) -> bool:
        """Отказаните опити за вход: EMQX ги обявява, ние ги записваме (кой, откъде, защо)."""
        body = {"sql": "SELECT clientid, username, peername, reason_code FROM \"$events/client/connack\" WHERE reason_code <> 'success'",
                "enable": True, "description": "MeshGate: отказани опити за вход",
                "actions": [{"function": "republish", "args": {"topic": self.DENIED_TOPIC, "qos": 0, "retain": False,
                             "payload": '{"client":"${clientid}","user":"${username}","peer":"${peername}","reason":"${reason_code}"}',
                             "user_properties": ""}}]}
        for sql in (body["sql"], body["sql"].replace("$events/client/connack", "$events/client_connack")):
            body["sql"] = sql
            r = await self._req("PUT", f"/rules/{self.DENIED_RULE}", json=body)
            if r.status_code == 404:
                r = await self._req("POST", "/rules", json={"id": self.DENIED_RULE, **body})
            if r.status_code in (200, 201, 204):
                return True
        return False

    async def _drop_stamp_rule(self) -> None:
        try:
            await self._req("DELETE", f"/rules/{self.IDENTITY_RULE}")
        except Exception:
            pass

    async def close(self) -> None:
        await self._client.aclose()
