"""№7: чист поток mg/clean/… — дедуп, избор по зона/порт, тема, ACL."""
import json

import pytest

from app.export import clean as cl
from app.ext.hub import packet_event
from app.zones.classify import namespace_zone


class Pub:
    def __init__(self): self.sent = []
    def push(self, topic, payload, retain=False): self.sent.append((topic, json.loads(payload)))


def ev(frm="!aa", pid=1, port=1, zone="own", gw="!g1"):
    return packet_event(from_node=frm, packet_id=pid, ts="2026-11-15T10:00:00.000Z", channel="LongFast", portnum=port,
                        hop_start=3, hop_limit=2, via_mqtt=False, size=20, origin="local", zone=zone, gateway_id=gw,
                        heard_by_count=1)


def mk(**cfg):
    p = Pub(); s = cl.CleanStream(p); s.configure({"enabled": True, **cfg}); return s, p


def test_topic_and_port_names():
    assert cl.clean_topic("own", 1) == "mg/clean/own/text_message"
    assert cl.clean_topic("bridge:abc", 67) == "mg/clean/bridge_abc/telemetry"
    assert cl.clean_topic(None, 9999) == "mg/clean/none/p9999"


def test_disabled_publishes_nothing():
    s, p = mk(); s.configure({"enabled": False})
    assert not s.offer(ev()) and p.sent == []


def test_dedup_same_packet_from_many_gateways():
    s, p = mk()
    assert s.offer(ev(gw="!g1")) and not s.offer(ev(gw="!g2")) and not s.offer(ev(gw="!g3"))
    assert len(p.sent) == 1 and s.stats()["duplicates"] == 2 and s.stats()["published"] == 1
    assert s.offer(ev(pid=2))
    assert p.sent[0][1]["key"] == {"from": "!aa", "packet_id": 1}


def test_zone_and_port_selection():
    s, p = mk(zones=["own"], ports=["telemetry"])
    assert not s.offer(ev(pid=1, port=1))              # друг порт
    assert not s.offer(ev(pid=2, port=67, zone="external"))   # друга зона
    assert s.offer(ev(pid=3, port=67))
    assert s.stats()["filtered"] == 2 and s.stats()["by_zone"] == {"own": 1}


def test_dedup_lru_bounded():
    p = Pub(); s = cl.CleanStream(p, dedup_max=3); s.configure({"enabled": True})
    for i in range(10):
        s.offer(ev(pid=i))
    assert len(s._seen) == 3


def test_sanitize_and_acl():
    with pytest.raises(ValueError):
        cl.sanitize({"zones": "own"})
    assert cl.sanitize({"ports": ["Telemetry", "telemetry"]})["ports"] == ["telemetry"]
    r = cl.acl_rules()
    assert r[0] == {"permission": "deny", "action": "publish", "topic": "#"} and r[1]["topic"] == "mg/clean/#"
    assert cl.is_clean_sub("mg/clean/own/+") and cl.is_clean_sub("#") and not cl.is_clean_sub("msh/#")


def test_clean_topics_are_internal_namespace():
    assert namespace_zone("mg/clean/own/telemetry") == "internal"
