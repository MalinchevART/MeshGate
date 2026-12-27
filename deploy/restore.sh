#!/usr/bin/env bash
# Restore на backup в ТЕКУЩАТА инсталация. Замества ЦЯЛАТА база с архива.
# Употреба: bash deploy/restore.sh <файл.dump>
#   1. архивът се проверява, преди да се пипне каквото и да е
#   2. сегашната база се записва в backups/pre-restore-<дата>.dump
#   3. базата се създава наново празна и архивът се налива в нея (или целият, или никакъв)
#   4. стекът се вдига винаги — и при грешка
# (pg_restore --clean върху по-нова схема спираше по средата и оставяше api спрян)
set -euo pipefail
FILE="${1:?укажи .dump файл}"
[ -f "$FILE" ] || { echo "Няма файл: $FILE"; exit 1; }
FILE="$(cd "$(dirname "$FILE")" && pwd)/$(basename "$FILE")"
cd "$(dirname "${BASH_SOURCE[0]}")"

pg() { docker compose exec -T postgres sh -c "$1"; }

docker compose up -d postgres
for _ in $(seq 1 30); do pg 'pg_isready -q -U "$POSTGRES_USER" -d postgres' </dev/null && break; sleep 1; done

echo "1/4 Проверка на архива…"
pg 'pg_restore --list' < "$FILE" > /dev/null || { echo "✘ Архивът не се чете — нищо не е променено."; exit 1; }

trap 'docker compose up -d' EXIT
docker compose stop api web 2>/dev/null || true

echo "2/4 Копие на сегашната база…"
mkdir -p backups
SAFE="backups/pre-restore-$(date +%Y%m%d-%H%M%S).dump"
pg 'pg_dump -Fc -U "$POSTGRES_USER" "$POSTGRES_DB"' </dev/null > "$SAFE"
echo "    $SAFE"

load() {   # load <файл>
  pg 'dropdb --force --if-exists -U "$POSTGRES_USER" "$POSTGRES_DB" && createdb -U "$POSTGRES_USER" "$POSTGRES_DB"' </dev/null
  pg 'pg_restore --exit-on-error --single-transaction -U "$POSTGRES_USER" -d "$POSTGRES_DB"' < "$1"
}

echo "3/4 Наливане на архива…"
if ! load "$FILE"; then
  echo "✘ Архивът не се наля. Връщам предишната база…"
  load "$SAFE" && echo "✔ Предишната база е върната." || echo "✘ И връщането не стана; копието е в deploy/$SAFE"
  exit 1
fi

echo "4/4 Старт…"
echo "✔ Restore готов. Базата се допълва сама до версията на кода при старта на api. Предишната база: deploy/$SAFE"
