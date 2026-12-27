# Grafana

## Вграден (по избор, препоръчително) — Ф16b

Изключен по подразбиране (не тежи на Raspberry Pi). Пуска се с един ред от папка `deploy`:

    docker compose --profile grafana up -d prometheus grafana

или през менюто: `meshgate.cmd` → **20** (Старт на Grafana), **21** (Спри). Неинтерактивно: `meshgate.cmd grafana-start` / `grafana-stop`.

- Адрес: `http://<гейта>/grafana/` (портът 3000 не се публикува; достъп само през Traefik). Бутон „Графики · Grafana“ има и в уеба (Автоматизация).
- Вход: потребител `admin`, парола `GRAFANA_ADMIN_PASSWORD` от `deploy/.env`. Ако ключът липсва, паролата е `admin` — смени я.
  Смяна: сложи нова стойност в `.env` и `docker compose --profile grafana up -d grafana`; ако вече си влизал,
  паролата е запазена в тома `grafana_data` — смени я от профила в Grafana или с
  `docker compose --profile grafana exec grafana grafana cli admin reset-admin-password НОВА`.
- Таблото „MeshGate“ е вече заредено (папка MeshGate, начална страница) — без ръчна настройка. Копие: `deploy/grafana/dashboards/meshgate.json`
  (същото като `meshgate.json` тук, но с фиксиран източник `meshgate-prometheus`).
- Как работи: малък `prometheus` (15 дни история, том `prometheus_data`) събира `http://api:8000/metrics` на всеки 30 s.
  `/metrics` е защитен: Prometheus праща `Authorization: Bearer $MESHGATE_METRICS_TOKEN` (отделен токен само за четене, в `.env`;
  менюто/`gen-env.sh`/`grafana/ensure-env.sh` го генерират; `api` трябва да е рестартиран с него — `up -d` го прави сам).
- Provisioning: `deploy/grafana/provisioning/{datasources,dashboards}/`. Версии: `GRAFANA_VERSION`, `PROMETHEUS_VERSION` в `.env`.
- Статус за интерфейса: `GET /v1/integrations/grafana/status`.

## Външен Grafana/Prometheus (ръчно)

1. Prometheus: scrape `GET /metrics` на API (заглавка `Authorization: Bearer $MESHGATE_METRICS_TOKEN`).
2. Grafana → Dashboards → Import → качи `meshgate.json` (или `GET /v1/analytics/grafana-dashboard`), избери Prometheus източник.

Метриките са с ограничена кардиналност: няма етикет по възел/пакет. Нови: `meshgate_guard_blocks_5m{guard,verdict}`,
`meshgate_outbound_*` (опашка, пауза, бюджет), `meshgate_queue_dropped_total{queue}`, `meshgate_health_check_level{check}`,
`meshgate_disk_free_percent`, `meshgate_db_size_bytes`, `meshgate_backup_age_seconds`.
## Общ вход (Ф16c, ADR-013)

С бутона „Графики · Grafana“ влизаш в Grafana **със своя акаунт от MeshGate, без втори вход**.

Как работи: Traefik пита `GET /v1/auth/forward` (вътрешно към `api`) с твоята сесия; API-то връща потребител и роля в `X-Webauth-*`, а Grafana (auth proxy) ги приема от подмрежата `meshnet` (172.28.0.0/16, фиксирана в compose). Акаунтът в Grafana се създава автоматично при първото влизане, а ролята се опреснява на ~60 сек (`SYNC_TTL`).

| Роля в MeshGate | Роля в Grafana | Може |
|---|---|---|
| admin | Admin | всичко, вкл. източници и потребители |
| operator | Editor | редакция на табла |
| viewer | Viewer | само гледане |

Авариен вход: без сесия на гейта Grafana показва собствената си форма — влез с мастер админа `admin` и парола `GRAFANA_ADMIN_PASSWORD` от `deploy/.env`. Ако потребителското име на гейта също е `admin`, то се свързва с този същия акаунт.

Следи: 401/цикъл от пренасочвания = провери middleware `grafana-sso`; няма акаунт/роля = заглавката не стига (виж `docker compose logs traefik grafana`); „proxy not whitelisted“ = подмрежата на `meshnet` не е 172.28.0.0/16 (`docker network inspect meshgate_meshnet`).
