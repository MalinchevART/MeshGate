"""ФZ/6: nm.event.v1 — плик, теми, схема, suite ACL."""
import json
import pathlib
import re
import time

import pytest

from app.automation.events import (AutoEvent, nm_event_topic, nm_status_payload,
                                   nm_status_topic, safe_instance)
from app.version import VERSION
from app.routes.broker import PRODUCT_RE, suite_acl_rules

SCHEMA = json.loads((pathlib.Path(__file__).parents[4] / "docs/schemas/nm-event-v1.schema.json").read_text())


def _ev():
    return AutoEvent("mesh.text", time.time(), "!2c1a5b3c",
                     {"gateway": "!aaaa0001", "channel": "LongFast", "text": "здравей", "snr": 5.5,
                      "hops": 1, "severity": "info", "_internal": 1},
                     "msh/EU_868/2/e/LongFast/!aaaa0001", "local",
                     names_info={"title": "Витоша", "long_name": "Връх Витоша", "short_name": "VIT"})


def test_envelope_has_required_fields_and_validates():
    d = _ev().nm("main")
    for k in SCHEMA["required"]:
        assert k in d
    assert d["schema"] == "nm.event.v1" and d["source"] == {"product": "meshgate", "instance": "main", "version": VERSION}
    assert re.match(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z$", d["ts"])
    assert d["subject"]["id"] == "!2c1a5b3c" and d["subject"]["name"] == "Витоша"
    assert "_internal" not in d["data"] and d["data"]["text"] == "здравей"
    assert d["zone"] == "external"      # директен гейт без доверие
    jsonschema = pytest.importorskip("jsonschema")
    jsonschema.validate(d, SCHEMA)
    jsonschema.validate(AutoEvent("node.new", time.time(), None, {}, None, "local").nm("x"), SCHEMA)


def test_schema_rejects_bad():
    jsonschema = pytest.importorskip("jsonschema")
    d = _ev().nm("main")
    for bad in ({**d, "schema": "nm.event.v2"}, {**d, "severity": "fatal"}, {**d, "kind": "Text"},
                {**d, "extra": 1}, {**d, "data": {"a": {"nested": 1}}}):
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate(bad, SCHEMA)


def test_topics_and_status():
    assert nm_event_topic("main", "mesh.text") == "nm/meshgate/main/events/mesh.text"
    assert nm_status_topic("my inst/#") == "nm/meshgate/my-inst--/status"
    assert safe_instance("") == "main"
    p = json.loads(nm_status_payload("main", "offline"))
    assert p["schema"] == "nm.status.v1" and p["state"] == "offline" and p["source"]["product"] == "meshgate"


def test_suite_acl_template():
    r = suite_acl_rules("netsight")
    assert r[0] == {"permission": "allow", "action": "publish", "topic": "nm/netsight/#"}
    assert r[1] == {"permission": "allow", "action": "subscribe", "topic": "nm/#"}
    assert r[-1]["permission"] == "deny"
    assert PRODUCT_RE.match("netsight") and not PRODUCT_RE.match("Bad_Name") and not PRODUCT_RE.match("a")
