#!/usr/bin/env bash
# MeshGate Linux installer + continuity service (ADR-009).
# One command on a fresh Debian/Ubuntu-class machine:
#   bash deploy/install-linux.sh
# What it does:
#   1. installs Docker Engine + Compose plugin + git if missing (apt),
#   2. generates deploy/.env if missing (prints the initial admin password),
#   3. brings the stack up (docker compose up -d),
#   4. optionally installs a systemd unit (meshgate.service) so the stack
#      survives reboots — run with: sudo bash deploy/install-linux.sh --service
# Idempotent: safe to run again at any time.
set -euo pipefail
cd "$(dirname "$0")"

ok()  { echo "  [OK] $1"; }
bad() { echo "  [!!] $1"; }

echo "============================================"
echo "  MeshGate - Linux install (check / fix / run)"
echo "============================================"

# --- 1. Docker -------------------------------------------------------------
if command -v docker >/dev/null 2>&1 && docker compose version >/dev/null 2>&1; then
  ok "Docker + Compose present"
else
  echo "  ... installing Docker Engine + Compose (official apt repo)"
  sudo apt-get update -y
  sudo apt-get install -y ca-certificates curl gnupg
  sudo install -m 0755 -d /etc/apt/keyrings
  . /etc/os-release
  # складът на Docker е различен за Debian (и Raspberry Pi OS) и за Ubuntu (и производните ѝ)
  case " ${ID:-} ${ID_LIKE:-} " in
    *" ubuntu "*) DOCKER_OS=ubuntu; CODENAME="${UBUNTU_CODENAME:-$VERSION_CODENAME}" ;;
    *) DOCKER_OS=debian; CODENAME="${DEBIAN_CODENAME:-$VERSION_CODENAME}" ;;
  esac
  curl -fsSL "https://download.docker.com/linux/${DOCKER_OS}/gpg" | \
    sudo gpg --dearmor --yes -o /etc/apt/keyrings/docker.gpg
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/${DOCKER_OS} ${CODENAME} stable" | \
    sudo tee /etc/apt/sources.list.d/docker.list > /dev/null
  sudo apt-get update -y
  sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
  sudo systemctl enable --now docker
  ok "Docker installed"
fi

# docker group: run compose without sudo (needs re-login to take effect)
if ! id -nG "$USER" 2>/dev/null | grep -qw docker; then
  echo "  ... adding $USER to the docker group (re-login to apply)"
  sudo usermod -aG docker "$USER" || true
fi

# групата важи чак след нов вход — дотогава (първото пускане) през sudo
DC="docker"
docker info >/dev/null 2>&1 || DC="sudo docker"

# --- 2. .env (secrets) ------------------------------------------------------
if [ ! -f .env ]; then
  echo "  ... generating deploy/.env (initial admin password below)"
  # №30: профил на хоста — MESHGATE_PROFILE=rpi5 за Raspberry Pi 5 (или отговори тук)
  if [ -z "${MESHGATE_PROFILE:-}" ] && [ -t 0 ]; then
    read -rp "  Host profile: 1) standard  2) Raspberry Pi 5 [1]: " _p; [ "${_p:-1}" = "2" ] && export MESHGATE_PROFILE=rpi5
  fi
  bash gen-env.sh
else
  ok "deploy/.env present"
fi

mkdir -p backups      # иначе Docker я създава като root и ръчният бекъп няма право да пише

# --- 3. stack ---------------------------------------------------------------
echo "  ... docker compose up -d"
if ! $DC compose up -d --build; then
  bad "compose up failed - is the docker daemon running?"
  exit 1
fi

echo "  ... waiting for the api healthcheck"
for i in $(seq 1 60); do
  st=$($DC inspect --format '{{.State.Health.Status}}' meshgate-api-1 2>/dev/null || echo starting)
  [ "$st" = "healthy" ] && break
  sleep 3
done
ok "api: $st"

ADMIN_PW=$(grep -E '^MESHGATE_ADMIN_PASSWORD=' .env | cut -d= -f2- || true)
echo ""
echo "============================================================"
echo "  MeshGate is up:  http://localhost/"
echo "  Initial admin password: ${ADMIN_PW:-<see deploy/.env>}"
echo "  (the UI asks you to change it on first login)"
echo "============================================================"

# --- 4. optional systemd continuity (survives reboot) ------------------------
if [ "${1:-}" = "--service" ]; then
  echo "  ... installing systemd unit (meshgate.service)"
  sudo tee /etc/systemd/system/meshgate.service > /dev/null <<UNIT
[Unit]
Description=MeshGate stack (docker compose)
Requires=docker.service
After=docker.service network-online.target

[Service]
Type=oneshot
RemainAfterExit=yes
WorkingDirectory=$(pwd)
ExecStart=/usr/bin/docker compose up -d
ExecStop=/usr/bin/docker compose down
TimeoutStartSec=300

[Install]
WantedBy=multi-user.target
UNIT
  sudo systemctl daemon-reload
  sudo systemctl enable meshgate.service
  ok "meshgate.service enabled - the stack starts on boot"
fi

echo "Done. Watchdog (optional): watch -n 60 'docker compose ps'"
