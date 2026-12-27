# channels — самостоятелен модул за известия

Един Python пакет (папката `channels/`), който доставя известие до **Telegram, имейл, webhook,
WhatsApp, ntfy, Gotify, Pushover, Discord, Matrix, Apprise, Viber, Slack, Microsoft Teams, Signal,
SMS (всеки HTTP доставчик), MQTT тема и Home Assistant**. Ползва се от MeshGate; предвиден е и за
другите продукти на комплекта (Окото/MeshEye, Vigito, MeshControl, видеонаблюдение, Control Center).

Зависимости: само `httpx` и `cryptography` (стандартната библиотека за останалото). Нищо от MeshGate.

## Договорът

| Име | Какво е |
|---|---|
| `Outgoing(message, topic="notify", severity="info", title=None, extra={}, link=None)` | известието; `severity` е `info` \| `important` \| `critical` |
| `await deliver(client, kind, cfg, out)` | праща; `client` е `httpx.AsyncClient`, `cfg` е ПЪЛНИЯТ конфиг (тайните слети). Грешка → изключение с човешки текст, **без адрес и тайни** |
| `KINDS` / `ADAPTERS` | видовете канали / `kind → async функция` |
| `CAPABILITIES[kind]` | какво умее видът: `title`, `link`, `priority`, `max_len`, … |
| `fold(kind, out)` | слива заглавието и връзката в текста за видове, които не ги показват сами (ползва се от извикващи, които ги имат отделно) |
| `validate_config(kind, cfg) -> (ok, причина)` | проверка при запис; `url_hosts(kind, cfg)` връща хостовете за SSRF проверка от домакина |
| `CATALOG` / `describe(kind)` / `example_config(kind)` | описание на български и английски, поле по поле, с примерна стойност — за формата „Нов канал“ |
| `SECRET_FIELDS[kind]` | кои полета са тайни |
| `split_config` / `merge_config` / `mask_config` / `encrypt` / `decrypt` | тайните се пазят криптирани (Fernet, ключ от HKDF); API-то връща `***` |
| `runtime.configure(...)` | единственият вход отвън (виж долу) |
| `sign_body` / `verify_signature` | HMAC подпис на webhook (`X-MeshGate-Signature`, `X-MeshGate-Timestamp` — името е част от договора с получателите) |

Адаптерът има подпис `async def send(client, cfg, out) -> None`. Хвърля `ValueError` за липсваща
конфигурация и `RuntimeError` за отказ на отсрещната страна.

## Какво даваш ти (runtime)

Модулът не чете настройки на продукта. Задаваш ги веднъж:

```python
from channels import runtime

async def mqtt_publish(topic: str, payload: bytes, qos: int, retain: bool) -> None: ...

runtime.configure(provider=lambda: runtime.Runtime(
    app_name="Окото",                      # заглавие по подразбиране, „От:“ на пощата
    secret_key=os.environ["SECRET_KEY"],   # от него се пазят тайните
    smtp_host="smtp.local", smtp_port=587, smtp_user="", smtp_password="", smtp_from="",
    mqtt_publish=mqtt_publish,             # по избор: изходът за канал „mqtt“ (твоят вече отворен клиент)
    mqtt_topic_check=lambda t: None,       # по избор: твои забранени теми → върни причина
))
```

`provider` се вика при всяко ползване, затова смяна на настройка у домакина се вижда веднага.
Без `configure()` стойностите идват от `CHANNELS_APP_NAME`, `CHANNELS_SECRET_KEY`, `CHANNELS_SMTP_*`.
Каналът „mqtt“ без `mqtt_publish` казва ясно, че няма изход — не пада мълчаливо.
`kdf_salt`/`kdf_info` са част от формата на съхранените тайни: задай ги веднъж и не ги сменяй.

## Как се добавя нов канал (10 реда)

1. `adapters.py`: `async def myservice(client, cfg, out):` — вземи полетата от `cfg`, липсващо → `ValueError`,
   `r = await client.post(...)`, после `check(r, "МояУслуга")` (грешка с кратка причина, без адрес).
2. Добави го в `ADAPTERS` и `CAPABILITIES` (`title`, `link`: показва ли ги сам).
3. `registry.py`: клон в `validate_config` (задължителните полета с ясно съобщение); ако има адрес — в `URL_FIELDS`.
4. `secrets.py`: кои полета са тайни в `SECRET_FIELDS`.
5. `catalog.py`: запис с описание BG/EN и полетата с примерна стойност.
6. Тест с `httpx.MockTransport` (виж `tests/unit/test_channels_new.py` в MeshGate): правилен адрес, тяло, разбираема грешка.

## Как се копира в друг Python проект

1. Копирай папката `channels/` (без `__pycache__`) в проекта; `pip install httpx cryptography`.
2. `runtime.configure(...)` както по-горе (при вложен пакет — `from .channels import runtime`).
3. Праща се така: `await deliver(client, "slack", cfg, Outgoing(message="…", title="…", severity="critical"))`.
4. За форма „Нов канал“ вземи `describe(kind)` за всеки вид от `KINDS`.
5. Не-Python продукти (Окото на Node, Vigito, MeshControl, NVR) **не копират модула**: пращат към
   `POST /v1/ext/notify` на MeshGate (виж `docs/21-ext-notify.md`) и ползват неговите канали.

## Какво НЕ влиза в модула

- Таблиците на каналите (`notification_channels`, `notification_log`), миграцията на тайни (`migrate_plaintext_secrets`) — те са
  в `app/channels_glue.py` на MeshGate.
- Кога и кому се праща: правила, тихи часове, заглушаване, дубликати, анти-спам, журнал, брифове — движи ги домакинът.
- Автентикация, обхвати и лимити на HTTP точката (`/v1/ext/notify`), SSRF проверката на хостовете (домакинът
  я прави с `url_hosts`), ролите на потребителите.
- MQTT клиент: модулът само вика подадения `mqtt_publish`.

Проверка, че модулът остава самостоятелен: `tests/unit/test_channels_standalone.py` копира папката в празна
директория и я пуска без нищо от MeshGate.
