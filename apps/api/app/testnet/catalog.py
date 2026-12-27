"""Тестовата мрежа — каталог на фалшивите обекти (чисто, без I/O).

Изолирана от живата мрежа: собствен регион msh/TEST, тестови канали (Test…), ID-та в отделен
диапазон !7e57xxxx, имената започват с „TST“. Всичко, което е тук, се изчиства с един бутон.
Трафикът в msh/TEST/… се записва и мери, но НЕ излиза към мостове, рутиране, HA и външните
клиенти (виж ingest). Към известията и автоматизацията стига само до каналите и правилата с име „TST-…“."""
from __future__ import annotations

import json
import random
import time
from dataclasses import dataclass

ROOT = "msh/TEST"
TOPIC_PREFIX = ROOT + "/"
ID_PREFIX = "!7e57"
CRED_PREFIX = "tst-"
LB_PRODUCT, LB_INSTANCE = "meshcontrol", "test"
LB_USERNAME = "nm-meshcontrol-test"
BRIDGE_NAME = "ТЕСТ мост (тестов брокер)"
BRIDGE_HOST = "remote-broker"                  # вторият (тестов) брокер: контейнер remote-broker, профил test
BRIDGE_OLD_HOSTS = ("test-broker.invalid",)

CH_SOFIA, CH_BG, CH_SAMOKOV, CH_TUTRAKAN = "TestSofia", "TestBG", "TestSamokov", "TestTutrakan"
KNOWN = (CH_SOFIA, CH_BG, CH_SAMOKOV)          # TestTutrakan нарочно е непознат
LIST1 = (CH_SOFIA, CH_BG)                      # етап 7: общи канали (списък 1); TestSamokov е в списък 2
CHANNELS = KNOWN + (CH_TUTRAKAN,)


@dataclass(frozen=True)
class Gw:
    key: str
    id: str
    long: str
    short: str
    own: bool            # собствен (личен акаунт) или external (общ акаунт)
    cred: str            # MQTT потребителят, с който публикува
    channels: tuple


@dataclass(frozen=True)
class Node:
    key: str
    id: str
    long: str | None
    short: str | None
    gw: str              # ключ на гейта, през който се чува


GATEWAYS = (
    Gw("GW1", "!7e570001", "TST-GW1 Тест-София", "TG1", True, "tst-gw1", (CH_SOFIA, CH_BG)),
    Gw("GW2", "!7e570002", "TST-GW2 Тест-Самоков", "TG2", True, "tst-gw2", (CH_SAMOKOV,)),
    Gw("GW3", "!7e570003", "TST-GW3 Тест-Турну", "TG3", False, "tst-common", (CH_SOFIA, CH_BG, CH_TUTRAKAN)),
)
NODES = (
    Node("N1", "!7e570011", "TST1 Тест възел 1", "TST1", "GW1"),
    Node("N2", "!7e570012", "TST2 Тест възел 2", "TST2", "GW2"),
    Node("N3", "!7e570013", "TST3 Тест възел 3", "TST3", "GW3"),
    Node("N4", "!7e570014", None, None, "GW1"),     # без име → показва се с ID-то
)
LB_RADIO = "!7e570021"                          # радиото зад тестовото копие на MeshControl
GW = {g.key: g for g in GATEWAYS}
ND = {n.key: n for n in NODES}
ALL_IDS = tuple(g.id for g in GATEWAYS) + tuple(n.id for n in NODES) + (LB_RADIO,)
CREDS = ("tst-gw1", "tst-gw2", "tst-common")


def is_test_topic(topic: str | None) -> bool:
    return bool(topic) and (topic == ROOT or topic.startswith(TOPIC_PREFIX))


def is_test_id(node_id: str | None) -> bool:
    return bool(node_id) and str(node_id).lower().startswith(ID_PREFIX)


ISOLATION_PREFIX = "mg-testnet-izolacia-"       # временният „жив“ канал на точка 10 (проверка на изолацията)
NAME_PREFIX = "TST-"                            # канали за известия и правила на автоматизацията на тестовата мрежа


def reserved_name_problem(name: str | None, username: str | None) -> str | None:
    """Имената „TST-…“ и „mg-testnet-…“ са запазени за тестовата мрежа (канал с такова име не получава
    живия трафик и „Изчисти“ го маха). Само самата тестова мрежа ги създава."""
    n = str(name or "")
    if (n.startswith(NAME_PREFIX) or n.startswith(ISOLATION_PREFIX)) and username != "тестова-мрежа":
        return f"имената, започващи с „{NAME_PREFIX}“ или „mg-testnet-“, са запазени за тестовата мрежа — избери друго име"
    return None


def is_test_name(name: str | None) -> bool:
    """Канал за известия / правило на автоматизацията на тестовата мрежа: името започва с „TST-“.
    Само те получават трафика от msh/TEST/…; живият трафик никога не стига до тях."""
    return bool(name) and str(name).startswith(NAME_PREFIX)


def num(node_id: str) -> int:
    return int(node_id[1:], 16)


def topic(channel: str, gw_id: str) -> str:
    return f"{ROOT}/2/json/{channel}/{gw_id}"


def root_of(topic_: str | None) -> str | None:
    """msh/EU_868/BG/2/json/X/!gw → msh/EU_868/BG (коренът, под който гейтът слуша downlink)."""
    if not topic_ or not topic_.startswith("msh/"):
        return None
    toks = topic_.split("/")
    try:
        i = toks.index("2", 1)
    except ValueError:
        return None
    return "/".join(toks[:i]) if i >= 2 else None
