# Architecture — MedTech Device Traceability & Quality Intelligence

This solution joins **SAP ERP, Salesforce, manufacturing MES, IoT device telemetry and QMS** data on one governed
Databricks lakehouse. It answers four questions for a medical-device manufacturer:

| Question | Where it is answered |
|---|---|
| Where is this device, what is it made of, who has it, and what has happened to it? | `gold_device_trace`, `gold_lot_closure`; app **Device Trace** and **Lot Genealogy** |
| Is a quality problem forming before customers report it? | `gold_spc_points` (Western Electric rules), `gold_complaint_signals`; app **Quality Signals** |
| Which devices are likely to fail next? | `device_failure_risk` from the UC-registered model; app **Predictive Failure** and **Live Telemetry** |
| If a component lot is bad, which devices, customers, countries and patients are affected, and did the recall scope miss any? | `gold_recall_scope`, `gold_recall_affected_devices`, `fn_recall_impact`; app **Recall Impact** |

All data is synthetic (fictional devices, plants, suppliers, customers and patients). The names, keys and
behaviours follow real SAP, Salesforce, GS1 UDI and QMS conventions so the design transfers to a real estate.

Companion documents: [DATA_MODEL.md](DATA_MODEL.md) (entities and keys), [PIPELINE.md](PIPELINE.md)
(ingestion, expectations, CDC), [ML_STREAMING.md](ML_STREAMING.md) (alerts and the failure model),
[GOVERNANCE.md](GOVERNANCE.md) (HIPAA, GDPR, Part 11 and access controls), [API.md](API.md) (app endpoints),
[RUNBOOK.md](RUNBOOK.md) (deploy, operate, test).

## 1. Logical architecture

```mermaid
flowchart LR
  subgraph SOR["Systems of record (read only, never written back)"]
    SAP["SAP ERP<br/>MARA · LFA1 · KNA1 · MCH1 · LIKP/LIPS · serials"]
    SF["Salesforce<br/>Account · Contact · Asset · Case · Implant"]
    MES["MES<br/>orders · genealogy · process data · serial/UDI"]
    IOT["IoT device cloud<br/>telemetry events (6 h)"]
    QMS["QMS<br/>complaints · NCR · CAPA · recalls · supplier CoA"]
  end
  subgraph ING["Ingestion"]
    AL["Auto Loader<br/>(batch files, incremental)"]
    SS["Auto Loader streaming<br/>NDJSON gzip, schema evolution"]
  end
  subgraph LH["Lakehouse — Unity Catalog main"]
    B["mdt_bronze<br/>21 raw streaming tables<br/>+ landing / checkpoints volumes"]
    S["mdt_silver<br/>conformed entities · expectations<br/>quarantine · SCD2 · tokens + masks"]
    G["mdt_gold<br/>trace · genealogy closure · KPIs<br/>SPC · signals · recall impact"]
    ML["ML<br/>weekly features → HistGBM<br/>MLflow → UC model @champion"]
    ST["Structured Streaming<br/>alert rules · foreachBatch MERGE"]
    GOV["mdt_gov<br/>masks · row filters · tags<br/>grants plan · audit · GDPR log"]
  end
  subgraph OLTP["Lakebase Postgres (medtech-device-traceability › mdt_ops)"]
    SV["serving_* copies<br/>(point lookups in ms)"]
    WR["governed writes<br/>triage · investigations · e-signatures<br/>GDPR requests · admins · audit"]
  end
  APP["Databricks App<br/>FastAPI + React"]
  SAP & SF & MES & QMS --> AL --> B
  IOT --> SS --> B
  B --> S --> G
  G --> ML --> G
  S --> ST
  ST --> G
  ST --> SV
  G --> SV
  SV --> APP
  APP --> WR
  G -. "warehouse fallback" .-> APP
  GOV -. "policies on silver / gold" .- S
```

**Read path in the app:** Lakebase `serving_*` → SQL warehouse over gold → bundled snapshot. Every response says
which tier served it, and the UI shows that as a pill.
**Write path:** the app writes only its own Lakebase tables. Nothing goes back to SAP, Salesforce, MES or QMS.

## 2. Medallion design

| Layer | Schema | What lives there | Table types |
|---|---|---|---|
| Landing | `mdt_bronze.landing` (volume) | Files as the source exports them: `sap/…` CSV, `salesforce/…` NDJSON, `mes/…` Parquet, `iot/telemetry/` NDJSON gzip, `qms/…` CSV + NDJSON, `ref/` | UC managed volume |
| Bronze | `mdt_bronze` | One streaming table per source entity, source column names kept, plus `_ingest_file`, `_ingest_ts`, `_source_system`, `_rescued_data` | SDP streaming tables (Auto Loader) |
| Silver | `mdt_silver` | Business names, types, ISO countries, UTC times, dedup, validated UDI, SCD2 customers, tokenized PHI, masked PII, `silver_quarantine` | SDP streaming tables + Auto CDC targets |
| Gold | `mdt_gold` | App and analyst data products (see §5), plus job-written ML, alert and DQ tables | SDP materialized views + plain Delta tables |
| Governance | `mdt_gov` | Policy functions, access mapping tables, classification and policy inventories, grants plan, UC audit snapshot, GDPR evidence | UC functions + Delta tables |

Design rules:
- **Bronze is replayable.** It keeps source names and every file's lineage (`_ingest_file`). A full refresh
  rebuilds silver and gold from bronze alone.
- **Silver is the system of integration.** Keys are conformed: `serial_number`, `lot_id`, `material_id`,
  `customer_id` (SAP KUNNR), `account_id` (Salesforce), `complaint_id`, `capa_id`, `recall_id`.
- **Gold is the system of consumption.** Tables are shaped for one question each, keep the slicing dimensions
  (product, plant, line, country, region, month), and never expose arrays to apps (comma-separated strings).
- **The pipeline owns gold. Jobs write their own tables.** ML scores, alerts and DQ results are plain Delta tables
  written by jobs, because SDP materialized views are read-only to other writers.

## 3. Ingestion

| Source | Production connector | In this build | Mode |
|---|---|---|---|
| SAP ERP (MARA, LFA1, KNA1, MCH1, LIKP/LIPS, serial numbers) | SAP Business Data Cloud data products over Delta Sharing, or an ODP / SLT extractor landing to cloud storage | CSV files in `landing/sap/…`; KNA1 arrives as an initial load plus change files (`CHANGE_TYPE` I/U/D, `CHANGED_AT`) | Incremental batch (Auto Loader, triggered) |
| Salesforce (Account, Contact, Asset, Case, Implant registration) | Lakeflow Connect Salesforce connector (managed, incremental) | NDJSON in `landing/salesforce/…`, Salesforce field names (`SerialNumber`, `Device_Serial__c`, `IsDeleted`, `LastModifiedDate`) | Incremental batch |
| MES (production orders, genealogy, process measurements, serial/UDI assignment) | Lakeflow Connect database CDC connector on the MES database, or the MES vendor's export | Parquet in `landing/mes/…` | Incremental batch |
| IoT device telemetry | Kafka / Event Hubs / Kinesis read by Structured Streaming, or Zerobus Ingest writing straight to Delta | NDJSON gzip, one file per day of history plus one file per 6-hour simulator tick | Streaming (Auto Loader) |
| QMS (complaints, NCR, CAPA, recalls, supplier CoA) | QMS REST API export or a custom Python data source | CSV + NDJSON in `landing/qms/…` | Incremental batch |

Auto Loader settings used across sources: schema location per table, schema hints for typed keys and dates,
`cloudFiles.schemaEvolutionMode = addNewColumns` for telemetry (firmware 4.3.0 adds `metrics.cell_imbalance_mv`),
and `_rescued_data` kept so a malformed field is never silently dropped. Each table gets exactly-once file
processing through the Auto Loader checkpoint. Re-running the pipeline picks up only new files.

The **real-time path** is a separate Spark Structured Streaming job (`src/jobs/telemetry_alerts_stream.py`). It
reads `silver_device_telemetry` as a stream with a 12-hour watermark and evaluates per-event and 1-day-window
rules (battery sag, alarm bursts, over-temperature, occlusion). In `foreachBatch` it MERGEs alerts into Delta and
upserts them into Lakebase for the app. On serverless it runs as `availableNow`. The `stream-cycle` job chains
simulate → pipeline → alerts → Lakebase, so an incremental cycle can run every few minutes. A continuous
deployment would run the same code with a processing-time trigger on classic compute or use SDP real-time mode.

## 4. Transformation and data quality

| Concern | Implementation |
|---|---|
| Validation | Named SDP expectations per entity (`<entity>_<rule>`), for example a GTIN-14 check digit on UDI-DI, plausible telemetry ranges, event time not in the future, known serial, valid ISO country. Severity is chosen per rule: drop, warn or fail. |
| Quarantine | Rows that fail are appended to `silver_quarantine` (source table, rule, record JSON, file). `gold_dq_quarantine_summary` counts them. Nothing is dropped without a trace. |
| Deduplication | Telemetry: `dropDuplicatesWithinWatermark(messageId)`. SAP serials: key-based dedup (12 planted duplicates). |
| Conformance | ISO-3166 countries (`UK` → `GB`, case-folded), UTC timestamps, SAP technical names → business names, GS1 UDI parsed into `(01)` GTIN, `(11)` mfg date, `(17)` expiry, `(10)` lot, `(21)` serial. |
| History | KNA1 changes → Auto CDC SCD Type 2 `silver_customer` (`__START_AT` / `__END_AT`). Shipments join the customer version valid at goods issue; recall notices use the current version. |
| Privacy | Patient identifiers (MRN, initials, birth year, surgeon) never leave silver: `patient_token` is a keyed SHA-256 with a secret, birth year becomes an age band, and clear values sit only in the row-filtered `silver_pii_vault`. Contact PII carries column masks. |
| Monitoring | The pipeline event log is published to `mdt_gold.pipeline_event_log`. `verify` turns expectation metrics into `dq_expectation_results` and runs the SQL assertion suite into `dq_test_results`. |

## 5. Enterprise data model (core entities)

```mermaid
erDiagram
  SUPPLIER ||--o{ LOT : "supplies (ROH lots)"
  MATERIAL ||--o{ LOT : "is made as"
  LOT ||--o{ GENEALOGY_EDGE : "assembly consumes"
  LOT ||--o{ GENEALOGY_EDGE : "component consumed"
  LOT ||--o{ SERIAL_DEVICE : "finished lot builds"
  LOT ||--o{ NCR : "nonconformance on"
  LOT ||--o{ SUPPLIER_COA : "certificate for"
  SERIAL_DEVICE ||--o| DELIVERY_SERIAL : "shipped in"
  CUSTOMER ||--o{ DELIVERY_SERIAL : "ship-to (SCD2 version)"
  CUSTOMER ||--o| ACCOUNT : "SAP KUNNR = SF account"
  ACCOUNT ||--o{ ASSET : "installed base"
  ACCOUNT ||--o{ CONTACT : "business contacts (PII)"
  SERIAL_DEVICE ||--o| ASSET : "installed as"
  SERIAL_DEVICE ||--o| IMPLANT : "implanted as (patient token)"
  SERIAL_DEVICE ||--o{ TELEMETRY : "emits"
  SERIAL_DEVICE ||--o{ COMPLAINT : "reported on (serial)"
  LOT ||--o{ COMPLAINT : "reported on (lot only)"
  CASE ||--o| COMPLAINT : "intake becomes"
  COMPLAINT }o--o| CAPA : "investigated by"
  NCR }o--o| CAPA : "investigated by"
  CAPA ||--o{ RECALL : "may lead to"
  RECALL }o--o{ LOT : "declared scope"
```

The **traceability spine** is `serial_number → finished_lot_id → (genealogy closure) → component lots →
supplier`. `gold_lot_closure` stores every upstream/downstream pair with depth and path, including a self row per
lot. Any question of the form "everything downstream of lot X" is then one equality join, with no recursion at
query time. That is what makes recall scoping run in milliseconds from Lakebase.

## 6. Analytics

- **Device trace.** `gold_device_trace` has one row per serial with UDI, product, lot, plant, line, test result,
  firmware, component lots, suppliers, shipment, customer (point-in-time), install or implant, complaints, recalls
  and telemetry health. The app looks it up by serial, by a pasted GS1 UDI string, or by lot.
- **Quality KPIs** (`gold_quality_kpis_monthly`): first-pass yield, NCR count, complaints per 1,000 installed
  units, MDR/MIR-reportable complaints, serious-injury complaints, reports filed on time, CAPA opened/closed and
  average cycle time, open field actions. Each is sliced by month × product × plant.
- **Proactive detection.**
  - SPC: control limits from each series' first 90 days, then Western Electric rules 1–3 per line × step ×
    parameter (`gold_spc_points`).
  - Complaint signals: the expected count comes from a trailing baseline rate × installed base; the z-score and
    CUSUM give the signal flag. Lot and firmware concentration classify a signal as lot-related,
    firmware-related or diffuse (`gold_complaint_signals`).
  - Telling lot problems apart from software problems decides between a lot recall and a firmware field
    safety notice.
- **Predictive failure.** Weekly per-device features (trailing 7/28-day telemetry aggregates and slopes, alarm
  counts, device age, lot NCR and complaint history known before that week, supplier flags) feed a gradient-boosted
  classifier, with a time-based train/test split. It is tracked in MLflow, registered in Unity Catalog with alias
  `champion`, and scored in batch into `device_failure_risk` with reason codes. `ml_lead_time` measures how many days
  before the complaint a failing device was first flagged.
- **Recall impact.** `gold_recall_scope` compares the lots a QMS recall declared against the lots the genealogy
  derives from the recall's trigger component lots. It flags `MISSED_BY_QMS` and `OVER_SCOPED` lots.
  `gold_recall_affected_devices` and `gold_recall_summary` give units by lifecycle status (in DC, shipped,
  installed, implanted), customers, countries and patients (token counts only). The app's simulator answers the
  same question for any lot list, and analysts can call `mdt_gold.fn_recall_impact('LOT1,LOT2')` in SQL.

## 7. Governance (summary — details in GOVERNANCE.md)

- **Unity Catalog** holds every object: four schemas, two volumes, the pipeline's tables, functions, the model and
  the experiment. Lineage is captured automatically from pipeline and job reads and writes.
- **Classification:** column tags `classification` (pii / phi / confidential / public) and `pii_type`, and table
  tags `data_layer` and `source_system`, applied by `governance_apply`. Inventories are queryable in `mdt_gov`.
- **Fine-grained access:**
  - Column masks on contact name, email and phone.
  - A region row filter on complaints: regional teams see their region; the `mdt_global_quality` group, mapped
    principals and the app see all.
  - The PII vault is row-filtered to privacy officers.
  - Mapping tables (`region_access`, `pii_readers`) make access a governed data change rather than a code change.
- **RBAC:** seven persona groups (quality engineers, regulatory affairs, field service, data scientists, data
  engineers, privacy officers, global quality). `governance_apply` applies the grants for groups that exist and
  records every planned grant in `mdt_gov.grant_plan`.
- **HIPAA:** minimum necessary. Patient data is reduced to a keyed token, age band and sex; clear identifiers live
  only in the vault; access is audited.
- **GDPR:**
  - Lawful-basis and region tags; `gdpr_scope` on customers and countries.
  - Erasure (Art. 17) is a governed workflow. A request in Lakebase is approved in the app; a job purges the
    subject from bronze, silver and the vault, downstream streams skip change commits, and evidence goes to
    `gdpr_erasure_log`.
  - Data minimisation in gold: no direct identifiers.
- **21 CFR Part 11 / ALCOA+:**
  - Delta history and Change Data Feed on silver give an immutable change trail.
  - The app's e-signatures record signer, time, meaning and reason, enforce the two-person rule, and bind to a
    scope hash.
  - The app's audit log, and `system.access.audit` snapshotted to `mdt_gov.audit_events`, record who did what.

## 8. Deployment and operations

Everything is one **Declarative Automation Bundle** (`databricks.yml`, `resources/*.yml`) on serverless compute:

| Resource | Purpose |
|---|---|
| `mdt_*` schemas, `landing` + `checkpoints` volumes | containers |
| Pipeline `…-medallion` | SDP bronze → silver → gold, Photon, event log published to UC |
| Job `…-setup` | full build: governance bootstrap → sources → pipeline → ML ∥ streaming ∥ governance → Lakebase → verify → app grants |
| Job `…-stream-cycle` | simulate +6 h telemetry → pipeline → alerts → Lakebase (schedule every 30 min, paused by default; the app's admin button triggers it) |
| Job `…-ml-retrain` | weekly retrain + rescore (paused by default) |
| Job `…-gdpr-erasure` | one erasure request at a time (triggered by the app) |
| Experiment, UC model | MLflow tracking and the governed model registry |
| App `medtech-device-traceability` | FastAPI + React monolith, Lakebase OAuth role for its service principal, on-behalf-of-user SQL for the policy check |

`scripts/deploy.sh -t new_workspace` runs validate → frontend build → secrets → bundle deploy → setup job → snapshot
refresh → app deploy → grants → health check. `scripts/deploy.sh -t new_workspace -p <profile> --var catalog=…
--var warehouse_id=…` installs into another workspace and creates its own Lakebase project. See RUNBOOK.md.

## 9. Testing

| Level | What | Where |
|---|---|---|
| Unit (offline) | UDI parsing and check digits, genealogy closure, SPC rules, signal classification, feature leakage guards, generator invariants (exact data-quality trap counts, planted signal ids), alert rules, Lakebase type mapping | `tests/unit` (local PySpark 4.0.1) |
| API (offline) | every read endpoint with each tier down returns 200 and an envelope; write error order 400 → 503 → 403 → 409; e-signature and admin rules; UDI lookups; snapshot-tier recall simulation equals the Lakebase result | `tests/app` (FastAPI TestClient + fakes) |
| UI (offline) | every page renders with contract-shaped fixtures plus empty and error states; signature dialog validation; admin-only actions | `frontend` vitest |
| Data (live) | contract (every dataset and column exists), DQ, planted-signal truth checks, Lakebase parity; the setup job fails on any FAIL | `src/jobs/verify.py` → `mdt_gold.dq_test_results` |
| End to end (live) | deployed app health, Lakebase tier, page APIs | `tests/live`, `scripts/deploy.sh` step 9 |

## 10. From demo to production

| Demo choice | Production change |
|---|---|
| Files in a volume stand in for connectors | Lakeflow Connect (Salesforce, database CDC), SAP BDC Delta Sharing, Kafka / Event Hubs / Zerobus for telemetry |
| Lakebase serving tables loaded by a job (COPY + swap) | Lakebase synced tables from the gold Delta tables (continuous or triggered) |
| `availableNow` streaming cycles | Continuous streaming or SDP real-time mode for sub-minute alerting |
| Persona groups may not exist in a demo workspace (grants recorded as skipped) | SCIM-provisioned groups from the IdP; the same grant plan applies them |
| One workspace | dev / test / prod targets with separate catalogs, CI (`bundle validate`, unit tests) on every PR, deploy on merge |
| Synthetic data | Validated system (IQ/OQ/PQ) under the manufacturer's QMS; change control on pipeline code and model versions |
