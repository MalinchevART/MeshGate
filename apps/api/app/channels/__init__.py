"""Самостоятелен модул за известия: адаптери за каналите, валидация, криптирани тайни, каталог
за форма. НЕ вносва нищо от продукта-домакин (виж README.md) — копира се като папка `channels/`
в друг Python проект; зависи само от `httpx` и `cryptography`.

Публичният договор е точно това, което е в `__all__`."""

from . import runtime
from .adapters import ADAPTERS, CAPABILITIES, KINDS, Outgoing, SIGNATURE_HEADER, TIMESTAMP_HEADER, deliver, fold, sign_body, verify_signature
from .catalog import CATALOG, describe, example_config
from .registry import capabilities, url_hosts, validate_config
from .runtime import Runtime, configure
from .secrets import (MASK, SECRET_FIELDS, SecretError, decrypt, encrypt, install_log_masking, mask_config,
                      mask_text, merge_config, split_config)

__all__ = [
    # доставка
    "Outgoing", "deliver", "fold", "KINDS", "ADAPTERS", "CAPABILITIES",
    # конфигурация на канал
    "validate_config", "url_hosts", "capabilities", "CATALOG", "describe", "example_config",
    # тайни
    "SECRET_FIELDS", "MASK", "SecretError", "split_config", "merge_config", "mask_config", "encrypt", "decrypt",
    "mask_text", "install_log_masking",
    # подпис на webhook
    "sign_body", "verify_signature", "SIGNATURE_HEADER", "TIMESTAMP_HEADER",
    # връзка с домакина
    "runtime", "Runtime", "configure",
]
