#!/usr/bin/env bash
# Генерира deploy/.env със случайни тайни (еднократно; .env не се комитва).
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$HERE"

if [ -f .env ]; then echo "deploy/.env вече съществува — не презаписвам."; exit 0; fi

rand() { openssl rand -hex "${1:-24}"; }

# Начална парола по подразбиране за първо влизане (синхронизирана с
# app/security.py DEFAULT_ADMIN_PASSWORD). Системата показва банер + меню за смяна.
ADMIN_PASS='admin'
cat > .env <<EOF
# Генерирано от gen-env.sh на $(date +%Y-%m-%d). НЕ СЕ КОМИТВА.
POSTGRES_USER=meshgate
POSTGRES_PASSWORD=$(rand 18)
POSTGRES_DB=meshgate

MESHGATE_SECRET_KEY=$(rand 32)
MESHGATE_ADMIN_USER=admin
MESHGATE_ADMIN_PASSWORD=${ADMIN_PASS}

EMQX_DASHBOARD_PASSWORD=$(rand 16)
EMQX_INGEST_USER=meshgate-ingest
EMQX_INGEST_PASSWORD=$(rand 18)


RETENTION_PACKETS_RAW=14
RETENTION_EVENTS=365

# Ф16a: n8n (профил n8n, изключен по подразбиране). ВНИМАНИЕ: ключът криптира
# креденшъла в n8n — не го сменяй след първото вдигане и го включи в backup.
N8N_ENCRYPTION_KEY=$(rand 32)
N8N_DB_PASSWORD=$(rand 18)
# Ф16b: Grafana (профил grafana). Парола за вход на /grafana/ и токен само за четене на /metrics
GRAFANA_ADMIN_PASSWORD=admin
MESHGATE_METRICS_TOKEN=$(rand 24)
# Адрес, на който браузърът отваря MeshGate (за n8n линкове/webhook URL).
# За друг компютър/порт/домейн: http://192.168.1.10 и MESHGATE_PUBLIC_HOST=192.168.1.10
MESHGATE_PUBLIC_URL=http://localhost
MESHGATE_PUBLIC_HOST=localhost

# N&M Control Center (ADR-012): токен на center-deployer (профил center) и
# папката deploy, както я вижда Docker на хоста (попълва center/ensure-env.sh)
CENTER_DEPLOYER_TOKEN=$(rand 24)
MESHGATE_HOST_DEPLOY_DIR=
EOF
chmod 600 .env
# №30: MESHGATE_PROFILE=rpi5 bash gen-env.sh  → веднага прилага профила
if [ -n "${MESHGATE_PROFILE:-}" ] && [ "${MESHGATE_PROFILE}" != "standard" ]; then
  bash "$HERE/apply-profile.sh" "${MESHGATE_PROFILE}"
fi
echo "✔ Създаден deploy/.env"
echo "  Администратор в UI:  admin / ${ADMIN_PASS}"
echo "  (запиши си паролата; тя е и в .env под MESHGATE_ADMIN_PASSWORD)"
