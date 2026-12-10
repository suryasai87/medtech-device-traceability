#!/usr/bin/env bash
# Run the app backend locally against the workspace through a Databricks CLI profile (owner: BACKEND).
# The profile is used only here — on Databricks Apps the runtime injects the app service principal.
#
#   scripts/run_local.sh                         # profile DEFAULT, target hosted, http://localhost:8850
#   MDT_TIERS=snapshot scripts/run_local.sh      # force the bundled snapshot tier (or warehouse,snapshot …)
#   MDT_PROFILE=other MDT_PORT=8851 scripts/run_local.sh
#   MDT_BUNDLE_TARGET=new_workspace scripts/run_local.sh
#
# Ids (jobs, pipeline, experiment) and variables (catalog, warehouse, Lakebase project/schema, secret scope) are read
# from `databricks bundle summary` of the deployed target; any MDT_* already set in the environment wins. The local
# identity is the profile's user (also the bootstrap admin); the e-signature key is read from the bundle's secret
# scope when the profile may read it (never printed). Then `cd frontend && npx vite --port 5195` proxies /api here.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export MDT_PROFILE="${MDT_PROFILE:-DEFAULT}"
export MDT_PORT="${MDT_PORT:-8850}"
TARGET="${MDT_BUNDLE_TARGET:-hosted}"
INDEX_URL="${UV_INDEX_URL:-${PIP_INDEX_URL:-https://pypi.org/simple/}}"

summary="$(cd "$ROOT" && databricks bundle summary -t "$TARGET" -p "$MDT_PROFILE" -o json 2>/dev/null || true)"
if [[ -n "$summary" ]]; then
  eval "$(SUMMARY="$summary" python3 - <<'PY'
import json, os, shlex
d = json.loads(os.environ["SUMMARY"])
var = {k: (v.get("value") if isinstance(v, dict) else v) for k, v in (d.get("variables") or {}).items()}
res = d.get("resources") or {}
rid = lambda kind, key: ((res.get(kind) or {}).get(key) or {}).get("id")
out = {
    "MDT_CATALOG": var.get("catalog"), "MDT_SCHEMA_PREFIX": var.get("schema_prefix"),
    "MDT_WAREHOUSE_ID": var.get("warehouse_id"), "MDT_APP_NAME": var.get("app_name"),
    "MDT_LAKEBASE_PROJECT": var.get("lakebase_project"), "MDT_LAKEBASE_SCHEMA": var.get("lakebase_schema"),
    "MDT_LAKEBASE_ENDPOINT": f"projects/{var['lakebase_project']}/branches/production/endpoints/primary"
    if var.get("lakebase_project") else None,
    "MDT_PIPELINE_ID": rid("pipelines", "medallion"), "MDT_SETUP_JOB_ID": rid("jobs", "setup"),
    "MDT_STREAM_JOB_ID": rid("jobs", "stream_cycle"), "MDT_RETRAIN_JOB_ID": rid("jobs", "ml_retrain"),
    "MDT_GDPR_JOB_ID": rid("jobs", "gdpr_erasure"), "MDT_EXPERIMENT_ID": rid("experiments", "failure_model"),
    "BUNDLE_SECRET_SCOPE": var.get("secret_scope"),
}
for k, v in out.items():
    if v:
        print(f': "${{{k}:={shlex.quote(str(v))}}}"; export {k}')
PY
)"
else
  echo "run_local: no bundle summary for target $TARGET (not deployed?) — using MDT_* from the environment only" >&2
fi
export MDT_LAKEBASE_DATABASE="${MDT_LAKEBASE_DATABASE:-databricks_postgres}"

if [[ -z "${MDT_LOCAL_USER:-}" ]]; then
  MDT_LOCAL_USER="$(databricks current-user me -p "$MDT_PROFILE" -o json 2>/dev/null \
    | python3 -c 'import json,sys; print(json.load(sys.stdin).get("userName",""))' 2>/dev/null || true)"
fi
if [[ -n "${MDT_LOCAL_USER:-}" ]]; then
  export MDT_LOCAL_USER
  export MDT_PLATFORM_ADMINS="${MDT_PLATFORM_ADMINS:-$MDT_LOCAL_USER}"
fi

if [[ -z "${MDT_ACTION_SIGNING_KEY:-}" && -n "${BUNDLE_SECRET_SCOPE:-}" ]]; then
  key="$(databricks secrets get-secret "$BUNDLE_SECRET_SCOPE" action-signing-key -p "$MDT_PROFILE" -o json 2>/dev/null \
    | python3 -c 'import base64,json,sys; print(base64.b64decode(json.load(sys.stdin)["value"]).decode())' 2>/dev/null || true)"
  if [[ -n "$key" ]]; then export MDT_ACTION_SIGNING_KEY="$key"; else
    echo "run_local: signing key not readable from scope $BUNDLE_SECRET_SCOPE — e-signatures answer 503 locally" >&2; fi
fi

echo "medtech-device-traceability backend → http://localhost:${MDT_PORT}  (profile ${MDT_PROFILE}, target ${TARGET}, user ${MDT_LOCAL_USER:-unknown}, tiers ${MDT_TIERS:-lakebase,warehouse,snapshot})"
cd "$ROOT/app"
exec uv run --no-project --python 3.11 --index-url "$INDEX_URL" --with-requirements "$ROOT/app/requirements.txt" \
  python "$ROOT/app/app.py"
