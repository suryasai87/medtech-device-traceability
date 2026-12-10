#!/usr/bin/env bash
# Build the React SPA (frontend/) and publish it into app/static, which the FastAPI monolith serves (CONTRACT §2).
# app/static is committed so a clean clone deploys without npm.            Owner: FRONTEND-PLATFORM
#
#   scripts/build_frontend.sh            # install (npm ci, falling back to npm install) → typecheck + build → publish
#   SKIP_INSTALL=1 scripts/build_frontend.sh
#
# Every install uses the registry in frontend/.npmrc (the public npm registry by default;
# override with NPM_REGISTRY).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
FRONTEND="$ROOT/frontend"
STATIC="$ROOT/app/static"
REGISTRY="${NPM_REGISTRY:-https://registry.npmjs.org/}"

cd "$FRONTEND"
if [[ "${SKIP_INSTALL:-0}" != "1" ]]; then
  echo "› npm ci (registry: $REGISTRY)"
  if ! npm ci --registry "$REGISTRY" --no-audit --no-fund; then
    echo "› npm ci failed; falling back to npm install"
    npm install --registry "$REGISTRY" --no-audit --no-fund
  fi
fi

echo "› npm run build (tsc --noEmit && vite build)"
npm run build

if [[ ! -f "$FRONTEND/dist/index.html" ]]; then
  echo "✗ frontend/dist/index.html is missing after the build" >&2
  exit 1
fi

echo "› publishing frontend/dist → app/static"
mkdir -p "$STATIC"
# replace the contents (keep the directory itself so a running server's mount stays valid)
find "$STATIC" -mindepth 1 -maxdepth 1 -exec rm -rf {} +
cp -R "$FRONTEND/dist/." "$STATIC/"

count=$(find "$STATIC/assets" -type f | wc -l | tr -d ' ')
echo "✓ app/static/index.html + ${count} asset files"
