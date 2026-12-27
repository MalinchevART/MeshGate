"""ФZ/1: класификаторът на зони (чист, table-driven)."""
import pytest

from app.zones.classify import Registry, classify, namespace_zone, valid_zone

BID = "0b5a7c1e-1111-2222-3333-444455556666"
REG = Registry(
    trusted={"!aaaa0001": "gw-aaaa0001", "!aaaa0002": None},
    cred_kind={"nm-netsight": "suite", "gw-aaaa0001": "gateway", "ha-user": "ha",
               "evil": "client", "iotdev": "iot"},
)

# (topic, username, origin, gateway, зона, dst, spoofed)
CASES = [
    # suite
    ("nm/netsight/events/x", "nm-netsight", "local", None, "internal", "internal", False),
    ("nm/meshgate/main/events/node.new", None, "local", None, "internal", "internal", False),  # без идентичност → ACL
    ("mg/events/mesh.text", "nm-netsight", "local", None, "internal", "internal", False),
    ("nm/netsight/x", "evil", "local", None, "external", "internal", False),                   # чужд в нашето пространство
    # собствен гейт: доверен + правилният креденшъл
    ("msh/EU_868/2/e/LongFast/!aaaa0001", "gw-aaaa0001", "local", "!aaaa0001", "own", "core", False),
    ("msh/EU_868/2/json/LongFast/!aaaa0001", "gw-aaaa0001", "local", "!aaaa0001", "own", "core", False),
    # същият гейт id от ДРУГ креденшъл → external + spoofed
    ("msh/EU_868/2/e/LongFast/!aaaa0001", "evil", "local", "!aaaa0001", "external", "core", True),
    # без идентичност (mosquitto): по гейт id
    ("msh/EU_868/2/e/LongFast/!aaaa0001", None, "local", "!aaaa0001", "own", "core", False),
    ("msh/EU_868/2/e/LongFast/!aaaa0002", "whoever", "local", "!aaaa0002", "own", "core", False),  # доверен без креденшъл
    ("msh/EU_868/2/e/LongFast/!bbbb0001", None, "local", "!bbbb0001", "external", "core", False),
    ("msh/EU_868/2/e/LongFast/!bbbb0001", "x", "local", "!BBBB0001", "external", "core", False),
    ("msh/EU_868/2/e/LongFast/!AAAA0001", None, "local", "!AAAA0001", "own", "core", False),     # регистър по lower
    # мост
    ("msh/EU_868/2/e/LongFast/!aaaa0001", "ingest", f"bridge:{BID}", "!aaaa0001", f"bridge:{BID}", "core", False),
    ("nm/x/y", None, f"bridge:{BID}", None, f"bridge:{BID}", "internal", False),
    # HA / IoT
    ("mg/ha/cmd/light", "ha-user", "local", None, "ha", "ha", False),
    ("homeassistant/sensor/x/config", None, "local", None, "ha", "ha", False),
    ("mg/ha/cmd/light", "evil", "local", None, "external", "ha", False),
    ("mg/iot/boiler/state", "iotdev", "local", None, "iot", "iot", False),
    ("home/garage/temp", None, "local", None, "iot", "iot", False),
    # платформа
    ("mg/feed/zone/LongFast", None, "routing:abc", None, "internal", "iot", False),
    ("meshgate/out", None, "local", None, "internal", "core", False),
    ("x/y", None, "ha:cmd", None, "ha", "iot", False),
]


@pytest.mark.parametrize("topic,user,origin,gw,zone,dst,spoofed", CASES)
def test_classify_table(topic, user, origin, gw, zone, dst, spoofed):
    c = classify(topic, username=user, origin=origin, gateway_id=gw, reg=REG)
    assert (c.zone, c.dst, c.spoofed) == (zone, dst, spoofed)


def test_namespace_zone():
    assert namespace_zone("nm/a/b") == "internal"
    assert namespace_zone("mg/events/x") == "internal"
    assert namespace_zone("mg/ha/cmd") == "ha"
    assert namespace_zone("mg/iot/x") == "iot"
    assert namespace_zone("msh/EU/2/e/c/!a") == "core"
    assert namespace_zone("anything/else") == "iot"


def test_valid_zone():
    for z in ("internal", "own", "external", "iot", "ha", "air", "*", "bridge:*", "bridge:abc"):
        assert valid_zone(z)
    for z in ("bridge:", "nope", ""):
        assert not valid_zone(z)
