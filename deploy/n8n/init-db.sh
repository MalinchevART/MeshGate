#!/bin/sh
# Ф16a: създава ОТДЕЛНА база `n8n` и роля `n8n` в съществуващия Postgres.
# Идемпотентен (безопасно при всеки старт); НЕ пипа базата на MeshGate.
# Пуска се от услугата n8n-db-init (профил n8n) с админ паролата от .env.
set -eu
: "${N8N_DB_PASSWORD:?N8N_DB_PASSWORD липсва в .env}"
psql -v ON_ERROR_STOP=1 -v pw="$N8N_DB_PASSWORD" -d postgres <<'SQL'
SELECT format('CREATE ROLE n8n LOGIN PASSWORD %L', :'pw')
  WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'n8n') \gexec
SELECT format('ALTER ROLE n8n PASSWORD %L', :'pw') \gexec
SELECT 'CREATE DATABASE n8n OWNER n8n'
  WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'n8n') \gexec
SQL
echo "n8n: базата и ролята са готови"
