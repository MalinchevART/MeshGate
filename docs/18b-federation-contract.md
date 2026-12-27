# 18b — Договор за федерация `/v1/ext` (v1)

Стабилен интерфейс на MeshGate за **MeshControl** (плъгин `meshgate-source`), **N&M Контролния център** и **n8n**.
Машинно описание: `docs/api/ext-v1.json` (OpenAPI 3.1, генерира се с `python tools/export_openapi.py`; живо: `GET /v1/ext/openapi.json`).
Свързан документ: `docs/18-nm-event-v1.md` (шината на комплекта `nm.event.v1`).

## 1. Автентикация и обхвати
Токен се създава от **Интеграции → Външен API (токени)** (само админ), показва се веднъж; в базата е само SHA-256. Заглавие: `Authorization: Bearer mg_…`.
Липсващ/лош токен → `401`; токен без нужния обхват → `403` (`forbidden: липсва обхват …`).

| Обхват | Дава |
|---|---|
| `read:packets` | `/packets`, `/packets/{from}/{id}/heard`, WS канал `packet` |
| `read:nodes` | `/nodes`, `/nodes/{node_id}/paths`, `/nodes/{node_id}/profile`, WS канал `node.enriched` |
| `read:gateways` | `/gateways`, WS канал `gateway.state` |
| `read:bridges` | `/bridges`, `/bridges/{bridge_id}/counters`, WS канал `bridge.counters` |
| `read:analytics` | `/anomalies`, `/analytics/{metric}`, `/timeline`, WS канал `anomaly` |
| `read:zones` | `/zones/flows`, WS канал `filter.changed` |
| `read:names` | `GET /names` — общи имена и цветови слот (`nm.entity.v1`), на партиди |
| `read:critical` | `/critical`, WS канал `critical` |
| `write:filters` | `POST /filters/from-context`, `POST /filters/{id}/activate` (само `dry_run`, само собствените чернови на токена; `enforce` пуска админ в MeshGate) |
| `write:notify` | `POST /notify` — известие през каналите на Гейта; записва се в журнала на доставките (източник `ext`) |
| `write:names` | `PUT /names` — локален прякор само в Гейта, никога в mesh; с одит |
| `write:anomalies` | `POST /anomalies/{anomaly_id}/ack` |
| `events:subscribe` | `WS /v1/ext/ws` |

`read:*` покрива всички `read:…` (НЕ покрива `write:` и `events:`). Токените от преди Ф9 получиха `read:*`. Нов токен без явен списък също получава `read:*`.
Токенът може да има срок, лимит заявки/мин (`429` с `Retry-After`), списък разрешени IP.

## 2. Точки (всички под `/v1/ext`)
`GET /me` · `GET /capabilities` (модули, режим на изхода, версии на договорите — питай го преди да покажеш бутон) · `GET /names` · `PUT /names` · `GET /nodes?since=&cursor=&limit=` · `GET /nodes/{node_id}/paths?hours=` · `GET /nodes/{node_id}/profile` · `GET /gateways?hours=` · `GET /bridges` · `GET /bridges/{bridge_id}/counters` · `GET /packets?before=&limit=&from=&channel=&portnum=&gateway=` · `GET /packets/{from_node}/{packet_id}/heard` · `GET /anomalies` · `POST /anomalies/{anomaly_id}/ack` · `GET /critical` · `GET /timeline` · `GET /analytics/{metric}` · `GET /zones/flows` · `POST /filters/from-context` · `POST /filters/{rule_id}/activate` · `POST /outbound/send` · `POST /notify` · `GET /openapi.json`.

- Времена: UTC, `2026-11-11T14:48:17.460Z`. Отговор: `{"data": …}`; страниране: `next_cursor` (подава се като `before=` / `cursor=`). Курсорът е непрозрачен; `?before=` приема и ISO време.
- **Възли, инкрементално:** `since` е включително; клиентът презаписва по `id`. Когато `next_cursor` е празен, следващото обновяване започва от `next_since`. Всеки възел носи `attrs` — текущата стойност на атрибут с `source`, `confidence`, гейт/мост/зона.
- **Мостове** не връщат адреси, потребители или пароли — само здраве, броячи и обобщение на защитите.
- **Ключ на пакет** е винаги `(from, packet_id)` — `packet_id` е брояч на подателя и колизира между податели.

## 3. WebSocket `/v1/ext/ws`
1. Свързване, после **първо съобщение** `{"auth":"<token>"}` до **5 s** (токен в URL няма). Затваряне: `4408` няма auth, `4401` лош токен, `4403` няма `events:subscribe`, `4400` първото съобщение не е auth, `4429` твърде много клиенти.
2. `{"type":"ready","scopes":[…],"channels":[…]}`.
3. Клиентът: `{"sub":["packet","anomaly"]}` (добавя), `{"unsub":[…]}`, `{"ping":1}`. Отговор `{"type":"subscribed","channels":[…]}`; грешка по канал: `{"type":"error","error":"unknown_channel|forbidden_channel","channel":…}`.
4. Събития: `{"type":"event","channel":"…","schema":"…","ts":…,"data":{…}}`. Канали: `packet` (`mg.packet.v1`), `bridge.counters` (на ~5 s), `anomaly` (`state: open|resolved`), `node.enriched` (`{nodes:[{node,attrs,name,badge}],more}`), `critical`, `gateway.state`, `filter.changed`, `outbound.result`.
5. **Обратен натиск:** опашка 500 на клиент; при препълване се изпуска най-старото и клиентът получава `{"type":"lag","dropped":n,"dropped_total":N}` — при `lag` презареди през REST. Пинг на 20 s без трафик.

### `mg.packet.v1`
```json
{"key":{"from":"!aabbccdd","packet_id":123456},"ts":"…Z","channel":"LongFast","portnum":1,"hops":2,"via_mqtt":false,
 "size":57,"attribution":{"source_kind":"direct|bridge","zone":"external","bridge_id":null,"gateway_id":"!11223344"},
 "heard_by_count":2,"verdict":"accepted|self_echo"}
```
Същата форма връща и `GET /packets`. `heard_by_count` в WS е към момента на изпращане; пълният списък — `/heard`.

## 4. Версиониране
- Пътят носи главната версия (`/v1/ext`). В рамките на v1 са позволени **само добавящи** промени: нови полета, нови точки, нови канали, нови стойности на изброими полета (клиентите ги игнорират).
- Счупващо (махане/преименуване, смяна на тип, нов задължителен параметър, нов обхват за съществуваща точка) → нов `/v2/ext`; v1 се поддържа успоредно.
- Договорът се пази от теста `test_contract_live_openapi_equals_snapshot` (живият OpenAPI = `docs/api/ext-v1.json`). Добавяща промяна: `python tools/export_openapi.py` и комит на снимката; `--check` казва кое е счупващо.
- Старият `GET /v1/integration/ws/packets?token=` е **отхвърлен** (връща `Deprecation: true` и `Warning`), остава работещ; ползвайте `/v1/ext/ws`.

## 5. CORS
`settings.ext.cors_origins` (Интеграции → Външен API → „CORS произходи“). По подразбиране празно = само същият произход. Точно съвпадение `https://host[:порт]`, без `*`. Важи само за `/v1/ext/*`.

## 6. Пример: MeshControl, плъгин `meshgate-source` (източник „G“)
1. В MeshGate: нов токен `meshcontrol` с `read:*`, `events:subscribe` (+ `write:filters` за „заглуши“); добави адреса на MeshControl в CORS.
2. Плъгинът пази `base_url` и токена; `GET /v1/ext/me` проверява връзката и обхватите.
3. Начално зареждане: `GET /nodes` (страници до празен `next_cursor`, запомни `next_since`), `GET /packets?limit=500`.
4. На живо: WS → `{"auth":…}` → `{"sub":["packet","node.enriched","anomaly"]}`; при `lag` — наваксване през `/packets` и `/nodes?since=`.
5. Сливане: всеки пакет става запис със **source = "G"**; `heard_by` се слива с пакетите на другите източници (M, S, …) по ключ **(from, packet_id)**; `attribution.gateway_id` е „чут от“. Подробности при клик: `/packets/{from}/{id}/heard`.
6. **Когато G е активен, M не се абонира за същия брокер** (иначе всичко се брои два пъти).
7. „Заглуши“: `POST /filters/from-context` → преглед (preview) → `POST /filters/{id}/activate` `dry_run`; enforce потвърждава админ в MeshGate.

## 7. Пример: Контролният център „Свържи“
1. В MeshGate: токен `center` с `read:*` (по желание `events:subscribe`).
2. В Центъра: „Свържи“ → тип *MeshGate*, адрес, токен. Центърът вика `GET /v1/ext/me` (проверка + обхвати), после `GET /bridges`, `/gateways`, `/anomalies` за здраве и `WS /v1/ext/ws` с `sub:["anomaly","bridge.counters"]` за времевата линия.
3. Отмяна: изтриване на токена в MeshGate → следващата заявка получава `401`.

## 8. Как друг продукт праща известие през Гейта
Окото/MeshEye, Vigito, MeshControl, NVR и Контролният център не пазят свои Telegram/Viber/… ключове — пращат едно и също тяло до Гейта, а той го доставя през каналите, които администраторът е настроил (Известия → Канали).

1. В **Интеграции → Външен API** направи токен с обхват `write:notify` (по желание лимит заявки/мин и разрешени IP). `read:*` НЕ го дава.
2. Прати `POST /v1/ext/notify`:

```bash
# до един канал по име (или по id)
curl -sS -X POST https://gate.example/v1/ext/notify \
  -H "Authorization: Bearer mg_xxxxxxxx" -H "Content-Type: application/json" \
  -d '{"channel":"alarm-telegram","title":"Окото: камера 3","text":"Няма сигнал от 2 минути","severity":"important","link":"https://oko.example/cameras/3"}'

# до всички включени канали от един вид
curl -sS -X POST https://gate.example/v1/ext/notify -H "Authorization: Bearer mg_xxxxxxxx" \
  -H "Content-Type: application/json" -d '{"kind":"viber","text":"Тест от Vigito"}'
```

Полета: `channel` **или** `kind` (един от двата е задължителен), `text` (1–2000), `title`, `severity` (`info` | `important` | `critical`, по подразбиране `info`), `link` (само http/https). Каналите, които нямат поле за заглавие/връзка (SMS, Signal, …), ги слагат в текста сами.

Отговор `200`: `{"data":{"ok":true,"delivered":1,"failed":0,"results":[{"channel":"alarm-telegram","kind":"telegram","ok":true,"ms":214,"error":null}]}}`.
Ако нито един канал не доставя — `502` с `error.code="delivery_failed"`, разбираема причина в `error.message` и същия `data.results`. Изключен канал се пропуска (`skipped:true`). Други кодове: `401` лош токен, `403` без `write:notify`, `404` няма такъв канал, `422` лоши полета, `429` лимитът на токена (`Retry-After` в секунди).

Всяка доставка се вижда в Известия → Журнал с източник `ext` и име на токена. Изпращането е веднага: тихите часове и прагът за важност на канала не се прилагат (викащият сам решава). `GET /v1/ext/capabilities` показва `modules.notify`, `notify.kinds` и `notify.scope`.
