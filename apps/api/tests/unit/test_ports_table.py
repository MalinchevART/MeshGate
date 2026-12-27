"""Е1 т.7: таблица на портовете — свои портове не са „непознат порт“."""
import pytest

from app.analytics.collector import AnalyticsCollector as Collector
from app.routes.admin import clean_ports


def test_clean_ports():
    assert clean_ports({"300": "Сензор", " 301 ": "", "my_private_app": "Мое"}) == {"300": "Сензор", "MY_PRIVATE_APP": "Мое"}
    for bad in ({"0": "x"}, {"70000": "x"}, {"abc": "x"}, []):
        with pytest.raises(ValueError):
            clean_ports(bad)


def test_custom_port_is_not_unknown():
    c = Collector()
    c._unknown_port(300, "!a", "!g", 1000.0)
    assert "300" in c.unknown_ports
    c.set_custom_ports({"300": "Сензор"})
    assert "300" not in c.unknown_ports


def test_observe_path_skips_custom_port():
    c = Collector()
    c.set_custom_ports({"300": "Сензор"})
    for i, port in enumerate((300, 301)):
        c.observe({"node_id": "!0000000a", "packet_id": 100 + i, "gateway_id": "!0000000g", "unknown_port": port},
                  "EU_868", "LongFast", None, now=1000.0 + i)
    assert "301" in c.unknown_ports and "300" not in c.unknown_ports
