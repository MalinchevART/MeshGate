"""Интеграции: „работи“ се казва само по живи данни, а пробният възел на Home Assistant си отива сам."""
import asyncio

from app import wizards
from app.integrations import ha_engine
from app.prefs import sanitize_hub
from app.routes.ha import ha_acl_rules
from app.routes.integr_overview import state_of


def test_state_comes_from_live_data():
    assert state_of(0, 0) == "off"
    assert state_of(2, 0) == "wait"
    assert state_of(2, 1) == "ok"


def test_ha_wizard_is_not_done_without_home_assistant():
    r = wizards.evaluate("ha", {"enabled": True, "credential": True, "connected": False, "entities": False})
    assert not r["done"] and r["current"] == "connected"


def test_test_node_is_removed(monkeypatch):
    sent = []

    class Ingest:
        async def publish_local(self, topic, payload, marker, qos=0, retain=False):
            sent.append((topic, payload, retain))

    async def go():
        monkeypatch.setattr(ha_engine, "TEST_KEEP_S", 0)
        ha = ha_engine.HomeAssistantEngine(None)
        ha.ingest = Ingest()
        await ha.publish_test()
        await ha._test_task
        assert ha_engine.TEST_NODE not in ha.entities

    asyncio.run(go())
    made = {t for t, p, _ in sent if p}
    gone = {t for t, p, r in sent if not p and r}
    assert made and made <= gone          # всяка тема, която пробният възел е оставил, е изпразнена


def test_ha_user_cannot_write_to_the_mesh():
    rules = ha_acl_rules()
    first = next(r for r in rules if r["action"] in ("publish", "all") and r["topic"] == "msh/#")
    assert first["permission"] == "deny" and rules[-1] == {"permission": "deny", "action": "all", "topic": "#"}


def test_hub_places():
    assert sanitize_hub({"ha": [0.5, 1], "x!": [0, 0], "n8n": [2, 0], "core": [0.123456, 0]}) == {"ha": [0.5, 1.0], "core": [0.1235, 0.0]}


def test_hub_placement_survives_the_request_model():
    # местата в хъба минаваха през sanitize, но моделът на заявката ги изхвърляше
    from app.routes import auth
    models = [m for m in vars(auth).values() if isinstance(m, type) and "pano" in getattr(m, "model_fields", {})]
    assert models and all("hub" in m.model_fields for m in models)
