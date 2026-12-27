#!/usr/bin/env bash
# Ф16b: дописва липсващите GRAFANA_ADMIN_PASSWORD и MESHGATE_METRICS_TOKEN в
# deploy/.env. Идемпотентен; не пипа съществуващите стойности.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
[ -f .env ] || { echo "няма deploy/.env — първо вдигни стека (gen-env.sh)"; exit 1; }
rand() { openssl rand -hex "${1:-24}"; }
add() { grep -q "^$1=" .env || { printf '%s=%s\n' "$1" "$2" >> .env; echo "  + $1"; }; }
add GRAFANA_ADMIN_PASSWORD "admin"
add MESHGATE_METRICS_TOKEN "$(rand 24)"
add MESHGATE_PUBLIC_URL "http://localhost"
add MESHGATE_PUBLIC_HOST "localhost"
