"""№22: галерия n8n шаблони."""
import json

import pytest

from app.integrations import n8n_templates as T


@pytest.mark.parametrize("tpl", T.TEMPLATES, ids=lambda t: t["id"])
def test_every_template_builds_valid_workflow_without_secrets(tpl):
    for kind in tpl["kinds"]:
        wf = T.build_workflow(tpl, kind)
        trig, act = wf["nodes"]
        assert trig["parameters"]["topics"] == f"mg/events/{kind}"
        assert wf["connections"][trig["name"]]["main"][0][0]["node"] == act["name"]
        s = json.dumps(wf)
        assert "REPLACE_ME" in s and "token" not in s.lower() and "password" not in s.lower()


def test_wrong_kind_rejected():
    with pytest.raises(ValueError):
        T.build_workflow(T.TEMPLATES[0], "critical.battery")


class Pool:
    def __init__(self, row):
        self.row = row

    async def fetchrow(self, sql, *a):
        return self.row


class Names:
    async def info(self, nid):
        return {"title": nid, "long_name": None, "short_name": None}


async def test_sample_from_own_data_unnamed_node_shows_id():
    row = {"id": 7, "kind": "flood", "subject": "!aabbccdd", "score": 3.0, "explain": "много пакети", "status": "open"}
    r = await T.sample_event(Pool(row), Names(), "anomaly.flood")
    assert r["from_own_data"] is True and r["topic"] == "mg/events/anomaly.flood"
    assert r["payload"]["node"]["id"] == "!aabbccdd" and r["payload"]["node"]["name"] == "!aabbccdd"
    assert r["payload"]["data"]["text"] == "много пакети"


async def test_sample_synthetic_when_no_data():
    r = await T.sample_event(Pool(None), Names(), "critical.battery")
    assert r["from_own_data"] is False and r["payload"]["kind"] == "critical.battery"
