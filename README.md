# MedTech Device Traceability & Quality Intelligence

An end-to-end Databricks solution for a medical-device manufacturer. It integrates **SAP ERP, Salesforce, MES,
IoT device telemetry and QMS** data into one governed lakehouse and serves it through a **Databricks App on
Lakebase** to:

- **Trace any device in real time:** serial or GS1 UDI → components and lots → plant and line → shipment → customer
  → install or implant → telemetry → complaints → recalls.
- **Detect quality issues proactively:** SPC Western Electric rules on MES process data, and complaint signal
  detection that classifies each signal as lot-related or firmware-related.
- **Predict failures:** a gradient-boosted model on telemetry and manufacturing features, tracked in MLflow,
  governed in Unity Catalog, and scored weekly.
- **Find the devices a recall must reach:** a genealogy blast radius in milliseconds, plus a check of the QMS recall
  scope against what the genealogy says.

**All data is synthetic.** Devices, plants, suppliers, customers and patients are fictional. Keys and formats follow
real SAP, Salesforce, GS1 UDI and QMS conventions.

## What's in it

| Area | Implementation |
|---|---|
| Architecture | Medallion on Delta Lake + Unity Catalog: `mdt_bronze` → `mdt_silver` → `mdt_gold`, governance in `mdt_gov`, operational store in Lakebase `mdt_ops` ([docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)) |
| Ingestion | Lakeflow Spark Declarative Pipelines with Auto Loader: 21 bronze streaming tables over CSV, NDJSON, Parquet and gzipped telemetry, with schema hints, schema evolution and rescued data. A Spark Structured Streaming job raises device-health alerts ([docs/PIPELINE.md](docs/PIPELINE.md), [docs/ML_STREAMING.md](docs/ML_STREAMING.md)) |
| Transformation | PySpark + SQL datasets in one pipeline: named expectations, a quarantine table, watermark dedup, Auto CDC SCD Type 2 customers, GS1 UDI validation, keyed tokenization of patient data |
| Data model | The serial ↔ lot ↔ genealogy closure ↔ material ↔ supplier ↔ customer (SCD2) ↔ install/implant ↔ complaint ↔ CAPA ↔ recall spine ([docs/DATA_MODEL.md](docs/DATA_MODEL.md)); a zoomable ER explorer in the app |
| Analytics | Device trace, quality KPIs (FPY, complaints per 1k, reportable, CAPA cycle time), SPC, complaint signals, vigilance timeliness, failure risk with reason codes and lead time, recall scope gap and blast radius, the `fn_recall_impact()` SQL function |
| Governance | Column masks on contact PII, a region row filter, a row-filtered PII vault, keyed patient tokens, tags and inventories, a persona grants plan, a UC audit snapshot, a GDPR erasure workflow with evidence, Part 11-style e-signatures in the app ([docs/GOVERNANCE.md](docs/GOVERNANCE.md)) |
| App | FastAPI + React (12 pages). Reads come from Lakebase, then the SQL warehouse, then a bundled snapshot, and never fail. Governed writes go to Lakebase only ([docs/API.md](docs/API.md)) |
| Delivery | One Declarative Automation Bundle on serverless: a pipeline, four jobs, an experiment, a UC model and the app. One deploy script; test suites at four levels ([docs/RUNBOOK.md](docs/RUNBOOK.md)) |

### Planted scenarios the app surfaces

| # | Scenario | Where you see it |
|---|---|---|
| S1 | Voltacell cell lot `CL-24117` → 4 battery-pack lots → 9 IP400 lots **+ 1 VT3 lot**. Recall `RCL-2026-007`'s QMS scope missed the VT3 lot (`FL-VT3-26-0018`); the genealogy finds it. Telemetry shows battery sag before failures | Recall Impact, Lot Genealogy, Device Trace, Predictive Failure |
| S2 | Seal-temperature drift on line `IE1-L2`: SPC flags it 2026-08-26, 47 days before the PP20 leak complaints signal | Quality Signals |
| S3 | CM7 firmware 3.8.0 false lead-off alarms: firmware-related, not lot-related, so the action is a software field safety notice | Quality Signals, Command Center |
| S4 | Titanium bar lot `TI-5531` accepted under a CoA concession: what-if blast radius to implanted patients (tokens only) | Recall Impact simulator |
| S5 | Data-quality traps with exact counts: bad GTIN check digits, orphan telemetry, future timestamps, sensor glitches, duplicates, `UK` → `GB` | Pipeline & Data Quality |
| S6 | GDPR erasure of an EU contact, end to end with evidence | Governance |
| S7 | A customer moves IE → NL: SCD2 history and point-in-time shipments | Data model, Device Trace |

## Quick start

```bash
# prerequisites: Databricks CLI profile, uv, Node 20+, JDK 17 for local PySpark tests (see docs/RUNBOOK.md)
scripts/deploy.sh -t new_workspace                    # everything: bundle, setup job, snapshot, app, health check
scripts/deploy.sh -t new_workspace --code-only        # app code only
scripts/deploy.sh -t new_workspace -p <profile> --var catalog=<catalog> --var warehouse_id=<id>
scripts/test_all.sh                            # offline: PySpark unit · API · vitest · hygiene · shell
scripts/test_all.sh --live                     # + bundle validate + live checks against the deployed app
scripts/run_local.sh                           # backend on :8850 (then: cd frontend && npx vite --port 5195)
```

## Repository layout

```
CONTRACT.md                 build contract: names, landing formats, columns, planted signals, API, pages
databricks.yml resources/   bundle: schemas + volumes, pipeline, 4 jobs, experiment, app
src/synthetic/              deterministic generator (calibration.py holds every constant) + telemetry simulator
src/mdt/                    shared PySpark library: UDI, genealogy closure, SPC, signals, features, DQ, tokenize, Lakebase
src/pipeline/transformations/  SDP bronze (Auto Loader) · silver (expectations, CDC, masks) · gold (MVs, incl. SQL)
src/jobs/                   job tasks: governance, generate, streaming alerts, simulator, ML train/score, Lakebase, verify, GDPR
src/sql/                    DQ + truth assertions, governance bootstrap/grants, fn_recall_impact, Lakebase DDL
app/                        Databricks App: FastAPI (mdt/core, mdt/routers), contract.json, snapshot, built SPA in static/
frontend/                   React 19 + Vite + TypeScript + Tailwind v4 tokens + framer-motion + recharts + xyflow
tests/unit tests/app tests/live   PySpark unit · API (TestClient + fakes) · live checks against the deployed app
scripts/                    deploy.sh · test_all.sh · build_frontend.sh · run_local.sh · refresh_snapshot.py
docs/                       ARCHITECTURE · DATA_MODEL · PIPELINE · ML_STREAMING · GOVERNANCE · API · RUNBOOK · PROJECT_DOCUMENTATION
```

Status, live resources and test results: [docs/PROJECT_DOCUMENTATION.md](docs/PROJECT_DOCUMENTATION.md).
