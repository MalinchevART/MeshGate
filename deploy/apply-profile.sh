#!/usr/bin/env bash
# №30: прилага профил от deploy/profiles/<име>.env върху deploy/.env (ключовете се заменят, тайните не се пипат).
# Употреба: bash apply-profile.sh rpi5      (след това: docker compose up -d)
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$HERE"
P="${1:-}"
[ -n "$P" ] && [ -f "profiles/$P.env" ] || { echo "Профили: $(ls profiles | sed 's/\.env$//' | tr '\n' ' ')"; exit 1; }
[ -f .env ] || { echo "Няма deploy/.env — първо bash gen-env.sh"; exit 1; }
grep -v '^\s*#' "profiles/$P.env" | grep '=' | while IFS='=' read -r k v; do
  if grep -q "^${k}=" .env; then sed -i "s|^${k}=.*|${k}=${v}|" .env; else echo "${k}=${v}" >> .env; fi
done
echo "✔ Профил „$P“ записан в deploy/.env. Приложи: docker compose up -d (после Система → Запас → „Приложи давността“)."
