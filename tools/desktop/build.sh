#!/usr/bin/env bash
# Сглобява трите програми за Windows (и за Linux при проба): tools/desktop/build.sh [изходна папка]
# Кодът на сървъра влиза в MeshGate-Setup.exe от последния commit.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
ROOT="$(cd ../.. && pwd)"
OUT="${1:-$ROOT/dist-desktop}"; mkdir -p "$OUT"
VER="$(sed -n 's/^VERSION = "\(.*\)"/\1/p' "$ROOT/apps/api/app/version.py")"
python3 - <<'PY'
css, js = open("style.css", encoding="utf8").read(), open("common.js", encoding="utf8").read()
for p in ("setup", "backup"):
    s = open(f"{p}/page.src.html", encoding="utf8").read()
    open(f"{p}/page.html", "w", encoding="utf8").write(s.replace("/*STYLE*/", css).replace("/*COMMON*/", js))
PY
git -C "$ROOT" archive --format=zip -o "$PWD/setup/payload.zip" HEAD README.md CHANGELOG.md deploy apps/api apps/web apps/center $(cd "$ROOT" && ls LICENSE* 2>/dev/null || true)
F="-s -w -X main.Version=$VER"
export CGO_ENABLED=0 GOFLAGS=-trimpath
GOOS=windows GOARCH=amd64 go build -ldflags "$F -H windowsgui" -o "$OUT/MeshGate-Setup.exe" ./setup
GOOS=windows GOARCH=amd64 go build -ldflags "$F -H windowsgui" -o "$OUT/MeshGate-Backup.exe" ./backup
GOOS=windows GOARCH=amd64 go build -ldflags "-s -w" -o "$OUT/MeshGate-Export.exe" ./export
if [ "${LINUX:-}" = 1 ]; then for p in setup backup export; do go build -ldflags "$F" -o "$OUT/$p" "./$p"; done; fi
ls -la "$OUT"
