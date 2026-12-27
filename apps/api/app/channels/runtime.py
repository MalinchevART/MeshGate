"""Връзката на модула с домакина (продукта). Единственото място, през което `channels/`
получава нещо отвън: тайният ключ, SMTP, MQTT изходът и името на продукта.

Модулът НЕ чете настройките на продукта. Домакинът го настройва веднъж:

    from channels import runtime
    runtime.configure(provider=lambda: runtime.Runtime(app_name="Окото", secret_key=KEY, ...))

Без `configure()` стойностите се четат от променливи на средата `CHANNELS_*`
(самостоятелно ползване и тестове)."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Awaitable, Callable

# async (topic, payload: bytes, qos: int, retain: bool) -> None
MqttPublish = Callable[[str, bytes, int, bool], Awaitable[None]]
# (topic) -> None ако е позволена, иначе причина (напр. „downlink към радиото“)
TopicCheck = Callable[[str], "str | None"]


@dataclass
class Runtime:
    app_name: str = "Notify"              # заглавие по подразбиране, подател, От: на пощата
    secret_key: str = ""                  # от него се извежда ключът за тайните (Fernet/HKDF)
    # параметрите на KDF са част от формата на съхранените тайни — не се сменят след първия запис
    kdf_salt: bytes = b"channels-module"
    kdf_info: bytes = b"channels/secrets/v1"
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    mqtt_publish: MqttPublish | None = None   # изходът за канал „mqtt“; None → каналът казва ясно, че го няма
    mqtt_topic_check: TopicCheck | None = None
    log_names: tuple[str, ...] = field(default_factory=tuple)   # допълнителни логери за маскиране

    @property
    def sender_slug(self) -> str:
        return re.sub(r"[^a-z0-9]+", "", self.app_name.lower()) or "notify"


_provider: Callable[[], Runtime] | None = None


def _from_env() -> Runtime:
    e = os.environ.get
    return Runtime(
        app_name=e("CHANNELS_APP_NAME", "Notify"), secret_key=e("CHANNELS_SECRET_KEY", ""),
        smtp_host=e("CHANNELS_SMTP_HOST", ""), smtp_port=int(e("CHANNELS_SMTP_PORT", "587") or 587),
        smtp_user=e("CHANNELS_SMTP_USER", ""), smtp_password=e("CHANNELS_SMTP_PASSWORD", ""),
        smtp_from=e("CHANNELS_SMTP_FROM", ""))


def configure(provider: Callable[[], Runtime] | Runtime | None = None, **fields) -> None:
    """Задава откъде идват стойностите. `provider` се вика при ВСЯКО ползване (така
    смяната на настройка в домакина се вижда веднага). Без аргументи — връща към средата."""
    global _provider
    if isinstance(provider, Runtime):
        rt = provider
        provider = lambda: rt                         # noqa: E731
    if provider is None and fields:
        rt2 = Runtime(**fields)
        provider = lambda: rt2                        # noqa: E731
    _provider = provider


def current() -> Runtime:
    return _provider() if _provider is not None else _from_env()
