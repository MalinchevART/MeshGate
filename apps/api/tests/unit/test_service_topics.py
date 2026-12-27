import pytest

from app.policy.downlink import service_violation


@pytest.mark.parametrize("t", ["mg/stamped/msh/BG/2/e/Bulgaria/!a", "meshgate/gate/outbound/set", "nm/meshgate/x/status",
                               "mg/ingest/ping", "mg/events/x", "$SYS/brokers", "msh/#", "a/+/b", "", "/x", "mesh/emul/ctrl"])
def test_refused(t):
    assert service_violation(t)


@pytest.mark.parametrize("t", ["mg/n8n/alarm", "test/hello", "zigbee2mqtt/lamp/set", "nmx/a", "mg/feed/A"])
def test_allowed(t):
    assert service_violation(t) is None
