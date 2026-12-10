# Project documentation — MedTech Device Traceability & Quality Intelligence

Status, live resources, how each requirement is met, test evidence, and what integration found and fixed.
Design: [ARCHITECTURE.md](ARCHITECTURE.md). Operations: [RUNBOOK.md](RUNBOOK.md). Build contract: [../CONTRACT.md](../CONTRACT.md).

## Status

Verified end to end on a Databricks workspace with `scripts/deploy.sh`: the setup job (12 tasks) succeeds, the verify
suite passes every check (contract · DQ · governance · Lakebase parity · planted-scenario truth), the app reaches RUNNING
with all three read tiers healthy, the live API suite passes and a browser pass over all 12 pages is clean. Check your
own install with `scripts/test_all.sh --live` and the latest run of `<catalog>.mdt_gold.dq_test_results`.

| Resource | Name |
|---|---|
| App | `medtech-device-traceability` (`databricks apps get medtech-device-traceability`) |
| Pipeline | `medtech-device-traceability-medallion` (serverless, Photon, event log → `mdt_gold.pipeline_event_log`) |
| Jobs | `…-setup` · `…-stream-cycle` (30 min schedule, paused) · `…-ml-retrain` (weekly, paused) · `…-gdpr-erasure` |
| Unity Catalog | `<catalog>.mdt_bronze` (+ volumes `landing`, `checkpoints`) · `mdt_silver` · `mdt_gold` · `mdt_gov` |
| Model | `<catalog>.mdt_gold.device_failure_model` alias `champion`; experiment `…/.bundle/medtech_device_traceability/<target>/device-failure-model` |
| Lakebase | project `medtech-device-traceability` › branch `production` › `databricks_postgres.mdt_ops` |
| Secret scope | `medtech-device-traceability` (`pii-token-key`, `action-signing-key`; created by `scripts/deploy.sh`, never printed) |

## Requirement coverage

| Requirement | Delivered | Evidence |
|---|---|---|
| Medallion architecture on Delta + UC | 4 schemas, 2 volumes, 21 bronze streaming tables, silver entities, 35 contract datasets (pipeline MVs + job-written tables) | `verify` CONTRACT 35/35; `dq_table_inventory` (85 tables) |
| Batch + streaming ingestion (Auto Loader, Structured Streaming) | Auto Loader over CSV / NDJSON / Parquet / NDJSON-gzip with hints, schema evolution and rescued data; the Structured Streaming alerts job with watermark, windows and `foreachBatch` MERGE + Lakebase upsert | `stream_progress`; stream-cycle runs; `tests/unit/test_adv_stream.py` |
| PySpark + SQL transformations with DQ | PySpark silver/gold, plus the SQL dataset `gold_vigilance_timeliness` with SQL expectations; named expectations, `silver_quarantine`, dedup, SCD2, UDI validation | `dq_expectation_results`; DQ 71/71; S5 exact quarantine counts; SQL dataset ties out (163 reportable = `gold_complaints`) |
| Enterprise data model (serial ↔ lot ↔ customer ↔ complaint ↔ recall) | `gold_device_trace`, `gold_lot_closure`, genealogy edges, SCD2 customers, complaints ↔ CAPA ↔ recall, 26 declared relationships | [DATA_MODEL.md](DATA_MODEL.md); ER explorer in the app (`/data-model`) |
| Predictive failure detection | Weekly features → HistGradientBoosting, MLflow, UC alias `champion`, batch scoring with reason codes, lead time | Test ROC-AUC 0.924, PR-AUC 0.696, precision@k 90 %; median lead 24 days; 94 % of failed S1 units flagged HIGH ≥ 7 days ahead |
| Quality KPIs | FPY, NCRs, complaints per 1k installed, reportable complaints, reports on time, CAPA cycle time, open field actions, vigilance timeliness | `gold_quality_kpis_monthly`, `gold_vigilance_timeliness`; Command Center |
| Proactive detection | SPC Western Electric rules; complaint signals with z-score, CUSUM and lot/firmware concentration | S2: SPC 2026-08-26, 47 days before the complaint signal; S3: firmware-related |
| Recall impact analysis | Genealogy blast radius (Lakebase SQL), QMS scope gap, units by status / country / customer, patients by token, `fn_recall_impact()` | S1: `FL-VT3-26-0018` missed by the QMS scope; 1,801 units built from `CL-24117` (1,774 needing action + 27 scrapped at final test) |
| Sample data | Deterministic generator (seed 20261209): ≈ 53k serials, 2.7M telemetry readings, SAP / Salesforce / MES / QMS extracts with planted scenarios S1–S7 | TRUTH 35/35 |
| Workflows, tests, deployment | Bundle with a pipeline + 4 jobs + experiment + app; `scripts/deploy.sh`; offline + live test suites | Tables below |

## Test results

| Suite | Command | Result |
|---|---|---|
| Data + library unit (local PySpark 4.0.1, JDK 17) | `scripts/test_all.sh` step 1 | 86 passed |
| App API (FastAPI TestClient + fakes; every tier mode) | step 2 | 381 passed |
| Frontend (vitest: every page, empty/error states, dialogs) | step 3 | 151 passed (18 files) |
| Hygiene (no TODO/stubs, no hard-coded emails/hosts/ids) + shell syntax | steps 4–5 | clean |
| Live app API | `scripts/test_all.sh --live` → `tests/live` | 18 passed |
| Browser pass (installed Chrome, bearer token) | `scripts/capture_screenshots.py` | 12 pages render with a data source and no console errors; screenshots in `docs/screenshots/` |

## Found and fixed during integration

| Found by | Problem | Fix |
|---|---|---|
| Browser pass | Governance page loaded lineage before a table was chosen; the API answered 400 and the console logged an error | `/api/governance/lineage` defaults to `gold_device_trace`; regression test added |
| Spot check of KPIs | "High-risk devices" counted 150 devices that had already failed, overstating the at-risk fleet | KPI and `/api/predictive/devices` count only devices not yet failed (`include_failed=true` for all); tests updated |
| Screenshot review | Complaint-signal tables led with one-week blips on tiny expected counts | Sorted by active, then signalling weeks, then CUSUM: IP400, CM7 firmware and PP20 leak lead |
| Screenshot review | First-pass-yield axis labelled its top tick "1%" (a heuristic read 1.01 as a percent) | Axis clamped to 100 % and formatted as a fraction |
| Screenshot review | Recall shows 1,774 affected units, simulator 1,801 for the same lot, unexplained | Simulator tile says "incl. 27 scrapped at final test (no field action)"; test added |
| Screenshot review | Telemetry "latency" of 1,969 min after a full rebuild (the simulated clock stops at the data's as-of date) | `simulate_tick` catches up all elapsed 6-hour windows (≤ 8 per run); the tile is labelled "Event-time lag" with the reason |
| Screenshot review | Chart subtitles stated planted stories as fact ("IP400 rises from September 2026") | Neutral subtitles; the stories come from the data |
| Live tests | Test built a UDI without the `(01)` GTIN | Test builds the full GS1 string a scanner yields |
| Track review | The brief asks for SQL pipelines; transformations were PySpark only | `gold_vigilance_timeliness.sql` (SQL materialized view with SQL expectations) in the same pipeline |
| DATA-CORE | `sync.exclude: tests/**` silently dropped `src/sql/tests` from the bundle | Exclude narrowed to `tests/{unit,app,live,ui}/**` |
| DATA-CORE | 5,994 monitored devices instead of 6,000 (failures before first telemetry) | Generator fixed; `dq.monitored_fleet` check |
| DATA-ADV | The shared account restricts governed tag values (`classification=phi` rejected) | Maps to the allowed vocabulary and writes the exact value under `mdt_<key>` |

## Demo vs production (labelled in the app and docs)

- Landing files in a volume stand in for Lakeflow Connect / SAP BDC / Kafka connectors.
- Lakebase `serving_*` tables are loaded by a job (COPY + swap); production would use synced tables.
- Persona groups don't exist in this workspace, so all 53 planned grants are recorded as `SKIPPED_NO_GROUP`.
  Access is enforced through the mapping tables (`region_access`, `pii_readers`) and the app.
- The two-person rule can be waived by an app admin in the demo (`WAIVED_DEMO`, audited).
