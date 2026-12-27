"""Фабричният ключ AQ==: сверка с ОФИЦИАЛНИТЕ стойности, не с константата в кода (тя беше грешна от първия ден)."""
import base64

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

def channel_hash(name, key):
    h = 0
    for b in name.encode("utf-8") + key:
        h ^= b
    return h


from app.bridge.guards import decode_ctx
from app.ingest.mesh_decode import KeyBag, _parse_user, decode_envelope_protobuf, expand_psk
from app.ingest.reread import copy_bag, fingerprint, merge_event
from tests.unit.test_psk import _envelope, _ld, _vi

OFFICIAL = base64.b64decode("1PG7OiApB1nwvP+rz05pAQ==")     # meshtastic firmware, Channels.h: defaultpsk


def _enc(key, from_id, pid, plain):
    n = pid.to_bytes(8, "little") + from_id.to_bytes(4, "little") + b"\0" * 4
    return Cipher(algorithms.AES(key), modes.CTR(n)).encryptor().update(plain)


def _env(channel="Bulgaria", plain=None, pid=0xABCDEF01, frm=0x7E570001):
    plain = plain or (_vi(1, 1) + _ld(2, "Здравей".encode()))
    return _envelope(pid, frm, channel, _enc(OFFICIAL, frm, pid, plain))


def test_default_key_is_the_official_one():
    assert expand_psk(b"\x01") == OFFICIAL
    # LongFast + фабричен ключ = канален хеш 8 (така го виждат всички радиа)
    assert channel_hash("LongFast", expand_psk(b"\x01")) == 8


def _bag():
    b = KeyBag()
    b.set_keys([("фабричен AQ==", expand_psk(b"\x01"))])
    return b


def test_city_channel_opens_with_the_bag():
    out = decode_envelope_protobuf(_env(), {}, _bag())
    assert out["packet_type"] == "meshtastic-text" and out["text"] == "Здравей"


def test_bridge_guards_see_inside_with_the_bag():
    c = decode_ctx("msh/EU_868/2/e/Bulgaria/!testgate", _env(), "b1", psk_map={}, key_bag=_bag())
    assert c.portnum == 1
    assert decode_ctx("msh/EU_868/2/e/Bulgaria/!testgate", _env(), "b1", psk_map={}).portnum is None


def test_missing_role_is_client():
    u = _parse_user(_ld(2, "Витоша".encode()) + _ld(3, b"VIT") + _vi(5, 43))
    assert u["role"] == 0 and u["hw_model"] == 43
    assert _parse_user(_ld(2, b"Router") + _vi(7, 2))["role"] == 2


def test_reading_back_never_closes_a_channel_for_the_live_stream():
    live = _bag()
    decode_envelope_protobuf(_envelope(1, 2, "Private", b"\x99" * 24), {}, copy_bag(live))
    assert not live.closed and not live.learned


def test_fingerprint_changes_with_the_keys_only():
    a, b = _bag(), _bag()
    assert fingerprint(a) == fingerprint(b)
    b.set_keys([*b.keys, ("свой", bytes(range(16)))])
    assert fingerprint(a) != fingerprint(b)


def test_merge_event_keeps_signal_and_adds_content():
    out = merge_event({"text": "x", "decoded": {"snr": 5.5, "gateway": "!g", "lat": None}},
                      {"lat": 42.7, "lng": 23.3, "temperature": float("nan"), "portnum_num": 3})
    d = out["decoded"]
    assert d["snr"] == 5.5 and d["gateway"] == "!g" and d["lat"] == 42.7 and d["portnum"] == 3 and d["temperature"] is None
