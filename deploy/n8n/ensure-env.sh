#!/usr/bin/env bash
# Ф16a: дописва липсващите N8N_*/MESHGATE_PUBLIC_* в deploy/.env (стар .env от
# преди n8n). Идемпотентен; не пипа съществуващите стойности.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
[ -f .env ] || { echo "няма deploy/.env — първо вдигни стека (gen-env.sh)"; exit 1; }
rand() { openssl rand -hex "${1:-24}"; }
add() { grep -q "^$1=" .env || { printf '%s=%s\n' "$1" "$2" >> .env; echo "  + $1"; }; }
add N8N_ENCRYPTION_KEY "$(rand 32)"
add N8N_DB_PASSWORD "$(rand 18)"
add MESHGATE_PUBLIC_URL "http://localhost"
add MESHGATE_PUBLIC_HOST "localhost"
