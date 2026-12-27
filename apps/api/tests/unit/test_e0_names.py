"""Е0: имена вместо ID — П2 (учи от спряното), П4 (фабричен ключ), П3 (картата)."""

import base64
import json
from types import SimpleNamespace

from app.enrich.collector import NodeEnricher
from app.ingest.service import IngestService

from test_psk import _encrypt, _envelope, _ld, _vi

GW = "!abcd1234"
SENDER = "!075bcd15"
TOPIC = f"msh/EU_868/2/json/LongFast/{GW}"


def _nodeinfo_json(pid=77, long_name="Хълм"):
    return json.dumps({"packet": {"from": int(SENDER[1:], 16), "to": -1, "id": pid,
                                  "decoded": {"portnum": "NODEINFO_APP",
                                              "user": {"id": SENDER, "longName": long_name,
                                                       "shortName": "HLM", "hwModel": 43}}},
                       "channelId": "LongFast", "gatewayId": GW}).encode()


def _ingest():
    ing = IngestService(pool=None, bridge=None)
    ing.enrich = NodeEnricher(None)
    return ing


def _names(enr):
    return {(k[0], k[1]): e.obs for k, e in enr._attrs.items() if k[1] == "long_name"}


class _Policy:
    def apply(self, ctx, stage):
        return SimpleNamespace(blocked=True, hits=[])


def _msg(payload, topic=TOPIC):
    return SimpleNamespace(topic=topic, payload=payload, properties=None)


async def test_a_name_learned_from_core_filter_blocked_packet():
    ing = _ingest()
    ing.policy = _Policy()
    await ing._handle_inner(None, _msg(_nodeinfo_json()))
    assert ing.policy_denied == 1
    o = _names(ing.enrich)[(SENDER, "long_name")]
    assert o.value == "Хълм" and o.confidence == 0.8      # по-ниско доверие от спряно
    assert ing.enrich.counters["names_from_stopped"] == 1


async def test_b_name_learned_once_from_dedup_cut_packet():
    ing = _ingest()
    mesh = {"packet_id": 77, "node_id": SENDER}
    assert ing.mesh_duplicate("local", mesh) is False      # първото копие вече е минало
    await ing._handle_inner(None, _msg(_nodeinfo_json()))  # второто се реже като дубликат
    assert ing.mesh_deduped == 1
    assert ing.enrich.counters["names_from_stopped"] == 1
    assert len(_names(ing.enrich)) == 1
    await ing._handle_inner(None, _msg(_nodeinfo_json()))  # същият пакет пак → не се учи втори път
    assert ing.enrich.counters["names_from_stopped"] == 1


async def test_bridge_on_identity_hook_only_for_identity_ports():
    from app.bridge.engine import BridgeEngine
    eng = BridgeEngine(pool=None)
    calls = []
    eng.on_identity = lambda mesh, topic, origin: calls.append(origin)
    eng._identity(SimpleNamespace(portnum=1), TOPIC, _nodeinfo_json(), "b1")
    assert calls == []
    eng._identity(SimpleNamespace(portnum=4), TOPIC, _nodeinfo_json(), "b1")
    assert calls == ["bridge:b1"]
    eng.on_identity = lambda *a: 1 / 0                      # грешка в куката не се разпространява
    eng._identity(SimpleNamespace(portnum=4), TOPIC, _nodeinfo_json(), "b1")


async def test_c_factory_key_for_standard_preset_manual_not_overwritten():
    ing = IngestService(pool=None, bridge=None)
    await ing.load_psk_map({})
    key = ing.psk_map["LongFast"]
    assert "ShortTurbo" in ing.psk_defaults and "VeryLongSlow" in ing.psk_defaults
    data = _vi(1, 1) + _ld(2, "здравей".encode())
    from app.ingest.mesh_decode import DEFAULT_PSK, decode_envelope_protobuf
    assert key == DEFAULT_PSK
    enc = _encrypt(key, 0xEB7C62A9, 0xAABBCCDD, data)
    for name in ("LongFast", "longfast"):
        out = decode_envelope_protobuf(_envelope(0xAABBCCDD, 0xEB7C62A9, name, enc), ing.psk_map)
        assert out["decode_status"] == "decoded" and out["text"] == "здравей"
    # ръчно зададен ключ (case-insensitive) не се презаписва; нестандартен канал няма подразбиращ се
    manual = base64.b64encode(bytes(range(16))).decode()
    await ing.load_psk_map({"longfast": manual})
    assert ing.psk_map["longfast"] == bytes(range(16)) and "LongFast" not in ing.psk_map
    assert "LongFast" not in ing.psk_defaults and "MediumFast" in ing.psk_defaults
    assert "MyPrivate" not in ing.psk_map
    await ing.load_psk_map({}, default_enabled=False)       # настройката го изключва
    assert ing.psk_map == {} and ing.psk_defaults == []


async def test_g_map_names_subscription_feeds_only_enrichment():
    from app.enrich.mapnames import DEFAULTS, MapNamesService, validate
    from test_enrich import G, _map_report
    assert DEFAULTS["enabled"] is False                    # изключено по подразбиране
    ing = _ingest()
    svc = MapNamesService(None, ing.enrich)
    doc = {"packet": {"from": int(G[1:], 16), "id": 5,
                      "decoded": {"portnum": "MAP_REPORT_APP",
                                  "payload": base64.b64encode(_map_report()).decode()}},
           "gateway_id": G}
    assert svc.handle("msh/EU_868/2/map/", json.dumps(doc).encode()) is True
    assert svc.handle("msh/EU_868/2/map/", json.dumps(doc).encode()) is True
    assert svc.counters == {"received": 2, "new_names": 1, "errors": 0}
    names = _names(ing.enrich)
    assert names[(G, "long_name")].value == "Хълм" and names[(G, "long_name")].source == "mapreport"
    assert ing.obs.pending == 0                            # нищо в packet_obs / броячите на гейтове
    assert validate({"enabled": True, "region": "EU_868", "port": 1883}) == []
    assert validate({"region": "a/b", "port": 0, "x": 1})
