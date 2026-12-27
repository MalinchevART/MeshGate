"""Лепилото между MeshGate и самостоятелния модул `channels/`: единственото място,
което знае и за двамата. Модулът не чете настройките на MeshGate — получава ги оттук."""

from __future__ import annotations

import json
import logging

from .channels import runtime
from .channels.secrets import SECRET_FIELDS, SecretError, decrypt, encrypt, split_config
from .config import settings

log = logging.getLogger("meshgate.channels")

_ingest = None          # IngestService — изходът към локалния брокер за канал „mqtt“


def set_ingest(ingest) -> None:
    global _ingest
    _ingest = ingest


async def _mqtt_publish(topic: str, payload: bytes, qos: int, retain: bool) -> None:
    if _ingest is None:
        raise RuntimeError("няма връзка с брокера")
    await _ingest.publish_local(topic, payload, "notify:channel", qos, retain)


def _topic_check(topic: str) -> str | None:
    from .automation.model import check_topic     # същата downlink защита като mqtt.publish
    return check_topic(topic)


def _runtime() -> runtime.Runtime:
    s = settings()
    return runtime.Runtime(
        app_name="MeshGate", secret_key=s.meshgate_secret_key,
        kdf_salt=b"meshgate-channels", kdf_info=b"meshgate/channel-secrets/v1",   # формат на вече записаните тайни
        smtp_host=s.smtp_host, smtp_port=s.smtp_port, smtp_user=s.smtp_user,
        smtp_password=s.smtp_password, smtp_from=s.smtp_from,
        mqtt_publish=_mqtt_publish, mqtt_topic_check=_topic_check,
        log_names=("meshgate.channels", "meshgate.notify"))


def install() -> None:
    runtime.configure(provider=_runtime)


async def migrate_plaintext_secrets(pool) -> int:
    """Идемпотентно: тайните, останали в config (jsonb) от преди Ф11, се шифроват в
    secret_enc и се махат от config. Вече мигриран ред (без тайни в config) не се
    пипа; при съществуващ secret_enc новите полета се сливат със старите."""
    n = 0
    rows = await pool.fetch("SELECT id, kind, config, secret_enc, capabilities FROM notification_channels")
    for r in rows:
        kind = r["kind"]
        cfg = json.loads(r["config"]) if isinstance(r["config"], str) else dict(r["config"] or {})
        pub, sec = split_config(kind, cfg)
        # маскираната стойност не е тайна; split_config я игнорира, но я махаме
        for f in SECRET_FIELDS.get(kind, ()):
            pub.pop(f, None)
        if not sec and pub == cfg:
            continue
        try:
            merged = {**decrypt(r["secret_enc"]), **sec}
        except SecretError:
            log.warning("канал %s: нечетим secret_enc — плейнтекст тайните не се мигрират", r["id"])
            continue
        await pool.execute(
            "UPDATE notification_channels SET config=$2::jsonb, secret_enc=$3 WHERE id=$1",
            r["id"], json.dumps(pub), encrypt(merged))
        n += 1
    if n:
        log.info("канали: %d с тайни мигрирани към secret_enc", n)
    return n
