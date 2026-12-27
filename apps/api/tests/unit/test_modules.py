"""Модули: изричната отметка печели, без нея се вижда само настроеното."""
from app import modules


def test_enabled():
    assert modules.enabled({}, set()) == []
    assert modules.enabled({}, {"ha", "meshcontrol"}) == ["meshcontrol", "ha"]
    assert modules.enabled({"ha": False, "n8n": True}, {"ha"}) == ["n8n"]
    assert modules.enabled({"ha": "yes", "junk": True}, {"ha"}) == ["ha"]       # счупена стойност = без избор
    assert modules.enabled(None, {"nm"}) == ["nm"]


def test_web_and_api_know_the_same_modules():
    import pathlib
    import re
    src = (pathlib.Path(__file__).parents[3] / "web/src/looks/_shared/integrations/catalog.ts").read_text()
    assert set(re.findall(r"id: '(\w+)',[^\n]*mod: true", src)) == set(modules.MODULES)
