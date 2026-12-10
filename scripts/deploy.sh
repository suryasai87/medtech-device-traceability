#!/usr/bin/env bash
# Deploy the medtech-device-traceability bundle end to end.
#
#   scripts/deploy.sh -t new_workspace -p <PROFILE> --var catalog=<c> --var warehouse_id=<id>
#
#   -t|--target T      bundle target (new_workspace)  -p|--profile P   CLI profile (DEFAULT)
#   --app-profile P    profile for the app health check (an OAuth profile: app URLs reject PATs; default = --profile)
#   --var k=v          bundle variable override (repeatable)
#   --skip-frontend    do not build the SPA (ships the committed app/static)
#   --skip-setup       do not run the setup job (data, pipeline, ML, streaming, governance, Lakebase, verify, grants)
#   --skip-snapshot    do not refresh the app's bundled snapshot from Unity Catalog after the setup job
#   --skip-app         do not deploy code to / start the app (bundle deploy still creates the app resource)
#   --code-only        --skip-setup --skip-snapshot: frontend build + bundle deploy + app redeploy + health
#   --force-lock       take over a stale deployment lock (only after confirming nothing else is deploying)
#
# Steps: validate → frontend build → secrets (scope + pii-token-key + action-signing-key, created only when missing,
# never printed) → bundle deploy → setup job (run-now + idempotency token + poll; refuses to start while a run is
# active) → snapshot refresh from UC + bundle deploy (syncs app/mdt/data/snapshot) → bundle run <app> (deploy + start)
# → grant_app when the app was created without a setup run → app RUNNING + GET / and /api/health = 200 (bearer token
# from `databricks auth token`) with the Lakebase tier up.
#
# Clean-up (only what this bundle created): databricks bundle destroy -t <target> (drops the mdt_* schemas, jobs,
# pipeline, app, experiment); Lakebase: DROP SCHEMA mdt_ops CASCADE in the project's databricks_postgres database;
# the secret scope medtech-device-traceability; the UC model mdt_gold.device_failure_model goes with mdt_gold.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

TARGET=new_workspace
PROFILE="${DATABRICKS_PROFILE:-DEFAULT}"
APP_PROFILE=""
SKIP_FE=0; SKIP_SETUP=0; SKIP_SNAPSHOT=0; SKIP_APP=0; CODE_ONLY=0
VARS=(); LOCK=()
usage() { sed -n '2,27p' "$0" | sed -E 's/^# ?//'; }
while [[ $# -gt 0 ]]; do
  case "$1" in
    -t|--target) TARGET="$2"; shift 2 ;;
    -p|--profile) PROFILE="$2"; shift 2 ;;
    --app-profile) APP_PROFILE="$2"; shift 2 ;;
    --var) VARS+=(--var "$2"); shift 2 ;;
    --skip-frontend) SKIP_FE=1; shift ;;
    --skip-setup) SKIP_SETUP=1; shift ;;
    --skip-snapshot) SKIP_SNAPSHOT=1; shift ;;
    --skip-app) SKIP_APP=1; shift ;;
    --code-only) CODE_ONLY=1; SKIP_SETUP=1; SKIP_SNAPSHOT=1; shift ;;
    --force-lock) LOCK=(--force-lock); shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "unknown argument: $1 (see --help)" >&2; exit 2 ;;
  esac
done

B=(-t "$TARGET" -p "$PROFILE" ${VARS[@]+"${VARS[@]}"})
APP_PROFILE="${APP_PROFILE:-$PROFILE}"
INDEX="${PIP_INDEX_URL:-https://pypi.org/simple/}"
say() { printf '\n\033[1;36m== %s\033[0m\n' "$*"; }
die() { printf '\033[1;31m!! %s\033[0m\n' "$*" >&2; exit 1; }
jget() { python3 -c 'import json,sys
d=json.loads(sys.argv[1])
for k in sys.argv[2].split("."):
    d=(d or {}).get(k) if isinstance(d, dict) else None
print("" if d is None else d)' "$1" "$2"; }

# ── 1. validate ──────────────────────────────────────────────────────────────────────────────────────────────────────
say "1/9 validate ($TARGET, profile $PROFILE)"
VALID="$(databricks bundle validate "${B[@]}" -o json)"
APP_KEY="$(python3 -c 'import json,sys; a=json.loads(sys.argv[1]).get("resources",{}).get("apps",{}); print(next(iter(a), ""))' "$VALID")"
APP_NAME=""
SCOPE="$(jget "$VALID" "variables.secret_scope.value")"
CATALOG="$(jget "$VALID" "variables.catalog.value")"
PREFIX="$(jget "$VALID" "variables.schema_prefix.value")"
WAREHOUSE="$(jget "$VALID" "variables.warehouse_id.value")"
if [[ -n "$APP_KEY" ]]; then
  APP_NAME="$(jget "$VALID" "resources.apps.$APP_KEY.name")"
  echo "app $APP_NAME (resource $APP_KEY) · catalog $CATALOG · schemas ${PREFIX}{bronze,silver,gold,gov} · secret scope $SCOPE"
else
  echo "target $TARGET has no app (data, jobs and pipeline only)"
fi

# ── 2. frontend ──────────────────────────────────────────────────────────────────────────────────────────────────────
if [[ -n "$APP_KEY" && $SKIP_FE -eq 0 ]]; then
  say "2/9 frontend build"
  scripts/build_frontend.sh
fi
if [[ -n "$APP_KEY" && ! -f app/static/index.html ]]; then
  echo "note: app/static/index.html is missing — the app will serve the API only until the SPA is built"
fi

# ── 3. secrets ───────────────────────────────────────────────────────────────────────────────────────────────────────
say "3/9 secret scope $SCOPE (pii-token-key, action-signing-key)"
if ! databricks secrets list-scopes -p "$PROFILE" -o json | python3 -c 'import json,sys; sys.exit(0 if any(s.get("name")==sys.argv[1] for s in json.load(sys.stdin) or []) else 1)' "$SCOPE"; then
  databricks secrets create-scope "$SCOPE" -p "$PROFILE"
  echo "created secret scope $SCOPE"
fi
for KEY in pii-token-key action-signing-key; do
  if databricks secrets list-secrets "$SCOPE" -p "$PROFILE" -o json | python3 -c 'import json,sys; sys.exit(0 if any(s.get("key")==sys.argv[1] for s in json.load(sys.stdin) or []) else 1)' "$KEY"; then
    echo "$KEY present (unchanged)"
  else
    python3 -c 'import secrets,sys; sys.stdout.write(secrets.token_hex(32))' \
      | databricks secrets put-secret "$SCOPE" "$KEY" -p "$PROFILE"
    echo "created a random 64-hex $KEY (not shown)"
  fi
done

# ── 4. bundle deploy ─────────────────────────────────────────────────────────────────────────────────────────────────
APP_EXISTED=0
if [[ -n "$APP_NAME" ]] && databricks apps get "$APP_NAME" -p "$PROFILE" -o json >/dev/null 2>&1; then APP_EXISTED=1; fi
say "4/9 bundle deploy"
databricks bundle deploy "${B[@]}" ${LOCK[@]+"${LOCK[@]}"}
SUMMARY="$(databricks bundle summary "${B[@]}" -o json)"
SETUP_JOB="$(jget "$SUMMARY" "resources.jobs.setup.id")"
[[ -n "$SETUP_JOB" ]] || die "setup job id not found in the bundle summary"
echo "setup job $SETUP_JOB · stream-cycle $(jget "$SUMMARY" "resources.jobs.stream_cycle.id") · ml-retrain $(jget "$SUMMARY" "resources.jobs.ml_retrain.id") · gdpr-erasure $(jget "$SUMMARY" "resources.jobs.gdpr_erasure.id") · pipeline $(jget "$SUMMARY" "resources.pipelines.medallion.id")"

run_job() {  # $1 = label, $2 = extra JSON fields for run-now ("" or ', "only": [...]')
  local label="$1" extra="$2" active run
  active="$(databricks jobs list-runs --job-id "$SETUP_JOB" --active-only -p "$PROFILE" -o json \
    | python3 -c 'import json,sys; r=json.load(sys.stdin) or []; r=r.get("runs",r) if isinstance(r,dict) else r; print(" ".join(str(x.get("run_id")) for x in r or []))')"
  [[ -z "$active" ]] || die "setup job $SETUP_JOB already has an active run ($active) — wait for it or cancel it first"
  run="$(databricks jobs run-now --no-wait -p "$PROFILE" -o json \
      --json "{\"job_id\": $SETUP_JOB, \"idempotency_token\": \"mdt-$label-$SETUP_JOB-$(date +%s)\"$extra}" \
    | python3 -c 'import json,sys; print(json.load(sys.stdin)["run_id"])')"
  echo "run $run ($label)"
  python3 - "$PROFILE" "$run" <<'PY'
import json, subprocess, sys, time
profile, run_id = sys.argv[1], sys.argv[2]
seen, errors = {}, 0
while True:
    res = subprocess.run(["databricks", "jobs", "get-run", run_id, "-p", profile, "-o", "json"],
                         capture_output=True, text=True)
    if res.returncode != 0:          # transient CLI / network / token refresh: the run continues server-side
        errors += 1
        if errors > 20:
            sys.exit(f"cannot read run {run_id}: {res.stderr[-300:]}")
        time.sleep(15)
        continue
    errors = 0
    r = json.loads(res.stdout)
    for t in sorted(r.get("tasks", []), key=lambda t: t.get("start_time") or 0):
        st = t.get("state", {})
        s = f"{st.get('life_cycle_state', '')} {st.get('result_state') or ''}".strip()
        if seen.get(t["task_key"]) != s:
            seen[t["task_key"]] = s
            print(f"    {t['task_key']:<24} {s}", flush=True)
    life = r.get("state", {}).get("life_cycle_state")
    if life in ("TERMINATED", "INTERNAL_ERROR", "SKIPPED"):
        result = r["state"].get("result_state")
        print(f"    run {result}: {r.get('run_page_url')}", flush=True)
        sys.exit(0 if result == "SUCCESS" else 1)
    time.sleep(15)
PY
}

# ── 5. setup job ─────────────────────────────────────────────────────────────────────────────────────────────────────
SETUP_RAN=0
if [[ $SKIP_SETUP -eq 0 ]]; then
  say "5/9 setup job (governance → sources → medallion → ML ∥ streaming ∥ governance → Lakebase → verify → grants)"
  run_job setup "" || die "setup job failed — open the run page above; verify results are in ${CATALOG}.${PREFIX}gold.dq_test_results"
  SETUP_RAN=1
fi

# ── 6. snapshot (the app's last-resort tier) ─────────────────────────────────────────────────────────────────────────
if [[ -n "$APP_KEY" && $SKIP_SNAPSHOT -eq 0 && $SETUP_RAN -eq 1 ]]; then
  say "6/9 refresh app/mdt/data/snapshot from Unity Catalog + bundle deploy"
  uv run -q --no-project --python 3.11 --index-url "$INDEX" --with databricks-sdk==0.173.0 \
    python scripts/refresh_snapshot.py --profile "$PROFILE" --catalog "$CATALOG" --schema-prefix "$PREFIX" \
      --warehouse-id "$WAREHOUSE"
  databricks bundle deploy "${B[@]}"
fi

# ── 7. app deploy + start ────────────────────────────────────────────────────────────────────────────────────────────
if [[ -n "$APP_KEY" && $SKIP_APP -eq 0 ]]; then
  say "7/9 app $APP_NAME: deploy code + start"
  databricks bundle run "$APP_KEY" "${B[@]}"
  state=""
  for _ in $(seq 1 60); do
    state="$(databricks apps get "$APP_NAME" -p "$PROFILE" -o json | python3 -c 'import json,sys
a=json.load(sys.stdin)
print((a.get("app_status") or {}).get("state",""), (a.get("compute_status") or {}).get("state",""),
      ((a.get("active_deployment") or {}).get("status") or {}).get("state",""), "pending" if a.get("pending_deployment") else "settled")')"
    [[ "$state" == "RUNNING ACTIVE SUCCEEDED settled" ]] && break
    sleep 10
  done
  echo "app state: $state"
  [[ "$state" == "RUNNING ACTIVE SUCCEEDED settled" ]] || die "app did not reach RUNNING — databricks apps logs $APP_NAME -p $PROFILE"
fi

# ── 8. grants for a newly created app ────────────────────────────────────────────────────────────────────────────────
# bundle deploy creates the app (and its service principal) before the setup job runs, so a setup run in this deploy
# already granted it; only an app created without a setup run needs the grant_app task on its own.
if [[ -n "$APP_KEY" && $CODE_ONLY -eq 0 && $APP_EXISTED -eq 0 && $SETUP_RAN -eq 0 ]]; then
  say "8/9 grant_app for the new app's service principal"
  run_job grants ', "only": ["grant_app"]' || die "grant_app failed"
fi

# ── 9. verify the app ────────────────────────────────────────────────────────────────────────────────────────────────
if [[ -n "$APP_KEY" && $SKIP_APP -eq 0 ]]; then
  say "9/9 verify $APP_NAME"
  URL="$(databricks apps get "$APP_NAME" -p "$PROFILE" -o json | python3 -c 'import json,sys; print(json.load(sys.stdin)["url"])')"
  TOKEN="$(databricks auth token -p "$APP_PROFILE" -o json | python3 -c 'import json,sys; print(json.load(sys.stdin)["access_token"])')"
  root_code=000; health_code=000; HEALTH=/tmp/mdt-health.json
  for _ in $(seq 1 18); do
    root_code="$(curl -s -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $TOKEN" "$URL/")"
    health_code="$(curl -s -o "$HEALTH" -w '%{http_code}' -H "Authorization: Bearer $TOKEN" "$URL/api/health")"
    [[ "$root_code" == 200 && "$health_code" == 200 ]] && break
    sleep 10
  done
  echo "GET / → $root_code · GET /api/health → $health_code"
  if [[ "$health_code" == 200 ]]; then
    python3 - "$HEALTH" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
d = d.get("data", d)
print("  status", d.get("status"), "· version", d.get("version"))
for k, v in (d.get("tiers") or {}).items():
    print(f"  tier {k}: ok={v.get('ok')} {v.get('reason') or ''}")
PY
  fi
  [[ "$root_code" == 200 && "$health_code" == 200 ]] || die "app health check failed — databricks apps logs $APP_NAME -p $PROFILE"
  echo "live: $URL"
fi
say "done ($TARGET)"
