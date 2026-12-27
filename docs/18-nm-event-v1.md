# nm.event.v1 — вътрешният протокол на комплекта N&M Control

Трафикът на комплекта тече като собствен протокол и MeshGate го третира като **вътрешна зона**
(`internal`, виж ADR-011). Всеки продукт (MeshGate, N&M Control Center, MeshControl, NetSight, NVR)
публикува и чете на едно и също място по една и съща схема.

## Теми
| Тема | Съдържание | Retain |
|---|---|---|
| `nm/<product>/<instance>/events/<kind>` | събитие `nm.event.v1` | не |
| `nm/<product>/<instance>/status` | `nm.status.v1` — `online`/`offline` | **да** (+ LWT) |
| `nm/<product>/#` | свободни теми на продукта (команди, отговори) | по продукта |

MeshGate: `nm/meshgate/<instance>/events/<kind>`, `nm/meshgate/<instance>/status`.
`<instance>` = `MESHGATE_INSTANCE` (по подразбиране `main`; символи `A–Z a–z 0–9 _ -`).
Старите `mg/events/<kind>` продължават да се публикуват (съвместимост с n8n/Node-RED/HA).

## Плик (JSON схема: `docs/schemas/nm-event-v1.schema.json`)
```json
{
  "schema": "nm.event.v1",
  "id": "5d0f7a2e-8c1b-4b0e-9a55-0c2f6f3d1a11",
  "ts": "2026-11-11T12:00:00.123Z",
  "source": {"product": "meshgate", "instance": "main", "version": "0.1.0"},
  "kind": "mesh.text",
  "severity": "info",
  "subject": {"type": "node", "id": "!2c1a5b3c", "name": "Витоша", "long_name": "…", "short_name": "VIT"},
  "gateway": "!aaaa0001",
  "channel": "LongFast",
  "zone": "own",
  "data": {"text": "здравей", "snr": 5.5, "hops": 1}
}
```
- `kind` е задължителен и точкуван (`mesh.text`, `mesh.telemetry`, `mesh.position`, `mqtt.topic`,
  `node.new`, `node.renamed`, …). Нови видове се добавят без промяна на версията.
- `severity`: `info` | `warn` | `critical`.
- `subject`: предметът на събитието (възел) или `null`.
- `zone`: зоната на трафика, породил събитието.
- `data`: плосък речник (низ/число/bool/null). Потребителите игнорират непознатите ключове.
- Несъвместима промяна → `nm.event.v2` на нови теми; v1 се поддържа ≥ 12 месеца.

## Статус и LWT
При връзка продуктът публикува retained `{"schema":"nm.status.v1","state":"online", "source":{…},"ts":…}`;
в CONNECT регистрира LWT със `state:"offline"` (retain, QoS 1). При чисто спиране публикува `offline`.

## Достъп (креденшъл „suite-product“)
`POST /v1/broker/credentials/suite {"product":"netsight"}` → потребител `nm-netsight` (парола се
показва веднъж): **публикува** само `nm/netsight/#`, **чете** `nm/#`, всичко останало е забранено.
Публикуване в `nm/#` или `mg/events/#` от друг (не suite) клиент е зона `external → internal` — по
подразбиране **deny** (Интеграции → Зони).
