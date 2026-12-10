# Runbook — deploy, operate, test

## Prerequisites

- Databricks CLI ≥ 0.250 (tested with v1.20.0) and a profile for the target workspace (`DEFAULT` = <your-workspace>).
- `uv` for Python tooling (set `UV_INDEX_URL` if your network needs a private PyPI mirror).
- Node 20+ (`frontend/.npmrc` points at the public npm registry).
- JDK 17 for local PySpark tests (`brew install openjdk@17`; `export JAVA_HOME=/opt/homebrew/opt/openjdk@17`).
- Workspace: serverless jobs + pipelines, a SQL warehouse, a Lakebase autoscale project, a UC catalog you can
  create schemas in.

## Deploy

```bash
scripts/deploy.sh -t new_workspace                 # full: bundle + setup job (~20–30 min) + snapshot + app
scripts/deploy.sh -t new_workspace --code-only     # app code only (frontend build + bundle deploy + app redeploy)
scripts/deploy.sh -t new_workspace --skip-frontend # ship the committed app/static
scripts/deploy.sh -t new_workspace -p <profile> --var catalog=<catalog> --var warehouse_id=<warehouse id>
```

Order matters and the script enforces it:
1. Create secrets (`pii-token-key` before the pipeline tokenizes, `action-signing-key` before the app resource
   binds it).
2. Bundle deploy. This creates the schemas, volumes, pipeline, jobs, experiment and the app with its service
   principal.
3. Setup job: `governance_bootstrap` must run before the pipeline, because the masks and row filters reference
   its functions.
4. Refresh the snapshot, then deploy the bundle again so the app ships the snapshot.
5. Deploy the app, then run `grant_app` if the app is new.

## Operate

| Task | Command |
|---|---|
| Advance telemetry by 6 hours (also the app's Admin/Telemetry button) | `databricks bundle run stream_cycle -t new_workspace -p <profile>` |
| Turn on near-real-time cycles | unpause the `…-stream-cycle` schedule (every 30 min) in the Jobs UI |
| Retrain + rescore the failure model | `databricks bundle run ml_retrain -t new_workspace -p <profile>` |
| Apply a GDPR erasure request | approve it in the app (Governance → GDPR requests → Apply), or `databricks bundle run gdpr_erasure -t new_workspace -p <profile> --params request_id=<uuid>` |
| Rebuild everything from scratch | `scripts/deploy.sh -t new_workspace --skip-frontend` (setup regenerates sources, full-refreshes the pipeline) |
| Re-run only some setup tasks | `databricks bundle run setup -t new_workspace -p <profile> --only verify,grant_app` |
| App logs | `databricks apps logs medtech-device-traceability -p DEFAULT` |
| Reset demo writes (triage, investigations, signatures, GDPR requests) | app Admin → Reset demo state (reason required, audited) |

Do not full-refresh the pipeline casually. It reprocesses every source file and resets streaming state. It is safe
here because sources are regenerated deterministically, but in production it means re-ingesting history.

## Demo flow (≈ 15 minutes)

1. **How It Works.** Five systems of record → Auto Loader → bronze/silver/gold → ML + streaming → Lakebase → app.
   "Where it runs" links to the live pipeline, jobs, schemas and Lakebase.
2. **Command Center.** The battery-shutdown signal on IP400, the open recall `RCL-2026-007`, the firmware signal
   on CM7.
3. **Device Trace.** Paste a GS1 UDI of an affected IP400. The timeline shows mfg → ship → install → battery-sag
   alerts → complaint → recall. The lookup takes milliseconds from Lakebase. Component genealogy shows cell lot
   `CL-24117` from Voltacell.
4. **Lot Genealogy.** Start at `CL-24117` and go downstream: 4 battery-pack lots → 9 IP400 lots **and one VT3
   lot**.
5. **Recall Impact.**
   - `RCL-2026-007` shows the scope gap: the QMS scope missed `FL-VT3-26-0018`.
   - The simulator takes `TI-5531` (the titanium what-if) and returns implanted patients (tokens only), hospitals
     and countries in milliseconds.
   - Open an investigation and sign it (two-person rule).
6. **Quality Signals.** The SPC chart for `IE1-L2 seal_temp_c` shows SPC flagged the drift weeks before the PP20
   leak complaints. The CM7 signal is firmware-related, not lot-related.
7. **Predictive Failure.** Show the model card, top drivers, and how many days before the complaint the model
   flagged failing devices.
8. **Live Telemetry.** Advance telemetry by 6 hours. New alerts arrive through Structured Streaming and Lakebase.
   Triage one.
9. **Pipeline & DQ.** Expectations, the quarantine (bad UDI check digits, orphan telemetry, future timestamps) and
   the verify suite.
10. **Governance.**
    - Live policy check: you versus the app. Masked contacts.
    - Lineage for `gold_device_trace`, the audit trail, the HIPAA/GDPR/Part 11 controls.
    - A GDPR erasure end to end.
11. **Data Model.** Zoom from architecture to columns and export an SVG.

## Test

```bash
scripts/test_all.sh            # offline: unit (PySpark) · app API · vitest · hygiene · shell syntax
scripts/test_all.sh --live     # + bundle validate + live API checks against the deployed app
```

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| App RUNNING but 502 | App not binding `$DATABRICKS_APP_PORT` (app.py reads it) |
| Source pill amber "Synthetic snapshot" | Lakebase and the warehouse are both unreachable for the app SP. Check `GET /api/health` reasons; re-run `--only grant_app` |
| Lakebase "password authentication failed" for the app | App SP lacks its `LAKEBASE_OAUTH_V1` role. `grant_app` creates it; a plain SQL `CREATE ROLE` cannot log in |
| Pipeline `STATE_STORE_KEY_SCHEMA_NOT_COMPATIBLE` | A dedup / stateful key changed. Refresh only that flow with `full_refresh_selection` |
| `fs cp` into the volume fails "no such directory" | Run `databricks fs mkdir dbfs:/Volumes/...` first |
| A job's app-SP permission disappeared after a deploy | Job ACLs are bundle-managed. Keep the SP in `databricks.yml` job `permissions` |
