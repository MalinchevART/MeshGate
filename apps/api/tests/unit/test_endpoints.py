"""Етап 1: точка на връзка — модел (доверие, зона, акаунт) и редовете за синхронизация."""
from datetime import datetime, timedelta, timezone

from app.endpoints.model import account_of, default_trust, is_live, state_of, valid_level, zone_of
from app.endpoints.sync import source_rows


def test_default_trust_ladder():
    assert default_trust("gateway", gateway_trust="trusted", has_credential=True) == 1
    assert default_trust("gateway", gateway_trust="trusted", has_credential=False) == 4   # без собствен акаунт
    assert default_trust("gateway", gateway_trust="observed") == 4
    assert default_trust("local_bridge", product="meshcontrol") == 2
    assert default_trust("local_bridge", product="MeshControl") == 2
    assert default_trust("local_bridge", product="mesheye") == 3
    assert default_trust("local_bridge", product="vigito") == 3
    assert default_trust("remote_bridge", bridge_role="peer") == 5
    assert default_trust("remote_bridge", bridge_role="public_feed") == 6
    assert default_trust("remote_bridge", bridge_role="lab") == 6
    assert default_trust("iot") == 7


def test_valid_level():
    assert all(valid_level(x) for x in range(1, 8))
    assert not valid_level(0)          # ядрото не е точка
    assert not valid_level(8)
    assert not valid_level(True)
    assert not valid_level(None)


def test_zone_of_matches_classifier():
    assert zone_of("remote_bridge", "abc") == "bridge:abc"
    assert zone_of("local_bridge", "x") == "internal"
    assert zone_of("gateway", "!a", gateway_trust="trusted") == "own"
    assert zone_of("gateway", "!a", gateway_trust="observed", quarantine_state="active") == "quarantine"
    assert zone_of("gateway", "!a", gateway_trust="trusted", quarantine_state="active") == "own"
    assert zone_of("gateway", "!a", gateway_trust="observed", quarantine_state="released") == "external"


def test_account_of():
    assert account_of("u-1") == "own"
    assert account_of(None) == "common"


def test_is_live():
    now = datetime(2026, 11, 18, 20, 0, tzinfo=timezone.utc)
    assert is_live(now - timedelta(minutes=5), now)
    assert not is_live(now - timedelta(hours=2), now)
    assert not is_live(None, now)


def test_source_rows():
    gws = [{"gateway_id": "!a1b2c3d4", "trust": "trusted", "credential_id": "c1", "name": "Покрив"},
           {"gateway_id": "!00000001", "trust": "observed", "credential_id": None, "name": None}]
    brs = [{"id": "b-1", "name": "mqtt.meshtastic.org", "role": "public_feed"},
           {"id": "b-2", "name": "приятел", "role": "peer"}]
    sts = [{"id": "s-1", "username": "nm-meshcontrol", "product": "meshcontrol"},
           {"id": "s-2", "username": "nm-vigito", "product": None}]
    rows = source_rows(gws, brs, sts)
    assert ("gateway", "!a1b2c3d4", "Покрив", 1, "c1") in rows
    assert ("gateway", "!00000001", None, 4, None) in rows
    assert ("remote_bridge", "b-1", "mqtt.meshtastic.org", 6, None) in rows
    assert ("remote_bridge", "b-2", "приятел", 5, None) in rows
    assert ("local_bridge", "s-1", "meshcontrol", 2, "s-1") in rows
    assert ("local_bridge", "s-2", "nm-vigito", 3, "s-2") in rows


def test_state_of():
    now = datetime(2026, 11, 18, 20, 0, tzinfo=timezone.utc)
    assert state_of(now - timedelta(minutes=5), now) == "live"
    assert state_of(now - timedelta(hours=3), now) == "idle"
    assert state_of(now - timedelta(hours=30), now) == "silent"
    assert state_of(None, now) == "silent"
