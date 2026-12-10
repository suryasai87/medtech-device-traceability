#!/usr/bin/env bash
# All offline tests, then (optionally) live checks:
#   1 data + library unit (tests/unit, local PySpark 4.0.1 on JDK 17)   2 app API (tests/app, FastAPI TestClient + fakes)
#   3 frontend unit (vitest)                                             4 hygiene (no TODO/stub, no hard-coded ids)
#   5 shell syntax (bash -n)                                             6 bundle validate (hosted)          [--live]
#   7 live API checks against the deployed app (tests/live, pytest -m live)                                [--live]
#
#   scripts/test_all.sh [--live] [--no-frontend] [-p <profile>]
# Each suite runs on its own exit code; the script stops at the first failing suite.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
LIVE=0; FE=1; PROFILE="${DATABRICKS_PROFILE:-DEFAULT}"
while [[ $# -gt 0 ]]; do
  case "$1" in
    --live) LIVE=1; shift ;;
    --no-frontend) FE=0; shift ;;
    -p|--profile) PROFILE="$2"; shift 2 ;;
    -h|--help) sed -n '2,8p' "$0" | sed -E 's/^# ?//'; exit 0 ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done

export JAVA_HOME="${JAVA_HOME:-/opt/homebrew/opt/openjdk@17}"
INDEX="${PIP_INDEX_URL:-https://pypi.org/simple/}"
PY=(uv run -q --no-project --python 3.12 --index-url "$INDEX" --with-requirements requirements-dev.txt)
say() { printf '\n\033[1;36m== %s\033[0m\n' "$*"; }

say "1 data + library unit (tests/unit)"
"${PY[@]}" python -m pytest tests/unit

say "2 app API (tests/app)"
"${PY[@]}" python -m pytest tests/app

if [[ $FE -eq 1 ]]; then
  say "3 frontend unit (vitest)"
  (cd frontend && { [[ -d node_modules ]] || npm ci --registry https://registry.npmjs.org/ --no-audit --no-fund; } && npx tsc --noEmit && npx vitest run)
fi

say "4 hygiene"
if grep -rn -I -E "TODO|FIXME|XXX|lorem ipsum" app/mdt app/app.py src frontend/src scripts --include='*.py' --include='*.sql' --include='*.ts' --include='*.tsx' --include='*.sh' \
     | grep -v -E "scripts/test_all.sh"; then
  echo "hygiene: unfinished-work markers found (above)" >&2; exit 1
fi
if grep -rn -I -E "suryasai|cloud\.databricks\.com|<workspace-id>" app/mdt app/app.py src frontend/src resources \
     --include='*.py' --include='*.sql' --include='*.ts' --include='*.tsx' --include='*.yml' --include='*.json'; then
  echo "hygiene: hard-coded email / host / workspace id found (above)" >&2; exit 1
fi
echo "no TODO/FIXME markers; no hard-coded emails, hosts or workspace ids"

say "5 shell syntax"
for f in scripts/*.sh; do bash -n "$f"; done
echo "bash -n clean:" scripts/*.sh

if [[ $LIVE -eq 1 ]]; then
  say "6 bundle validate (hosted)"
  databricks bundle validate -t new_workspace -p "$PROFILE" > /dev/null
  echo "bundle validate: OK"
  say "7 live API (tests/live)"
  MDT_LIVE_PROFILE="$PROFILE" "${PY[@]}" python -m pytest -q -m live -o addopts="" tests/live
fi
say "all suites passed"
