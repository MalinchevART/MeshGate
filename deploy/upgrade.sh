#!/usr/bin/env bash
# №18: Обновяване без загуба на данни.
#   1. бекъп (pg_dump + .env + compose)             — bash deploy/backup.sh
#   2. нови образи (build/pull), БЕЗ рестарт
#   3. пробно прилагане на миграциите на НОВИЯ код върху живата база в транзакция, която се отменя
#      (python -m app.upgrade; при грешка спираме — нищо не е променено)
#   4. рестарт само на API (приемникът): EMQX остава включен и пази постоянната QoS 1 сесия
#      „meshgate-ingest“ → пакетите, пратени докато API-то е спряно, се връщат след свързване;
#      периодът се записва като „дупка в данните“ (сива ивица върху графиките)
# Употреба: bash deploy/upgrade.sh [--check]     (--check = само стъпки 1–3, без рестарт)
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT/deploy"
CHECK=0; [ "${1:-}" = "--check" ] && CHECK=1

echo "1/4 Бекъп…"
bash ./backup.sh "${BACKUP_DIR:-backups}"

echo "2/4 Нови образи (без рестарт)…"
docker compose pull --ignore-buildable 2>/dev/null || true
docker compose build api web

echo "3/4 Пробно прилагане на миграциите (транзакция, която се отменя)…"
if ! docker compose run --rm --no-deps -T api python -m app.upgrade; then
  echo "✘ Пробните миграции пропаднаха — не рестартирам. Бекъпът е направен, системата работи на старата версия." >&2
  exit 1
fi
[ "$CHECK" = 1 ] && { echo "✔ Проверката мина (--check): нищо не е рестартирано."; exit 0; }

echo "4/4 Рестарт на API и уеб (EMQX и базата остават)…"
docker compose up -d --no-deps api web
for i in $(seq 1 60); do
  if docker compose exec -T api python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/v1/system/health', timeout=3).status == 200 else 1)" >/dev/null 2>&1; then
    echo "✔ Обновено. Проверете /admin/system → Обновяване (сесия, дупка в данните)."; exit 0
  fi
  sleep 2
done
echo "⚠ API не отговаря след 2 минути — вижте: docker compose logs api" >&2
exit 2
