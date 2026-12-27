"""Нови канали (Viber, Slack, Teams, Signal, SMS, MQTT, Home Assistant): подменен HTTP клиент —
вика се правилният адрес с правилното тяло, грешката е разбираема и без тайни; валидация; каталог."""
import json

import httpx
import pytest

from app.channels import adapters as A
from app.channels import catalog, runtime
from app.channels import secrets as S
from app.channels.registry import capabilities, url_hosts, validate_config

NEW = ("viber", "slack", "teams", "signal", "sms", "mqtt", "homeassistant")


async def run(kind, cfg, status=200, reply=None, text=None, **kw):
    seen = {}

    def h(req: httpx.Request):
        seen["req"], seen["body"] = req, req.content
        if text is not None:
            return httpx.Response(status, text=text)
        return httpx.Response(status, json=reply if reply is not None else {"ok": True})

    async with httpx.AsyncClient(transport=httpx.MockTransport(h)) as c:
        await A.deliver(c, kind, cfg, A.Outgoing(**{"message": "Батерия 15%", **kw}))
    return seen


def body(s):
    return json.loads(s["body"])


# ---- Viber ---------------------------------------------------------------------------
async def test_viber_request():
    s = await run("viber", {"auth_token": "TOK-123", "receiver": "u1=", "sender_name": "Окото"},
                  reply={"status": 0, "status_message": "ok"}, title="Алармa", link="https://x.test/n")
    assert str(s["req"].url) == "https://chatapi.viber.com/pa/send_message"
    assert s["req"].headers["X-Viber-Auth-Token"] == "TOK-123"
    b = body(s)
    assert b["receiver"] == "u1=" and b["type"] == "text" and b["sender"] == {"name": "Окото"}
    assert b["text"] == "Алармa\nБатерия 15%\nhttps://x.test/n" and b["min_api_version"] == 1


async def test_viber_status_in_200_body_is_error():
    with pytest.raises(RuntimeError) as e:
        await run("viber", {"auth_token": "TOK-123", "receiver": "u1="},
                  reply={"status": 5, "status_message": "receiverNotSubscribed"})
    assert "receiverNotSubscribed" in str(e.value) and "TOK-123" not in str(e.value)


async def test_viber_missing_config():
    with pytest.raises(ValueError, match="auth_token"):
        await run("viber", {"auth_token": "x"})


# ---- Slack ---------------------------------------------------------------------------
async def test_slack_request_escapes_and_link():
    s = await run("slack", {"webhook_url": "https://hooks.slack.com/services/T0/B0/XYZ", "channel": "#mesh"},
                  text="ok", message="a < b & c", title="Тревога", severity="critical", link="https://x.test/n")
    assert str(s["req"].url) == "https://hooks.slack.com/services/T0/B0/XYZ"
    b = body(s)
    assert b["text"] == "🚨 *Тревога*\na &lt; b &amp; c\n<https://x.test/n|Отвори>" and b["channel"] == "#mesh"


async def test_slack_error_is_readable_without_url():
    with pytest.raises(RuntimeError) as e:
        await run("slack", {"webhook_url": "https://hooks.slack.com/services/T0/B0/SECRETXYZ"}, status=404, text="no_service")
    m = str(e.value)
    assert "Slack" in m and "404" in m and "no_service" in m and "SECRETXYZ" not in m


# ---- Teams ---------------------------------------------------------------------------
async def test_teams_adaptive_card():
    s = await run("teams", {"webhook_url": "https://x.logic.azure.com/workflows/1?sig=ABC"}, status=202, text="",
                  title="Заглавие", severity="important", link="https://x.test/n")
    b = body(s)
    att = b["attachments"][0]
    assert b["type"] == "message" and att["contentType"] == "application/vnd.microsoft.card.adaptive"
    card = att["content"]
    assert card["type"] == "AdaptiveCard" and card["body"][0]["text"] == "Заглавие" and card["body"][0]["color"] == "Warning"
    assert card["body"][1]["text"] == "Батерия 15%" and card["actions"][0]["url"] == "https://x.test/n"


async def test_teams_text_format_and_error():
    s = await run("teams", {"webhook_url": "https://x.webhook.office.com/h", "format": "text"}, text="1")
    assert body(s) == {"text": "Батерия 15%"}
    with pytest.raises(RuntimeError) as e:
        await run("teams", {"webhook_url": "https://x.logic.azure.com/w?sig=SECRETSIG"}, status=400, text="bad")
    assert "Teams" in str(e.value) and "SECRETSIG" not in str(e.value)


# ---- Signal --------------------------------------------------------------------------
async def test_signal_request():
    s = await run("signal", {"api_url": "http://sig:8080/", "number": "+359888000111",
                             "recipients": "+359888123456, group.abc", "token": "T"}, status=201, reply={"timestamp": 1})
    assert str(s["req"].url) == "http://sig:8080/v2/send" and s["req"].headers["Authorization"] == "Bearer T"
    assert body(s) == {"message": "Батерия 15%", "number": "+359888000111",
                       "recipients": ["+359888123456", "group.abc"]}


async def test_signal_error_text():
    with pytest.raises(RuntimeError) as e:
        await run("signal", {"api_url": "http://sig:8080", "number": "+359888000111", "recipients": ["+3598"]},
                  status=400, reply={"error": "Unregistered user"})
    assert "Signal" in str(e.value) and "Unregistered user" in str(e.value)


# ---- SMS -----------------------------------------------------------------------------
async def test_sms_get_template_is_url_encoded():
    s = await run("sms", {"url": "https://sms.test/send?key=K1&to={to}&msg={text}", "method": "GET",
                          "to": "+359888123456"}, text="OK", message="Хей & ти")
    q = s["req"].url
    assert q.host == "sms.test" and q.params["to"] == "+359888123456" and q.params["msg"] == "Хей & ти"
    assert q.params["key"] == "K1" and s["req"].method == "GET"


async def test_sms_post_json_and_form_body_with_bearer():
    s = await run("sms", {"url": "https://sms.test/v1/messages", "body": '{"to":"{to}","text":"{text}"}',
                          "body_format": "json", "to": "+359888", "token": "BT"}, message='ред "1"\nред 2')
    assert s["req"].method == "POST" and s["req"].headers["Authorization"] == "Bearer BT"
    assert s["req"].headers["Content-Type"] == "application/json"
    assert body(s) == {"to": "+359888", "text": 'ред "1"\nред 2'}
    f = await run("sms", {"url": "https://sms.test/s", "body": "to={to}&text={text}&k={token}", "to": "+359 88", "token": "ключ"})
    assert f["req"].headers["Content-Type"] == "application/x-www-form-urlencoded"
    assert f["body"].decode() == "to=%2B359+88&text=%D0%91%D0%B0%D1%82%D0%B5%D1%80%D0%B8%D1%8F+15%25&k=%D0%BA%D0%BB%D1%8E%D1%87"
    assert "Authorization" not in f["req"].headers          # {token} е в шаблона → не се праща и като Bearer


async def test_sms_ok_contains_and_http_error():
    with pytest.raises(RuntimeError, match="не потвърди"):
        await run("sms", {"url": "https://sms.test/s?to={to}&t={text}", "to": "1", "ok_contains": "OK"}, text="ERROR 12 no credit")
    await run("sms", {"url": "https://sms.test/s?to={to}&t={text}", "to": "1", "ok_contains": "OK"}, text="OK 77")
    with pytest.raises(RuntimeError) as e:
        await run("sms", {"url": "https://sms.test/s?apikey=SEKRET&t={text}"}, status=402, text="no credit")
    assert "402" in str(e.value) and "no credit" in str(e.value) and "SEKRET" not in str(e.value)


async def test_sms_unknown_placeholder_is_clear():
    with pytest.raises(ValueError, match="непознат запълнител"):
        await run("sms", {"url": "https://sms.test/s?x={nope}&t={text}"})


# ---- MQTT ----------------------------------------------------------------------------
@pytest.fixture
def mqtt_out(monkeypatch):
    got = []

    async def pub(topic, payload, qos, retain):
        got.append((topic, payload, qos, retain))

    monkeypatch.setattr(runtime, "_provider", lambda: runtime.Runtime(
        app_name="Окото", mqtt_publish=pub,
        mqtt_topic_check=lambda t: "забранена тема" if t.startswith("msh/") else None))
    return got


async def test_mqtt_publishes_json(mqtt_out):
    await run("mqtt", {"topic": "meshgate/notify/{severity}", "retain": True, "qos": 1},
              severity="critical", title="T", link="https://x.test")
    topic, payload, qos, retain = mqtt_out[0]
    d = json.loads(payload)
    assert topic == "meshgate/notify/critical" and qos == 1 and retain is True
    assert d["message"] == "Батерия 15%" and d["title"] == "T" and d["severity"] == "critical"
    assert d["link"] == "https://x.test" and d["source"] == "notify"


async def test_mqtt_text_payload_and_guards(mqtt_out):
    await run("mqtt", {"topic": "a/b", "payload": "text"})
    assert mqtt_out[0][1] == "Батерия 15%".encode()
    with pytest.raises(ValueError, match="забранена"):
        await run("mqtt", {"topic": "msh/EU_868/x"})
    with pytest.raises(ValueError, match="wildcard"):
        await run("mqtt", {"topic": "a/#"})


async def test_mqtt_without_output_says_so(monkeypatch):
    monkeypatch.setattr(runtime, "_provider", lambda: runtime.Runtime())
    with pytest.raises(RuntimeError, match="MQTT изходът не е свързан"):
        await run("mqtt", {"topic": "a/b"})


# ---- Home Assistant ------------------------------------------------------------------
async def test_homeassistant_request():
    s = await run("homeassistant", {"url": "http://ha.local:8123/", "token": "LL", "service": "mobile_app_pixel",
                                    "data": {"ttl": 0}}, reply=[], title="Тревога", link="https://x.test/n")
    assert str(s["req"].url) == "http://ha.local:8123/api/services/notify/mobile_app_pixel"
    assert s["req"].headers["Authorization"] == "Bearer LL"
    b = body(s)
    assert b["title"] == "Тревога" and b["message"] == "Батерия 15%\nhttps://x.test/n"
    assert b["data"] == {"ttl": 0, "url": "https://x.test/n"}


async def test_homeassistant_default_service_and_401():
    s = await run("homeassistant", {"url": "http://ha:8123", "token": "LL"}, reply=[])
    assert str(s["req"].url).endswith("/api/services/notify/notify")
    with pytest.raises(RuntimeError) as e:
        await run("homeassistant", {"url": "http://ha:8123", "token": "LLSECRET"}, status=401, text="401: Unauthorized")
    assert "Home Assistant" in str(e.value) and "401" in str(e.value) and "LLSECRET" not in str(e.value)


# ---- валидация, SSRF полета, възможности, каталог -----------------------------------
@pytest.mark.parametrize("kind,cfg", [
    ("viber", {"auth_token": "t"}), ("slack", {"webhook_url": "http://x"}), ("teams", {"webhook_url": "https://x", "format": "zz"}),
    ("signal", {"api_url": "http://s", "number": "abc", "recipients": "+359888123456"}),
    ("signal", {"api_url": "http://s", "number": "+359888000111"}),
    ("sms", {"url": "https://x/?t={text}&z={zzz}"}), ("sms", {"url": "https://x/?to={to}&t={text}"}),
    ("sms", {"url": "https://x/?t={nope}"}), ("mqtt", {"topic": "a/#"}), ("mqtt", {"topic": ""}),
    ("mqtt", {"topic": "a/b", "qos": 2}), ("homeassistant", {"url": "http://ha"}),
    ("homeassistant", {"url": "http://ha", "token": "t", "service": "Bad Name"}),
])
def test_invalid_configs_rejected(kind, cfg):
    ok, why = validate_config(kind, cfg)
    assert not ok and why


def test_valid_configs_and_examples_pass():
    for k in A.KINDS:
        cfg = catalog.example_config(k)
        # примерите на тайните полета са празни → попълваме ги за проверката
        for f in catalog.describe(k)["fields"]:
            if f["required"] and not cfg.get(f["key"]):
                cfg[f["key"]] = "https://hooks.example.com/x" if f["key"].endswith("url") else "x"
        cfg.update({"signal": {"recipients": "+359888123456"}, "apprise": {"urls": "tgram://t/c"},
                    "sms": {"to": "+359888123456"}}.get(k, {}))
        ok, why = validate_config(k, cfg)
        assert ok, (k, why)


def test_every_kind_has_adapter_caps_catalog_and_secret_fields():
    for k in NEW:
        assert k in A.ADAPTERS and k in A.CAPABILITIES and k in catalog.CATALOG and k in S.SECRET_FIELDS
    assert set(A.KINDS) == set(catalog.CATALOG) == set(A.CAPABILITIES)
    for k, c in catalog.CATALOG.items():
        assert c["about"]["bg"] and c["about"]["en"], k
        for f in c["fields"]:
            assert f["label"]["bg"] and f["label"]["en"], (k, f["key"])
        assert set(S.SECRET_FIELDS.get(k, ())) <= {f["key"] for f in c["fields"]}, k
    assert capabilities("slack")["link"] is True


def test_url_hosts_for_new_kinds():
    assert url_hosts("slack", {"webhook_url": "https://hooks.slack.com/services/a"}) == ["hooks.slack.com"]
    assert url_hosts("sms", {"url": "https://sms.test/send?to={to}"}) == ["sms.test"]
    assert url_hosts("signal", {"api_url": "http://sig:8080"}) == ["sig"]
    assert url_hosts("homeassistant", {"url": "http://ha.local:8123"}) == ["ha.local"]
    assert url_hosts("mqtt", {"topic": "a"}) == []


def test_secrets_roundtrip_new_kinds():
    pub, sec = S.split_config("sms", {"url": "https://x/?k=SECRET&to={to}&t={text}", "to": "+359", "token": "T", "method": "GET"})
    assert "url" not in pub and "token" not in pub and pub["to"] == "+359" and set(sec) == {"url", "token"}
    masked, setf = S.mask_config("sms", pub, S.encrypt(sec))
    assert masked["url"] == S.MASK and "SECRET" not in json.dumps(masked) and setf == ["token", "url"]


def test_fold_title_and_link_for_plain_channels():
    o = A.Outgoing(message="m", title="T", link="https://l")
    f = A.fold("telegram", o)
    assert f.message == "T\nm\nhttps://l" and f.link is None
    s = A.fold("slack", o)
    assert s.message == "m" and s.title == "T" and s.link == "https://l"
    assert A.fold("telegram", A.Outgoing(message="x https://l", link="https://l")).message == "x https://l"


def test_mask_text_hides_new_secret_urls():
    assert "SECRETX" not in S.mask_text("POST https://hooks.slack.com/services/T0A/B0B/SECRETX")
    assert "ABCSIG" not in S.mask_text("https://x.logic.azure.com/w?api-version=1&sig=ABCSIG")
