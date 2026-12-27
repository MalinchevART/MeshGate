# nm.entity.v1 и `/v1/ext/capabilities` (договор на комплекта N&M Control)

## nm.entity.v1 — общи имена и цветове

Един нод (гейт, мост, зона…) има едно име, кратко име и цвят във всички продукти. Източник на истина е MeshGate.

`GET /v1/ext/names` (обхват `read:names`; `read:*` го покрива), на партиди: `?limit=1..2000` (по подразбиране 500), `?cursor=`, `?since=` (ISO-8601). Отговор: `{data:[…], next_cursor, next_since}`.

```json
{"schema":"nm.entity.v1","kind":"node","id":"!2c1a5b3c","name":"Връх Мусала","short_name":"МУС",
 "alias":null,"quality":"ok","known":true,"status":"known","color_slot":9,"updated_at":"2026-11-13T20:00:00Z"}
```

* `known=false` / `status:"?"` — името още не е известно (няма NODEINFO/MAP_REPORT или е име по подразбиране); `short_name` е `"?"`.
* **Правило за цветовия слот** (същото като `web/src/core/colors.ts` `entityColorIndex`):
  `slot = FNV-1a-32( UTF-16 кодовите единици на "<kind>:<id>" ) % 12 + 1` → 1..12
  (offset `0x811C9DC5`, prime `0x01000193`, 32-битово). `kind` ∈ `node|gateway|bridge|channel|zone|filter`; за нод `id` е `!xxxxxxxx` с малки букви.
  Всеки продукт мапва слота на своята палитра (в MeshGate: `--cat-1..--cat-12`). Тестови вектори: `node:!2c1a5b3c → 9`, `gateway:!aaaa0001 → 4`, `bridge:мост-1 → 6`, `zone:public → 3`.
* Реализация: `apps/api/app/ext/entity.py`, тест `tests/unit/test_ext.py::test_entity_color_slot_matches_web_colors_ts`.

## `GET /v1/ext/capabilities` (`nm.capabilities.v1`)

Клиентът пита какво умее инстанцията, преди да покаже бутон. Всеки валиден токен (без допълнителен обхват).

```json
{"data":{"schema":"nm.capabilities.v1","product":"meshgate","instance":"main","version":"0.1.0",
 "contracts":{"ext":"v1","packet":"mg.packet.v1","event":"nm.event.v1","status":"nm.status.v1","entity":"nm.entity.v1","capabilities":"nm.capabilities.v1"},
 "modules":{"ingest":true,"bridges":true,"filters":true,"zones":true,"routing":true,"automation":true,"outbound":true,
            "enrichment":true,"analytics":true,"center":true,"ext_ws":true,"home_assistant":false,"backup":false},
 "mode_outbound":"simulate","scopes":["read:packets","…"],"ws":{"path":"/v1/ext/ws","channels":{},"schemas":{}}}}
```

`mode_outbound`: `simulate | json_downlink | protobuf | paused | off`.

Същото влиза в retained статуса `nm/meshgate/<инст>/status` (`nm.status.v1`) като плоски полета:
`capabilities[]` (имена на включените модули), `contracts{}`, `mode_outbound`, `backup_age_s` (възраст на последния бекъп, закръглена до час; липсва/`null` при ръчен режим).
Статусът се публикува наново само при промяна (проверка на всеки ~30 s).
