#!/usr/bin/env bash
# N&M Control Center (ADR-012): дописва в deploy/.env токена на deployer-а и пътя
# на deploy папката, както я вижда Docker на хоста. Идемпотентен; не пипа
# съществуващите стойности (освен празен MESHGATE_HOST_DEPLOY_DIR).
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
[ -f .env ] || { echo "няма deploy/.env — първо вдигни стека (gen-env.sh)"; exit 1; }
rand() { openssl rand -hex "${1:-24}" 2>/dev/null || head -c "${1:-24}" /dev/urandom | od -An -tx1 | tr -d ' \n'; }
add() { grep -q "^$1=" .env || { printf '%s=%s\n' "$1" "$2" >> .env; echo "  + $1"; }; }
host_dir() {
  local p; p="$(pwd)"
  case "$(uname -s)" in
    # Git Bash на Windows: /c/Users/... -> Docker Desktop вижда хоста като /run/desktop/mnt/host/c/...
    MINGW*|MSYS*|CYGWIN*) printf '/run/desktop/mnt/host%s' "$p" ;;
    *) printf '%s' "$p" ;;
  esac
}
add CENTER_DEPLOYER_TOKEN "$(rand 24)"
if grep -q '^MESHGATE_HOST_DEPLOY_DIR=$' .env; then
  sed -i.bak "s#^MESHGATE_HOST_DEPLOY_DIR=\$#MESHGATE_HOST_DEPLOY_DIR=$(host_dir)#" .env && rm -f .env.bak
fi
add MESHGATE_HOST_DEPLOY_DIR "$(host_dir)"
add MESHGATE_PUBLIC_URL "http://localhost"
