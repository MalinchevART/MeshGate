"""MeshGate не пише в мрежата: нито правило, нито мост, нито външна програма може да пусне съобщение в чужд канал."""
import importlib
import pathlib

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.main import app
from app.policy.downlink import mesh_topic, service_violation
from app.routes.bridges import same_topics
from app.routing.engine import Output
from app.routing.model import DestinationSpec
from app.routing.service import RoutingEngine

APP = pathlib.Path(importlib.import_module("app").__file__).parent


@pytest.mark.parametrize("topic", ["msh/EU_868/2/e/Sofia/!a", "msh/EU_868/2/json/mqtt/!a", "/MSH/x", "msh", "msh/BG/2/map/"])
def test_nobody_publishes_into_mesh_topics(topic):
    assert mesh_topic(topic) and service_violation(topic)


def test_other_topics_stay_open():
    assert not mesh_topic("alerts/msh/x") and service_violation("alerts/battery") is None


@pytest.mark.parametrize("target", ["bridge:00000000-0000-0000-0000-000000000000", "bridge:x", "air"])
def test_rule_has_no_way_to_a_bridge_or_the_air(target):
    with pytest.raises(ValidationError):
        DestinationSpec(target=target, topic_template="x/y")
    with pytest.raises(ValidationError):
        DestinationSpec(type="outbound", topic_template="здравей")


async def test_rule_output_into_mesh_is_refused_at_delivery():
    class Ingest:
        async def publish_local(self, *a):
            raise AssertionError("публикува в msh/")
    eng = RoutingEngine(None, None)
    eng.ingest = Ingest()
    ok, why = await eng._deliver("r", Output(dest_id=None, type="mqtt", target="local", topic="msh/EU_868/x", qos=0,
                                             retain=False, payload=b"1"))
    assert not ok and "msh/" in why


def test_bridge_keeps_the_topic():
    same_topics([{"from_prefix": "msh/BG", "to_prefix": "msh/BG/"}])
    with pytest.raises(HTTPException):
        same_topics([{"from_prefix": "msh/BG/2/e/Sofia", "to_prefix": "msh/BG/2/e/Samokov"}])


def test_no_sending_routes_and_no_packet_builder():
    paths = " ".join(getattr(r, "path", "") for r in app.routes)
    for x in ("/v1/outbound", "/v1/relays", "/v1/links", "/v1/testnet", "/outbound/send", "test-message", "/probe\n"):
        assert x not in paths
    assert not (APP / "outbound").exists() and not (APP / "endpoints" / "relays.py").exists()
    src = "".join(p.read_text(encoding="utf-8") for p in APP.rglob("*.py"))
    assert ".encryptor()" not in src and "OutboundRequest(" not in src
