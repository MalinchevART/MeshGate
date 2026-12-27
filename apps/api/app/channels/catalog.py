"""Каталог на каналите за потребителския интерфейс: заглавие, какво трябва да въведеш и откъде
се взима (български и английски), поле по поле, с примерна стойност. Данните са в модула, за да
ги ползва всеки продукт със същия вид форма. Тест гарантира, че примерите минават валидацията."""

from __future__ import annotations


def _f(key, bg, en, example, *, req=True, secret=False, hbg="", hen=""):
    return {"key": key, "required": req, "secret": secret, "example": example,
            "label": {"bg": bg, "en": en}, "help": {"bg": hbg, "en": hen}}


CATALOG: dict[str, dict] = {
    "telegram": {
        "title": "Telegram",
        "about": {"bg": "Съобщение от твоя Telegram бот. Създай бот при @BotFather (получаваш токен), пиши му и вземи chat_id от @userinfobot.",
                  "en": "Message from your own Telegram bot. Create a bot with @BotFather (you get a token), write to it and get your chat_id from @userinfobot."},
        "fields": [
            _f("bot_token", "Токен на бота", "Bot token", "123456:ABC-DEF…", secret=True, hbg="от @BotFather", hen="from @BotFather"),
            _f("chat_id", "Чат (chat_id)", "Chat id", "123456789", hbg="число; за група започва с -100", hen="a number; groups start with -100"),
        ]},
    "email": {
        "title": "Имейл (SMTP)",
        "about": {"bg": "Писмо през SMTP сървъра на инсталацията (настройва се в deploy/.env). Тук се задава само получателят.",
                  "en": "Mail through the installation's SMTP server (set in deploy/.env). Only the recipient is entered here."},
        "fields": [_f("to", "Получател", "Recipient", "ti@example.com")]},
    "webhook": {
        "title": "Webhook",
        "about": {"bg": "POST с JSON {topic, message, severity, title, link} към твой адрес (n8n, Node-RED, собствена услуга). По избор подпис HMAC-SHA256.",
                  "en": "POST with JSON {topic, message, severity, title, link} to your URL (n8n, Node-RED, your own service). Optional HMAC-SHA256 signature."},
        "fields": [
            _f("url", "Адрес", "URL", "https://example.com/hook"),
            _f("secret", "Тайна за подпис", "Signing secret", "", req=False, secret=True, hbg="ако е зададена, заявката носи X-MeshGate-Signature", hen="if set, the request carries X-MeshGate-Signature"),
            _f("token", "Bearer токен", "Bearer token", "", req=False, secret=True),
        ]},
    "whatsapp": {
        "title": "WhatsApp (CallMeBot)",
        "about": {"bg": "Безплатно съобщение до личния ти номер през callmebot.com. Изпрати им съобщението за активиране и получаваш apikey.",
                  "en": "Free message to your own number via callmebot.com. Send them the activation message and you get an apikey."},
        "fields": [
            _f("phone", "Телефон", "Phone", "+359888123456", hbg="с код на страната", hen="with country code"),
            _f("apikey", "API ключ", "API key", "", secret=True, hbg="получава се от CallMeBot", hen="issued by CallMeBot"),
        ]},
    "ntfy": {
        "title": "ntfy",
        "about": {"bg": "Известие на телефона през ntfy (ntfy.sh или твой сървър). Измисли дълго, неугадаемо име на тема и се абонирай за него в приложението.",
                  "en": "Phone push through ntfy (ntfy.sh or your own server). Pick a long, unguessable topic name and subscribe to it in the app."},
        "fields": [
            _f("topic", "Тема", "Topic", "mesh-alarm-x7k2p9"),
            _f("server", "Сървър", "Server", "https://ntfy.sh", req=False),
            _f("token", "Токен за достъп", "Access token", "", req=False, secret=True),
        ]},
    "gotify": {
        "title": "Gotify",
        "about": {"bg": "Собствен push сървър Gotify: в него създай приложение и копирай токена му.",
                  "en": "Your own Gotify push server: create an application there and copy its token."},
        "fields": [
            _f("url", "Адрес на сървъра", "Server URL", "https://gotify.example.com"),
            _f("app_token", "Токен на приложението", "Application token", "", secret=True),
        ]},
    "pushover": {
        "title": "Pushover",
        "about": {"bg": "Push през Pushover: потребителски ключ (от началната страница) и токен на приложение (pushover.net/apps/build).",
                  "en": "Push via Pushover: your user key (home page) and an application token (pushover.net/apps/build)."},
        "fields": [
            _f("user", "Потребителски ключ", "User key", "", secret=True),
            _f("token", "Токен на приложението", "Application token", "", secret=True),
        ]},
    "discord": {
        "title": "Discord",
        "about": {"bg": "Съобщение в Discord канал: Настройки на канала → Интеграции → Webhooks → Нов webhook → Копирай адреса.",
                  "en": "Message in a Discord channel: channel settings → Integrations → Webhooks → New webhook → Copy URL."},
        "fields": [_f("webhook_url", "Адрес на webhook", "Webhook URL", "https://discord.com/api/webhooks/…", secret=True)]},
    "matrix": {
        "title": "Matrix",
        "about": {"bg": "Съобщение в Matrix стая (само изпращане). Нужни са акаунт на бот, достъпен токен и вътрешният ID на стаята.",
                  "en": "Message in a Matrix room (send only). Needs a bot account, its access token and the room's internal ID."},
        "fields": [
            _f("homeserver", "Сървър", "Homeserver", "https://matrix.example.org"),
            _f("room_id", "Стая (room_id)", "Room id", "!abc123:example.org"),
            _f("access_token", "Токен за достъп", "Access token", "", secret=True),
        ]},
    "apprise": {
        "title": "Apprise",
        "about": {"bg": "Врата към стотици услуги през контейнера apprise-api: подай негов адрес и списък URL-и на услугите (или ключ на запазена конфигурация).",
                  "en": "Gateway to hundreds of services via the apprise-api container: give its URL and a list of service URLs (or a saved-config key)."},
        "fields": [
            _f("url", "Адрес на apprise-api", "apprise-api URL", "http://apprise:8000"),
            _f("urls", "URL-и на услугите", "Service URLs", "tgram://TOKEN/CHAT", req=False, secret=True, hbg="разделени със запетая", hen="comma separated"),
            _f("config_key", "Ключ на конфигурация", "Config key", "", req=False, secret=True),
        ]},
    "viber": {
        "title": "Viber",
        "about": {"bg": "Съобщение от Viber бот (популярен в България). Създай бот на partners.viber.com → копирай токена му; получателят трябва първо да се абонира за бота, а receiver е неговият Viber ID (идва в уебхука на бота).",
                  "en": "Message from a Viber bot. Create a bot at partners.viber.com and copy its token; the recipient must subscribe to the bot first, and receiver is their Viber user ID (delivered in the bot's webhook)."},
        "fields": [
            _f("auth_token", "Токен на бота", "Bot auth token", "4453b6ac1s345678-…", secret=True, hbg="от административния панел на бота", hen="from the bot's admin panel"),
            _f("receiver", "Получател (Viber ID)", "Receiver (Viber ID)", "01234567890A=", hbg="ID на абонат на бота", hen="a subscriber's user ID"),
            _f("sender_name", "Име на подателя", "Sender name", "MeshGate", req=False, hbg="до 28 знака", hen="up to 28 characters"),
        ]},
    "slack": {
        "title": "Slack",
        "about": {"bg": "Съобщение в Slack канал през Incoming Webhook: api.slack.com/apps → Incoming Webhooks → Add New Webhook → копирай адреса. Работи и с Mattermost/Rocket.Chat.",
                  "en": "Message in a Slack channel via an Incoming Webhook: api.slack.com/apps → Incoming Webhooks → Add New Webhook → copy the URL. Also works with Mattermost/Rocket.Chat."},
        "fields": [_f("webhook_url", "Адрес на webhook", "Webhook URL", "https://hooks.slack.com/services/T000/B000/XXXX", secret=True)]},
    "teams": {
        "title": "Microsoft Teams",
        "about": {"bg": "Съобщение в Teams канал: в канала → Workflows → „Post to a channel when a webhook request is received“ → копирай адреса. Стар конектор: избери формат „text“.",
                  "en": "Message in a Teams channel: in the channel → Workflows → “Post to a channel when a webhook request is received” → copy the URL. Old connector: pick format “text”."},
        "fields": [
            _f("webhook_url", "Адрес на webhook", "Webhook URL", "https://prod-12.westeurope.logic.azure.com:443/workflows/…", secret=True),
            _f("format", "Формат", "Format", "adaptive", req=False, hbg="adaptive (по подразбиране) или text", hen="adaptive (default) or text"),
        ]},
    "signal": {
        "title": "Signal",
        "about": {"bg": "Signal през твоя signal-cli-rest-api (контейнер bbernhard/signal-cli-rest-api) с регистриран номер. Задай адреса му, номера-подател и получателите.",
                  "en": "Signal through your own signal-cli-rest-api (bbernhard/signal-cli-rest-api container) with a registered number. Give its URL, the sender number and recipients."},
        "fields": [
            _f("api_url", "Адрес на signal-cli-rest-api", "signal-cli-rest-api URL", "http://signal-api:8080"),
            _f("number", "Номер на подателя", "Sender number", "+359888000111", hbg="регистриран в signal-cli", hen="registered in signal-cli"),
            _f("recipients", "Получатели", "Recipients", "+359888123456", hbg="номера или group.…, със запетая", hen="numbers or group.…, comma separated"),
            _f("token", "Bearer токен", "Bearer token", "", req=False, secret=True, hbg="само ако услугата е зад защита", hen="only if the service is behind auth"),
        ]},
    "sms": {
        "title": "SMS (HTTP доставчик)",
        "about": {"bg": "SMS през какъвто и да е доставчик с HTTP API. В адреса и тялото ползваш запълнители {to} {text} {title} {from} {severity} {token}; те се кодират сами. Прегледай документацията на доставчика и копирай примерната заявка.",
                  "en": "SMS through any provider with an HTTP API. Use placeholders {to} {text} {title} {from} {severity} {token} in the URL and body; they are encoded for you. Copy the sample request from your provider's docs."},
        "fields": [
            _f("url", "Адрес (шаблон)", "URL (template)", "https://sms.example.bg/api/send?to={to}&msg={text}", secret=True, hbg="може да съдържа ключа на доставчика", hen="may contain the provider key"),
            _f("method", "Метод", "Method", "POST", req=False, hbg="GET, POST или PUT", hen="GET, POST or PUT"),
            _f("body", "Тяло (шаблон)", "Body (template)", "to={to}&text={text}", req=False, secret=True),
            _f("body_format", "Формат на тялото", "Body format", "form", req=False, hbg="form, json или raw", hen="form, json or raw"),
            _f("to", "Телефон на получателя", "Recipient phone", "+359888123456", req=False),
            _f("sender", "Подател ({from})", "Sender ({from})", "MeshGate", req=False),
            _f("token", "Токен/ключ ({token})", "Token/key ({token})", "", req=False, secret=True, hbg="ако не е в шаблона, тръгва като Bearer", hen="sent as Bearer when not in the template"),
            _f("user", "Потребител (Basic)", "User (Basic auth)", "", req=False),
            _f("password", "Парола (Basic)", "Password (Basic auth)", "", req=False, secret=True),
            _f("ok_contains", "Успех, ако отговорът съдържа", "Success if reply contains", "OK", req=False, hbg="за доставчици, които връщат 200 и при грешка", hen="for providers that answer 200 even on errors"),
            _f("max_len", "Макс. дължина", "Max length", "480", req=False),
        ]},
    "mqtt": {
        "title": "MQTT тема",
        "about": {"bg": "Публикува известието в тема на локалния брокер (JSON със заглавие, текст, важност, връзка) — за табла, Node-RED, Home Assistant, звънци и сирени. В темата може да ползваш {severity}.",
                  "en": "Publishes the notice to a topic on the local broker (JSON with title, text, severity, link) — for dashboards, Node-RED, Home Assistant, buzzers. {severity} may be used in the topic."},
        "fields": [
            _f("topic", "Тема", "Topic", "meshgate/notify/{severity}", hbg="без # и +; не към msh/…", hen="no # or +; not under msh/…"),
            _f("retain", "Retain", "Retain", "false", req=False, hbg="true → брокерът пази последното", hen="true → broker keeps the last one"),
            _f("qos", "QoS", "QoS", "0", req=False, hbg="0 или 1", hen="0 or 1"),
            _f("payload", "Съдържание", "Payload", "json", req=False, hbg="json (по подразбиране) или text", hen="json (default) or text"),
        ]},
    "homeassistant": {
        "title": "Home Assistant",
        "about": {"bg": "Известие през услуга notify.* на Home Assistant (напр. mobile_app_телефон). Токен: профил → Сигурност → Дълготрайни токени за достъп.",
                  "en": "Notification through a Home Assistant notify.* service (e.g. mobile_app_phone). Token: profile → Security → Long-lived access tokens."},
        "fields": [
            _f("url", "Адрес на Home Assistant", "Home Assistant URL", "http://homeassistant.local:8123"),
            _f("token", "Дълготраен токен", "Long-lived token", "", secret=True),
            _f("service", "Услуга notify.…", "Service notify.…", "mobile_app_pixel", req=False, hbg="само частта след notify.; по подразбиране notify", hen="the part after notify.; default notify"),
        ]},
}


def describe(kind: str) -> dict:
    """Описанието на вид за API/UI; `secret` е изведено от SECRET_FIELDS (един източник)."""
    from .secrets import SECRET_FIELDS
    c = CATALOG.get(kind)
    if c is None:
        return {"kind": kind, "title": kind, "about": {"bg": "", "en": ""}, "fields": []}
    sec = set(SECRET_FIELDS.get(kind, ()))
    fields = [{**f, "secret": f["key"] in sec} for f in c["fields"]]
    return {"kind": kind, "title": c["title"], "about": c["about"], "fields": fields}


def example_config(kind: str) -> dict:
    """Примерен (не празен) конфиг — стойностите на задължителните полета; основа за формата и тест."""
    out: dict = {}
    for f in CATALOG.get(kind, {}).get("fields", ()):
        if f["required"] or f["key"] in ("service", "format"):
            out[f["key"]] = f["example"] or "x"
    return out
