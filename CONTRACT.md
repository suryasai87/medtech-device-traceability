# CONTRACT — MedTech Device Traceability & Quality Intelligence (synthetic)

Single source of truth for every build track. If code and this file disagree, this file wins until the **lead**
changes it. Tracks report proposed changes in their final report; they never silently diverge.

## 0. What we are building

A production-grade, **100 % synthetic** Databricks solution for a medical-device manufacturer that integrates
**SAP ERP, Salesforce, manufacturing MES, IoT device telemetry and QMS** data to:

1. trace any device in real time (serial / UDI → components → lots → plant → shipment → customer → install /
   implant → telemetry → complaints → recalls),
2. detect quality issues proactively (SPC on MES process data, complaint signal detection),
3. predict device failures (ML on telemetry + manufacturing features, MLflow + Unity Catalog),
4. identify devices requiring recall across global markets (genealogy blast radius, QMS scope gap).

Delivery: a **Declarative Automation Bundle** (Lakeflow SDP medallion with Auto Loader, a Structured Streaming
alerts job, ML jobs, governance jobs) + a **Databricks App** (FastAPI + React monolith) backed by **Lakebase**
(serving copies + the app's governed writes), deployed on <your-workspace>.

Hard rules (every track):
1. **Synthetic only.** Fictional devices, plants, suppliers, customers, people, patients. No real company names,
   no customer content. Every page carries a "Synthetic data" badge.
2. **Never-crash.** Reads: Lakebase `serving_*` → SQL warehouse gold → bundled snapshot
   (`app/mdt/data/snapshot/`). Every read response carries `source`; the navbar pill shows the page's lowest tier
   (amber "Synthetic snapshot" when degraded). **Read endpoints NEVER 500.** Writes fail loudly in order
   400 → 503 (store down) → 403 → 409.
3. **One computation path per number.** Gold logic lives in the SDP pipeline (or the named job for job-written
   tables). The snapshot is a copy pulled from UC, never re-derived.
4. **No hard-coded emails / hosts / workspace ids** in shipped code (a test greps for `suryasai`,
   `cloud.databricks.com`, `<workspace-id>`).
5. **NO stubs, mock-only code paths, TODOs, placeholder SQL, or fake "done" reports.** Unfinished = say so.
6. Facts vs hypotheses: signals are "signal"/"suspected"; never "root cause confirmed". Nothing is written back to
   SAP / Salesforce / MES / QMS — the app writes only its own Lakebase tables.
7. Real-world regulations are referenced accurately (21 CFR 820 / QMSR, 21 CFR 803 MDR, 21 CFR 806, 21 CFR Part 11,
   EU MDR 2017/745 incl. UDI/EUDAMED + vigilance, ISO 13485, ISO 14971, HIPAA, GDPR). The demo never claims to
   *be* compliant; it shows the controls.

## 1. Names

| Thing | Value |
|---|---|
| Databricks App | `medtech-device-traceability` (<your-workspace>, CLI profile `DEFAULT`) |
| Bundle name | `medtech_device_traceability`; target `new_workspace` (default) |
| UC catalog (var `catalog`) | `main` |
| UC schemas (var `schema_prefix` = `mdt_`) | `mdt_bronze`, `mdt_silver`, `mdt_gold`, `mdt_gov` |
| UC volume | `main.mdt_bronze.landing` → `/Volumes/main/mdt_bronze/landing/` |
| Checkpoints / state volume | `main.mdt_bronze.checkpoints` |
| SDP pipeline | `medtech-device-traceability-medallion` (serverless, triggered) |
| Jobs | `…-setup`, `…-stream-cycle`, `…-ml-retrain`, `…-gdpr-erasure` (§9) |
| UC model | `main.mdt_gold.device_failure_model` alias `champion` |
| MLflow experiment | `${workspace.root_path}/device-failure-model` (bundle resource) |
| Lakebase | autoscale project `medtech-device-traceability` (created by the bundle), branch `production`, endpoint `primary`, db `databricks_postgres`, schema `mdt_ops` |
| SQL warehouse | `<warehouse-id>` (Shared SQL Warehouse, serverless PRO) |
| Secret scope | `medtech-device-traceability`: keys `pii-token-key` (keyed-hash tokenization), `action-signing-key` (app) |
| Env prefix (app) | `MDT_` |
| Local ports | backend 8850, vite 5195 |

## 2. Repository layout and track ownership

```
CONTRACT.md README.md databricks.yml resources/*.yml pytest.ini requirements-dev.txt .gitignore   ← LEAD
docs/ (ARCHITECTURE.md, DATA_MODEL.md, GOVERNANCE.md, RUNBOOK.md, PROJECT_DOCUMENTATION.md)       ← LEAD (+ tracks add sections)
src/mdt/                     shared pure-PySpark library (importable by pipeline, jobs, tests)
  udi.py genealogy.py spc.py signals.py features.py dq.py tokenize.py jobargs.py  ← DATA-CORE
  lakebase.py (OAuth credential + psycopg pool helper for jobs)                   ← DATA-ADV
src/synthetic/               calibration.py (ALL constants) · generate.py · stories.py · telemetry_sim.py ← DATA-CORE
src/pipeline/transformations/ bronze/*.py · silver/*.sql|*.py · gold/*.sql|*.py   ← DATA-CORE
src/jobs/                    one file per job task (§9)
  governance_bootstrap.py generate_sources.py verify.py                           ← DATA-CORE
  governance_apply.py audit_snapshot.py telemetry_alerts_stream.py simulate_tick.py
  train_failure_model.py score_failure_risk.py lakebase_schema.py load_lakebase.py
  grant_app.py apply_gdpr_erasure.py                                              ← DATA-ADV
src/sql/  tests/*.sql (DQ + truth assertions, run by verify) + governance/bootstrap.sql (mdt_gov functions + mapping
          tables the pipeline's masks / row filters reference) ← DATA-CORE; governance/apply_*.sql, functions/*.sql
          (fn_recall_impact), lakebase_schema.sql ← DATA-ADV
app/                         Databricks App source_code_path                        ← BACKEND
  app.py (binds $DATABRICKS_APP_PORT; SPA catch-all LAST) · requirements.txt · app.yaml
  mdt/core/ mdt/routers/ mdt/content/ (governance.json, how_it_works.json)
  mdt/data/contract.json (DATA-CORE writes, §6) · mdt/data/snapshot/ (scripts/refresh_snapshot.py, DATA-CORE)
  static/ (built SPA, committed)
frontend/                    React 19 + Vite + TS + Tailwind v4 tokens + framer-motion + recharts + @xyflow/react
  base shell already seeded from the reference app (do not rewrite it; extend it)
  pages 1, 9–12 + shell/branding + modules/datamodel                               ← FRONTEND-PLATFORM
  pages 2–8 + components/domain/*                                                  ← FRONTEND-DOMAIN
tests/unit (offline pytest, local PySpark) · tests/app (FastAPI TestClient) · tests/live (-m live)
scripts/ deploy.sh build_frontend.sh run_local.sh test_all.sh refresh_snapshot.py    ← LEAD / owners noted in files
```

## 3. Synthetic world (seed `20261209`; window 2025-01-01 → 2026-12-07; `as_of` = 2026-12-08T00:00:00Z)

All tunables live in ONE file `src/synthetic/calibration.py`. Generator is deterministic for a given numpy version
(pin numpy 2.3.5 / pandas 2.3.3 / pyarrow 18.1.0 everywhere).

**Products (6 families, materials `FG-<code>-<variant>`):**

| code | family | class (US/EU) | connected | plant | lot size | finished lots |
|---|---|---|---|---|---|---|
| IP400 | Volumetric Infusion Pump IP-400 | II / IIb | yes | PLT-US1 | 120–220 | ≈ 60 |
| VT3 | Portable Ventilator VT-3 | II / IIb | yes | PLT-US1 | 20–30 | ≈ 50 |
| PP20 | Insulin Patch Pump PP-20 | II / IIb | yes | PLT-IE1 | 100–160 | ≈ 150 |
| CM7 | Wearable Cardiac Monitor CM-7 | II / IIa | yes | PLT-IE1 | 80–140 | ≈ 130 |
| TK9 | Total Knee Tibial Tray TK-9 (implant) | III / III | no | PLT-PR1 | 40–60 | ≈ 140 |
| SS60 | Powered Surgical Stapler SS-60 | II / IIa | no | PLT-PR1 | 50–80 | ≈ 80 |

Target ≈ 52,000 serialized units (± 10 %). Plants: `PLT-US1` "Plant US-1 (Minnesota)", `PLT-IE1` "Plant IE-1
(Galway)", `PLT-PR1` "Plant PR-1 (Puerto Rico)"; two lines each (`US1-L1`, `US1-L2`, `IE1-L1`, `IE1-L2`, `PR1-L1`,
`PR1-L2`). DCs: `DC-US-MEM`, `DC-NL-VNL`, `DC-SG-SIN`.

**Multi-level BOM / genealogy** (lot ids are the join keys):
- raw/purchased component lots (SAP `MTART=ROH`, supplier lot on CoA): e.g. Li-ion cells `MAT-CELL-18650`,
  microcontrollers, pressure sensors, motors, housings, titanium bar `MAT-TI64-BAR`, UHMWPE, sterile pouches;
- sub-assembly lots (`HALB`, built in-house): battery packs `BP-yy-nnnn`, PCBAs `PCB-yy-nnnn`, pump mechanisms,
  machined trays `MT-yy-nnnn`;
- finished lots (`FERT`) `FL-<code>-yy-nnnn`.
Depth 2–3. ≈ 12 suppliers `SUP-*` (fictional names), ≈ 30 component materials.

**Markets:** 18 countries — US, CA, MX, BR, GB, IE, DE, FR, IT, ES, NL, SE, CH, JP, AU, IN, SG, KR. Regions:
`NA`, `LATAM`, `EU` (EEA), `UK`, `CH`, `APAC`. `gdpr_scope` = EEA + GB (UK GDPR) + CH (FADP).
≈ 600 customer accounts (hospital / IDN / distributor / clinic), ≈ 1,200 business contacts (PII).

**Monitored fleet:** exactly 6,000 connected devices enrolled in remote monitoring (IP400 2,400 — including every
installed S1-affected unit — PP20 1,500, CM7 1,500, VT3 600). Telemetry every 6 h for 120 days
(2026-08-10 → 2026-12-07) ≈ 2.88 M events, NDJSON gzip, one file per day; `simulate_tick` appends 6 h more.

### Planted signals (truth manifest in `calibration.py` → `mdt_gold.ref_truth_manifest`; `verify` re-finds each)

- **S1 ★ Battery cell lot → recall with a scope gap.** Supplier `SUP-VOLT` "Voltacell Energy" cell lot `CL-24117`
  (received 2026-01-20; CoA internal resistance PASS but at the upper edge) → battery-pack lots `BP-26-0031`,
  `BP-26-0032`, `BP-26-0033`, `BP-26-0036` → **9 IP400 finished lots `FL-IP400-26-0141`…`FL-IP400-26-0149` + 1 VT3
  lot `FL-VT3-26-0018`** (same pack material). Affected ≈ 1,800 units (± 10 %). Monitored affected units show
  battery sag (under-load `battery_v` trending below 10.8 V, falling `runtime_on_battery_min`, alarm `E-BAT-201`)
  starting 3–6 weeks before failure; ≈ 9 % of affected units fail (unexpected shutdown) vs ≤ 0.6 % baseline →
  Salesforce cases → QMS complaints `failure_mode_code = BATT-SHUTDOWN`, ≥ 10 MDR-reportable (patient involvement
  `NO_INJURY`/`INJURY`, no deaths). CAPA `CAPA-2026-031` opened 2026-10-02. Recall `RCL-2026-007` (Class II,
  CORRECTION = battery-pack replacement) initiated 2026-11-12 with **QMS-declared scope = the 9 IP400 lots only** →
  genealogy finds `FL-VT3-26-0018` → `scope_gap = MISSED_BY_QMS` for exactly 1 lot.
- **S2 Proactive SPC — seal temperature drift.** PP20 on `IE1-L2`, step `SEAL`, parameter `seal_temp_c`
  (target 182, LSL 176, USL 188). From 2026-08-18 the daily mean drifts +0.15 °C/day → first Western Electric
  violation between 2026-08-25 and 2026-09-05; NCRs (`defect_code = SEAL-LEAK`) rise from September; complaints
  `LEAK-SEAL` for PP20 produce a complaint signal whose `first_signal_week` is between 2026-10-12 and 2026-10-26
  (SPC lead ≥ 5 weeks). CAPA `CAPA-2026-034` opened 2026-10-28.
- **S3 Firmware, not lots.** CM7 firmware `3.8.0` OTA rollout from 2026-09-15 to ≈ 70 % of monitored CM7 → alarm
  `E-LEAD-OFF` rate ×6 → complaints `FW-FALSE-ALARM` spread across all CM7 lots; signal `classification =
  FIRMWARE_RELATED`, `top_firmware = 3.8.0`, `lot_concentration < 0.25`. Field safety notice `FSN-2026-011`
  (action `FSN_SOFTWARE`, firmware 3.8.1) 2026-11-20 — scope by firmware, not lots.
- **S4 Implant what-if (HIPAA).** Supplier `SUP-ALTI` "Alpine Titanium" bar lot `TI-5531` (CoA oxygen 0.14 % vs
  ASTM F136 max 0.13 % → result `CONCESSION` under deviation `DEV-2026-019`) → machined-tray lots
  `MT-26-0210`…`MT-26-0213` → 6 TK9 finished lots ≈ 300 units, ≈ 220 implanted in ≥ 25 hospitals in US, DE, GB,
  JP. No recall yet; it is the recall simulator's what-if. Patients appear only as `patient_token`.
- **S5 Data-quality traps (exact counts):** 12 duplicate serial rows in SAP delivery serials (dedup); 25 MES serial
  assignments with an invalid GTIN-14 check digit (quarantine); 300 telemetry events from unregistered serials
  (quarantine); 60 telemetry events with `eventTime` > as_of + 1 day (quarantine); 120 events with `battery_v` < 0
  or > 20 (quarantine); ≈ 1 % exact duplicate telemetry messages (same `messageId`, dedup); 15 Salesforce assets
  whose serial is unknown to SAP/MES (kept, `orphan = true`); Salesforce `BillingCountry` values `UK`/lower-case
  (normalized to ISO `GB` etc.); 40 complaints with no serial but a lot (linked `LOT`); 10 complaints whose
  `event_date` > `received_date` (warn); from 2026-10-01 IP400 firmware 4.3.0 adds `metrics.cell_imbalance_mv`
  (schema evolution).
- **S6 GDPR erasure.** Contact `003DEMOERASE0001` (EU, DE) is the demo erasure subject (`calibration.py`).
- **S7 SCD2.** Customer `C100245` moves IE → NL on 2026-06-15 (2 versions); ≥ 250 customers have > 1 version;
  shipments join point-in-time.
- **ML targets:** test (weeks ≥ 2026-10-01) ROC-AUC ≥ 0.80; ≥ 60 % of S1 units that failed were `HIGH` risk ≥ 7
  days before their complaint; median lead time ≥ 14 days.

## 4. Landing contract (bronze sources)

Root `/Volumes/<catalog>/mdt_bronze/landing/`. Every bronze table adds `_ingest_file` (`_metadata.file_path`),
`_ingest_ts` (`current_timestamp()`), `_source_system`, and keeps `_rescued_data`.

| Path | Format | Bronze table | Columns (source names) |
|---|---|---|---|
| `sap/mara/` | CSV hdr | `bronze_sap_mara` | MATNR, MAKTX, MTART (ROH/HALB/FERT), MATKL, MEINS, PRDHA (family code), EAN11 (GTIN-14 for FERT), LIFNR (default supplier, ROH), ERSDA |
| `sap/lfa1/` | CSV | `bronze_sap_lfa1` | LIFNR, NAME1, LAND1, ORT01, KTOKK, SPERR |
| `sap/kna1/` | CSV (initial + change files) | `bronze_sap_kna1` | KUNNR, NAME1, KTOKD (HOSP/IDN/DIST/CLIN), LAND1, ORT01, PSTLZ, STRAS, TELF1, SMTP_ADDR, LOEVM, CHANGE_TYPE (I/U/D), CHANGED_AT |
| `sap/mch1/` | CSV | `bronze_sap_mch1` | MATNR, CHARG, WERKS, LIFNR, LICHA, HSDAT, VFDAT, BATCH_STATUS (UNRESTRICTED/QUALITY_HOLD/BLOCKED) |
| `sap/deliveries/` | CSV | `bronze_sap_deliveries` | VBELN, POSNR, KUNNR, VSTEL (DC), WADAT_IST, MATNR, CHARG, LFIMG, LAND1 |
| `sap/serials/` | CSV | `bronze_sap_serials` | VBELN, POSNR, MATNR, CHARG, SERNR |
| `salesforce/account/` | NDJSON | `bronze_sf_account` | Id, Name, SAP_Customer_Number__c, Type, BillingCountry, BillingCity, Region__c, IsDeleted, LastModifiedDate |
| `salesforce/contact/` | NDJSON | `bronze_sf_contact` | Id, AccountId, FirstName, LastName, Email, Phone, Title, MailingCountry, GDPR_Consent__c, IsDeleted, LastModifiedDate |
| `salesforce/asset/` | NDJSON | `bronze_sf_asset` | Id, AccountId, SerialNumber, Product_Code__c, InstallDate, Status, Firmware_Version__c, LastModifiedDate |
| `salesforce/case/` | NDJSON | `bronze_sf_case` | Id, CaseNumber, AccountId, ContactId, AssetId, Device_Serial__c, Lot_Number__c, Type, Subject, Description, Origin, Priority, Status, Patient_Involved__c, CreatedDate, ClosedDate |
| `salesforce/implant/` | NDJSON | `bronze_sf_implant` | Id, Hospital_Account__c, Device_Serial__c, Lot_Number__c, Implant_Date__c, Procedure__c, Surgeon_Name__c, Patient_MRN__c, Patient_Initials__c, Patient_Birth_Year__c, Patient_Sex__c, LastModifiedDate |
| `mes/production_order/` | Parquet | `bronze_mes_production_order` | order_id, material_id, lot_id, plant_id, line_id, start_ts, end_ts, qty_planned, qty_good, qty_scrap, status |
| `mes/genealogy/` | Parquet | `bronze_mes_genealogy` | consumption_id, assembly_lot_id, assembly_material_id, component_lot_id, component_material_id, qty_consumed, consumed_ts, plant_id |
| `mes/process_measurement/` | Parquet | `bronze_mes_process_measurement` | measurement_id, lot_id, material_id, plant_id, line_id, step, parameter, value, uom, target, lsl, usl, sample_ts |
| `mes/serial_assignment/` | Parquet | `bronze_mes_serial_assignment` | serial_number, lot_id, material_id, udi_di, udi_pi, mfg_ts, line_id, final_test_result (PASS/FAIL), final_test_score, firmware_version |
| `iot/telemetry/` | NDJSON gz | `bronze_iot_telemetry` | messageId, deviceSerial, productCode, eventTime (ISO Z), firmware, metrics{battery_v, battery_soc_pct, temp_c, motor_current_ma, pressure_kpa, flow_rate_ml_h, lead_impedance_kohm, runtime_on_battery_min, cell_imbalance_mv*}, alarms[{code, severity}], connectivity{rssi_dbm, gateway_id}, geo{country} |
| `qms/complaint/` | NDJSON | `bronze_qms_complaint` | complaint_id, sf_case_id, received_date, event_date, product_code, serial_number, lot_id, country_code, failure_mode_code, description, patient_involvement (NONE/NO_INJURY/INJURY/SERIOUS_INJURY/DEATH), reportable, report_type (MDR/MIR/NONE), report_due_date, report_submitted_date, investigation_status, capa_id, root_cause_category |
| `qms/ncr/` | CSV | `bronze_qms_ncr` | ncr_id, lot_id, material_id, plant_id, line_id, detected_step, defect_code, qty_affected, disposition, opened_date, closed_date, capa_id |
| `qms/capa/` | CSV | `bronze_qms_capa` | capa_id, title, source, product_code, opened_date, due_date, closed_date, status, risk_level, root_cause |
| `qms/recall/` | NDJSON | `bronze_qms_recall` | recall_id, title, product_codes[], classification (CLASS_I/II/III), action_type (CORRECTION/REMOVAL/FSN_SOFTWARE), initiated_date, status, health_hazard, scope_lots[], scope_firmware[], trigger_component_lots[], countries[], capa_id, description |
| `qms/supplier_coa/` | CSV | `bronze_qms_supplier_coa` | coa_id, supplier_id, material_id, supplier_lot, lot_id, characteristic, value, lsl, usl, result (PASS/FAIL/CONCESSION), deviation_id, received_date |
| `ref/` | CSV | `ref_country`, `ref_product`, `ref_failure_mode`, `ref_alarm_code` (MVs) | country_code, country_name, region, gdpr_scope · product_code, family, us_class, eu_class, connected, plant_id · failure_mode_code, description, severity · alarm_code, description, severity, rule_family |

## 5. Silver (`mdt_silver`, DATA-CORE; names fixed — others depend on them)

Business names (snake_case), typed, deduped, conformed (ISO country, UTC timestamps), with **expectations** named
`<entity>_<rule>` and rejected rows appended to `silver_quarantine(source_table, rule_name, record_json,
_ingest_file, quarantined_at)`.
`silver_material` (SCD1) · `silver_supplier` · `silver_customer` (**AUTO CDC SCD Type 2** from KNA1 changes;
`__START_AT/__END_AT`; no street/phone/email — those go to the vault) · `silver_account` (SF, SCD1, `customer_id`
link) · `silver_contact` (SCD1; `contact_token`, `email`/`phone`/`first_name`/`last_name` carry UC **column masks**)
· `silver_pii_vault(token, pii_class CONTACT|PATIENT, subject_id, attribute, value, source_table)` (**row filter**:
privacy readers only) · `silver_lot` (MCH1 + MES order + CoA status) · `silver_genealogy` (edges) · `silver_serial`
(validated UDI: `udi_valid`, parsed `(01)(11)(17)(10)(21)`) · `silver_delivery_serial` (deliveries ⋈ serials,
deduped, point-in-time customer version) · `silver_asset` (`orphan` flag) · `silver_implant` (`patient_token` =
keyed SHA-256 of MRN with secret `pii-token-key`; `age_band`, `sex`; no MRN/initials/surgeon) · `silver_case` ·
`silver_complaint` (linked_by SERIAL/LOT/UNLINKED; `description_redacted`) · `silver_ncr` · `silver_capa` ·
`silver_recall` · `silver_coa` · `silver_process_measurement` · `silver_device_telemetry` (flattened, typed,
`dropDuplicatesWithinWatermark(messageId)`, valid rows only; columns: message_id, serial_number, product_code,
event_ts, firmware_version, battery_v, battery_soc_pct, temp_c, motor_current_ma, pressure_kpa, flow_rate_ml_h,
lead_impedance_kohm, runtime_on_battery_min, cell_imbalance_mv, alarm_codes ARRAY<STRING>, alarm_count, rssi_dbm,
country_code, _ingest_ts). Change Data Feed on silver.

## 6. Gold (`mdt_gold`) — the app-facing contract

`app/mdt/data/contract.json` (DATA-CORE authors it FIRST from this section, then `scripts/refresh_snapshot.py
--check` validates it against live tables):

```jsonc
{ "version": 1, "as_of": "2026-12-08T00:00:00Z", "seed": 20261209,
  "datasets": [{ "name": "device_trace", "layer": "gold", "schema": "mdt_gold", "table": "gold_device_trace",
    "kind": "pipeline|job", "comment": "...", "primary_key": ["serial_number"],
    "columns": [{"name": "...", "type": "STRING|INT|BIGINT|DOUBLE|DATE|TIMESTAMP|BOOLEAN", "comment": "..."}],
    "filters": ["product_code", "finished_lot_id"], "serve_lakebase": true, "snapshot": true,
    "snapshot_limit": 60000, "domain": "Traceability" }],
  "relationships": [{"from": "gold_device_trace.finished_lot_id", "to": "gold_lot_summary.lot_id", "label": "built in lot"}],
  "domains": [{"name": "Traceability", "description": "..."}] }
```
Domains: `Traceability`, `Manufacturing Quality`, `Post-market`, `Recall`, `Telemetry & ML`, `Data Quality`,
`Governance`. Arrays are NEVER exposed in gold app datasets — use comma-separated STRING (`*_list` / `*_ids`).
Snapshot files: `app/mdt/data/snapshot/<name>.json.gz` = `{"columns": [...], "rows": [[...]]}` + `_manifest.json`.

Pipeline MVs (`kind: pipeline`):

1. **device_trace** `gold_device_trace` PK serial_number — serial_number, udi_di, udi_pi, udi_valid BOOLEAN,
   product_code, product_family, us_class, eu_class, connected BOOLEAN, material_id, finished_lot_id, plant_id,
   line_id, mfg_date DATE, expiry_date DATE, final_test_result, shipped_firmware, current_firmware,
   component_lots STRING, supplier_ids STRING, delivery_id, ship_date DATE, ship_from_dc, customer_id,
   customer_name, customer_type, country_code, region, gdpr_scope BOOLEAN, install_account_id, install_date DATE,
   implant_date DATE, patient_token, lifecycle_status (IN_DC|SHIPPED|INSTALLED|IMPLANTED|RETURNED|SCRAPPED),
   complaint_count INT, last_complaint_date DATE, recall_ids STRING, under_recall BOOLEAN, monitored BOOLEAN,
   last_telemetry_ts TIMESTAMP, health_status (OK|WATCH|ALERT|NO_DATA). serve ✓ snapshot ✓
2. **lot_closure** `gold_lot_closure` PK (upstream_lot_id, downstream_lot_id) — upstream_lot_id,
   upstream_material_id, upstream_material_type, upstream_supplier_id, downstream_lot_id, downstream_material_id,
   downstream_material_type, downstream_product_code, depth INT (0 = self row for every lot), path STRING
   (`CL-24117>BP-26-0031>FL-IP400-26-0141`). Built in Python by iterative self-join (max depth 6). serve ✓ snapshot ✓
3. **genealogy_edges** `gold_genealogy_edges` PK (assembly_lot_id, component_lot_id) — assembly_lot_id,
   assembly_material_id, assembly_material_type, component_lot_id, component_material_id, component_material_type,
   component_supplier_id, qty_consumed DOUBLE, consumed_date DATE, plant_id. serve ✓ snapshot ✓
4. **lot_summary** `gold_lot_summary` PK lot_id (every lot: ROH/HALB/FERT) — lot_id, material_id, material_desc,
   material_type, product_code, supplier_id, supplier_name, plant_id, line_id, mfg_date, expiry_date, batch_status,
   qty_produced DOUBLE, units_serialized INT, units_shipped INT, units_in_field INT, ncr_count INT,
   complaint_count INT, complaints_per_1k DOUBLE, spc_violation_count INT, coa_status (PASS|FAIL|CONCESSION|NA),
   capa_ids STRING, recall_ids STRING, downstream_finished_lots INT, downstream_units INT. serve ✓ snapshot ✓
5. **quality_kpis_monthly** `gold_quality_kpis_monthly` PK (month, product_code, plant_id) — month DATE,
   product_code, product_family, plant_id, units_built INT, units_failed_final_test INT, first_pass_yield DOUBLE,
   ncr_count INT, units_shipped INT, installed_base INT, complaints INT, complaints_per_1k_installed DOUBLE,
   reportable_complaints INT, serious_injury_complaints INT, reports_on_time_pct DOUBLE, capa_opened INT,
   capa_closed INT, avg_capa_cycle_days DOUBLE, open_field_actions INT. serve ✓ snapshot ✓
6. **complaints** `gold_complaints` PK complaint_id — complaint_id, sf_case_id, received_date, event_date,
   product_code, product_family, serial_number, lot_id, linked_by, country_code, region, failure_mode_code,
   failure_mode_desc, patient_involvement, reportable BOOLEAN, report_type, report_due_date, report_submitted_date,
   report_on_time BOOLEAN, days_to_report INT, investigation_status, capa_id, recall_id, firmware_version,
   plant_id, description_redacted. (Region **row filter** `mdt_gov.fn_region_filter(region)`.) serve ✓ snapshot ✓
7. **complaint_signals** `gold_complaint_signals` PK (product_code, failure_mode_code, week_start) — week_start
   DATE, product_code, failure_mode_code, observed INT, expected DOUBLE, z_score DOUBLE, cusum DOUBLE, signal
   BOOLEAN, first_signal_week DATE, lot_concentration DOUBLE, top_lots STRING, firmware_concentration DOUBLE,
   top_firmware STRING, classification (LOT_RELATED|FIRMWARE_RELATED|DIFFUSE|NONE). serve ✓ snapshot ✓
8. **spc_points** `gold_spc_points` PK (plant_id, line_id, step, parameter, sample_date) — plant_id, line_id,
   product_code, step, parameter, uom, sample_date DATE, n INT, mean_value, center_line, sigma, ucl, lcl, lsl, usl,
   rule_1 BOOLEAN (beyond 3σ), rule_2 BOOLEAN (9 same side), rule_3 BOOLEAN (6 trending), rule_any BOOLEAN,
   first_violation_date DATE (per series). Limits from the first 90 days of each series. serve ✓ snapshot ✓
9. **ncr_pareto** `gold_ncr_pareto` PK (month, plant_id, product_code, defect_code) — month, plant_id, product_code,
   defect_code, ncr_count INT, qty_affected DOUBLE. serve ✓ snapshot ✓
10. **device_health_daily** `gold_device_health_daily` PK (serial_number, day) — serial_number, day DATE,
    product_code, firmware_version, readings INT, battery_v_min, battery_v_avg, battery_soc_min, temp_c_max,
    motor_current_ma_avg, pressure_kpa_max, lead_impedance_kohm_avg, runtime_on_battery_min_avg, alarm_count INT,
    bat_alarm_count INT, lead_off_alarm_count INT, occlusion_alarm_count INT, health_status. serve ✓ (last 30 days
    only — `serve_filter: "day >= date_sub(<as_of>, 30)"`) snapshot ✓ (last 14 days)
11. **device_features_weekly** `gold_device_features_weekly` PK (serial_number, week_end) — serial_number,
    week_end DATE, product_code, finished_lot_id, country_code, firmware_version, `failed_next_30d` INT label,
    failure_date DATE, plus the numeric features named in `src/mdt/features.py: FEATURE_COLUMNS` (DATA-CORE owns
    both; trailing 7/28-day telemetry aggregates + slopes, alarm counts, device age, lot NCR / complaint signals
    known before week_end, supplier flags — no leakage past week_end). serve ✗ snapshot ✗
12. **recall_scope** `gold_recall_scope` PK (recall_id, lot_id) — recall_id, recall_title, classification,
    action_type, status, initiated_date, lot_id, product_code, in_qms_scope BOOLEAN, in_genealogy_scope BOOLEAN,
    scope_gap (MATCH|MISSED_BY_QMS|OVER_SCOPED), trigger_lots STRING, units INT, units_in_field INT. serve ✓ snapshot ✓
13. **recall_affected_devices** `gold_recall_affected_devices` PK (recall_id, serial_number) — recall_id,
    serial_number, product_code, finished_lot_id, lifecycle_status, customer_id, customer_name, country_code,
    region, install_account_id, patient_token, complaint_count INT, in_qms_scope BOOLEAN, scope_basis
    (GENEALOGY|QMS|FIRMWARE). serve ✓ snapshot ✓
14. **recall_summary** `gold_recall_summary` PK recall_id — recall_id, title, classification, action_type, status,
    initiated_date, product_codes STRING, trigger_lots STRING, qms_scope_lots INT, genealogy_scope_lots INT,
    missed_lots INT, affected_units INT, units_in_dc INT, units_shipped INT, units_installed INT,
    units_implanted INT, customers INT, countries INT, country_list STRING, patients INT, complaints INT,
    reportable_complaints INT, capa_id. serve ✓ snapshot ✓
15. **market_exposure** `gold_market_exposure` PK (country_code, product_code) — country_code, country_name, region,
    gdpr_scope, product_code, units_in_market INT, units_under_recall INT, complaints_12m INT, complaints_per_1k
    DOUBLE. serve ✓ snapshot ✓
16. **supplier_quality** `gold_supplier_quality` PK supplier_id — supplier_id, supplier_name, country_code,
    materials INT, lots_received INT, coa_fail INT, coa_concession INT, ncr_count INT, downstream_complaints INT,
    downstream_units_under_recall INT, risk_tier (HIGH|MEDIUM|LOW). serve ✓ snapshot ✓
17. **dim_customer** `gold_dim_customer` PK customer_id (current version) — customer_id, customer_name,
    customer_type, country_code, region, city, gdpr_scope, valid_from TIMESTAMP, versions INT. serve ✓ snapshot ✓
18. **dq_quarantine_summary** `gold_dq_quarantine_summary` PK (source_table, rule_name) — source_table,
    source_system, rule_name, rejected_records BIGINT, first_seen TIMESTAMP, last_seen TIMESTAMP. serve ✓ snapshot ✓
19. **ref_truth_manifest** `ref_truth_manifest` PK signal_id — signal_id, title, expectation, entity_ids STRING.

Job-written Delta tables (`kind: job`, plain managed tables, never pipeline datasets):

20. **failure_risk** `mdt_gold.device_failure_risk` PK serial_number — serial_number, product_code,
    finished_lot_id, country_code, risk_score DOUBLE, risk_band (HIGH|MEDIUM|LOW), top_drivers STRING (JSON array
    `[{"feature","value","direction"}]`), week_end DATE, model_name, model_version, scored_at TIMESTAMP,
    has_failed BOOLEAN, first_high_risk_week DATE. (score_failure_risk) serve ✓ snapshot ✓
21. **failure_risk_history** `mdt_gold.device_failure_risk_history` PK (serial_number, week_end) — serial_number,
    week_end, risk_score, risk_band, model_version. serve ✗ snapshot ✗
22. **model_metrics** `mdt_gold.ml_model_metrics` PK (model_version, split, metric) — model_version, split
    (train|test), metric, value DOUBLE, trained_at TIMESTAMP. serve ✓ snapshot ✓
23. **feature_importance** `mdt_gold.ml_feature_importance` PK (model_version, feature) — model_version, feature,
    importance DOUBLE, rank INT. serve ✓ snapshot ✓
24. **lead_time** `mdt_gold.ml_lead_time` PK serial_number — serial_number, product_code, finished_lot_id,
    first_high_risk_week DATE, failure_date DATE, lead_days INT, s1_affected BOOLEAN. serve ✓ snapshot ✓
25. **health_alerts** `mdt_gold.device_health_alerts` PK alert_id — alert_id (sha2 of serial|rule|window_start),
    serial_number, product_code, finished_lot_id, country_code, rule_code
    (BATTERY_SAG|BATTERY_ALARM_BURST|LEAD_OFF_BURST|OVER_TEMP|OCCLUSION_BURST), severity (HIGH|MEDIUM|LOW),
    window_start TIMESTAMP, window_end TIMESTAMP, metric_value DOUBLE, threshold DOUBLE, event_count INT,
    first_event_ts TIMESTAMP, last_event_ts TIMESTAMP, detected_at TIMESTAMP, batch_id BIGINT.
    (telemetry_alerts_stream) serve ✓ snapshot ✓
26. **stream_progress** `mdt_gold.stream_progress` PK (query_name, batch_id) — query_name, batch_id, input_rows
    BIGINT, alerts_upserted INT, max_event_ts TIMESTAMP, processed_at TIMESTAMP, latency_sec DOUBLE. serve ✓ snapshot ✓
27. **dq_expectations** `mdt_gold.dq_expectation_results` PK (update_id, dataset, expectation) — update_id,
    update_ts, dataset, expectation, passed_records BIGINT, failed_records BIGINT, pass_rate DOUBLE (from the
    published pipeline event log). (verify) serve ✓ snapshot ✓
28. **dq_tests** `mdt_gold.dq_test_results` PK (run_id, test_id) — run_id, run_ts, test_id, category
    (CONTRACT|DQ|TRUTH|GOVERNANCE|LAKEBASE), description, status (PASS|FAIL|WARN), observed STRING, expected
    STRING. (verify) serve ✓ snapshot ✓
29. **table_inventory** `mdt_gold.dq_table_inventory` PK full_name — full_name, layer, source_system, table_type,
    rows BIGINT, last_modified TIMESTAMP, comment. (verify) serve ✓ snapshot ✓

Governance tables (`mdt_gov`, DATA-ADV, job-written): `region_access(principal, region, granted_by, reason,
granted_at)`, `pii_readers(principal, pii_class, granted_by, reason, granted_at)`, `classification_inventory(full_name,
column_name, tag_key, tag_value)`, `policy_inventory(full_name, column_name, policy_type ROW_FILTER|COLUMN_MASK,
function_name, description)`, `grant_plan(principal, securable, privilege, status APPLIED|SKIPPED_NO_GROUP|FAILED,
detail, applied_at)`, `audit_events(event_time, user_identity, service_name, action_name, securable, status_code,
source_ip)` (from `system.access.audit`, last 14 days, our schemas only), `gdpr_erasure_log(request_id,
subject_id, table_name, rows_deleted, delta_version, applied_at)`. Functions: `fn_region_filter(region)`,
`fn_mask_email(email)`, `fn_mask_phone(phone)`, `fn_mask_name(name)`, `fn_pii_vault_filter(pii_class)`, and the
analyst TVF `mdt_gold.fn_recall_impact(lot_ids STRING)` (comma-separated lots → affected devices).
Datasets exposed to the app: `classification` (classification_inventory), `policies` (policy_inventory),
`grant_plan`, `uc_audit` (audit_events), `gdpr_log` (gdpr_erasure_log) — serve ✓ snapshot ✓.

## 7. Streaming & ML (DATA-ADV)

- **Structured Streaming alerts** `src/jobs/telemetry_alerts_stream.py`: `readStream.table(mdt_silver.
  silver_device_telemetry)` → `withWatermark("event_ts", "12 hours")` → per-serial 1-day tumbling windows +
  per-event rules → `foreachBatch`: Delta `MERGE` into `device_health_alerts`, upsert into Lakebase
  `mdt_ops.live_device_alerts`, append `stream_progress`. `trigger(availableNow=True)` (serverless), checkpoint
  `/Volumes/<catalog>/mdt_bronze/checkpoints/telemetry_alerts/`. Rules + thresholds in `calibration.py`.
- **Simulator** `src/jobs/simulate_tick.py`: appends the next 6 h of telemetry (continuing each device's trajectory,
  S1/S3 still evolving) as one NDJSON-gz file; state in `mdt_bronze.sim_state`.
- **ML** `train_failure_model.py`: features from `gold_device_features_weekly`; time split (train < 2026-10-01 ≤
  test); sklearn `HistGradientBoostingClassifier`; MLflow 3 logging + signature; register UC model, alias
  `champion`; write `ml_model_metrics`, `ml_feature_importance` (permutation importance). `score_failure_risk.py`:
  champion → `device_failure_risk_history` + latest `device_failure_risk` (+ heuristic `top_drivers`) +
  `ml_lead_time`.

## 8. Lakebase `mdt_ops` (DDL `src/sql/lakebase_schema.sql`, applied by `lakebase_schema`; BACKEND codes against it)

- `serving_<dataset>` — copies of every `serve_lakebase` dataset (`load_lakebase`: COPY into `<t>__staging`, then
  swap in one transaction; indexes on primary key + declared filters).
- `live_device_alerts` — same columns as `device_health_alerts`, PK `alert_id` (stream job upserts).
- `alert_triage(triage_id uuid pk default gen_random_uuid(), alert_id text not null, decision text check in
  ('ACKNOWLEDGE','ESCALATE_COMPLAINT','DISMISS_FALSE_POSITIVE'), note text, actor text not null, at timestamptz
  default now())` + index `(alert_id, at desc)`.
- `recall_investigation(investigation_id uuid pk default gen_random_uuid(), title text not null, trigger_lot_ids
  text not null, hazard_class text check in ('CLASS_I','CLASS_II','CLASS_III'), rationale text, status text check
  in ('DRAFT','IN_REVIEW','APPROVED','REJECTED') default 'DRAFT', scope jsonb not null, scope_hash text not null,
  created_by text not null, created_at timestamptz default now(), updated_at timestamptz default now(), version int
  default 1)`.
- `recall_investigation_device(investigation_id uuid references recall_investigation, serial_number text,
  product_code text, finished_lot_id text, lifecycle_status text, customer_id text, country_code text,
  patient_token text, primary key (investigation_id, serial_number))`.
- `recall_signature(signature_id uuid pk default gen_random_uuid(), investigation_id uuid references
  recall_investigation, signer text not null, meaning text check in ('REVIEWED','APPROVED','REJECTED'), reason
  text not null, scope_hash text not null, two_person_rule text check in ('MET','WAIVED_DEMO'), signed_at
  timestamptz default now())` + partial UNIQUE `(investigation_id) WHERE meaning = 'APPROVED'`.
- `gdpr_request(request_id uuid pk default gen_random_uuid(), subject_type text check in ('CONTACT'), subject_id
  text not null, request_type text check in ('ERASURE'), reason text not null, status text check in
  ('REQUESTED','APPLYING','APPLIED','FAILED') default 'REQUESTED', requested_by text not null, requested_at
  timestamptz default now(), applied_by text, applied_at timestamptz, job_run_id bigint, evidence jsonb)` +
  partial UNIQUE `(subject_id) WHERE status IN ('REQUESTED','APPLYING')`.
- `app_admin(email text pk, granted_by text, granted_at timestamptz, reason text, revoked_by text, revoked_at
  timestamptz, revoke_reason text)`.
- `audit_log(id bigserial pk, at timestamptz default now(), actor text, action text, target text, detail jsonb)`.
- App SP registered as a `LAKEBASE_OAUTH_V1` role (`databricks postgres create-role`) and granted USAGE/SELECT on
  `serving_*` + `live_device_alerts`, and SELECT/INSERT/UPDATE on the write tables (`grant_app`).

## 9. Jobs and pipeline (bundle; serverless; every task gets the job parameters as CLI args)

Job parameters: `catalog`, `schema_prefix`, `warehouse_id`, `lakebase_endpoint`, `lakebase_database`,
`lakebase_schema`, `secret_scope`, `app_name`, `deployer`, `experiment_path`, `request_id` (gdpr only), passed as
`--kebab-case` args plus `--root ${workspace.file_path}`. Tasks resolve the app SP from `--app-name` via the SDK
(`w.apps.get(name).service_principal_client_id`; skip app grants when the app does not exist yet).

- **`…-setup`** (`resources/mdt.jobs.yml` is authoritative): `governance_bootstrap` (mdt_gov functions + mapping
  tables seeded with deployer + app SP) → `generate_sources` (clears landing + checkpoints, writes all §4 files) →
  `pipeline` (full refresh) → [`train_failure_model` → `score_failure_risk`] ∥ [`telemetry_alerts_stream`, after
  `lakebase_schema` which runs right after `governance_bootstrap`] ∥ [`governance_apply` (tags, comments, grants for
  groups that exist, inventories) → `audit_snapshot`] → `load_lakebase` → `verify` (DQ + truth + contract +
  Lakebase parity; writes dq_* tables; FAILS the job on any FAIL) → `grant_app`.
- **`…-stream-cycle`**: `simulate_tick` → `pipeline` (incremental) → `telemetry_alerts_stream` → `load_lakebase
  --datasets device_trace,device_health_daily,health_alerts,stream_progress`. Schedule every 30 min, PAUSED.
  The app (admin) triggers it ("Advance telemetry +6 h").
- **`…-ml-retrain`**: `train_failure_model` → `score_failure_risk` → `load_lakebase --datasets
  failure_risk,model_metrics,feature_importance,lead_time`. Weekly, PAUSED.
- **`…-gdpr-erasure`** (param `request_id`): `apply_gdpr_erasure` (reads `mdt_ops.gdpr_request`; DELETE the
  subject from bronze SF contact rows + silver contact + vault; downstream readers use `skipChangeCommits`; logs
  `gdpr_erasure_log`; sets request APPLIED with evidence) → `pipeline` (incremental) → `load_lakebase`. The app
  triggers it.
- **Pipeline** `…-medallion`: catalog `${var.catalog}`, default schema `mdt_silver`; datasets published by fully
  qualified names; configuration `mdt.catalog`, `mdt.bronze`, `mdt.silver`, `mdt.gold`, `mdt.gov`, `mdt.landing`,
  `mdt.secret_scope`; event log published to `mdt_gold.pipeline_event_log`.

## 10. API (FastAPI, `/api`, JSON; BACKEND)

Read envelope (every read): `{"data": <payload>, "source": "lakebase"|"warehouse"|"snapshot", "as_of": iso,
"notes": [str]}`. Errors `{"detail": str, "code"?: str}`. Rows are objects keyed by contract column names.

Platform: `GET /api/health` → `{status, version, tiers:{lakebase:{ok,reason}, warehouse:{ok,reason},
snapshot:{ok,tables}}}` · `GET /api/me` → `{email, display_name, is_admin, admin_source}` ·
`GET /api/platform/resources` → `[{group, items:[{label, kind, url, detail}]}]` (Where it runs; built from env at
request time; never fails) · `GET /api/data-model` (er-data-model payload: tables incl. Lakebase, domains,
relationships, primary keys, architecture) · `GET /api/ds/{dataset}?<filter>=&limit=` (allow-listed generic read).
Admin: `GET/POST/DELETE /api/admins` · `GET /api/audit?limit=` · `GET /api/admin/jobs` (latest runs of the 4 jobs) ·
`POST /api/admin/reset-demo {reason}` (clears triage, investigations, signatures, gdpr requests; keeps admins + audit).

| Page | Endpoints → payload |
|---|---|
| Command Center | `GET /api/overview` → `{kpis:{units_in_market, monitored_devices, complaints_12m, complaints_per_1k, reportable_12m, open_capas, open_field_actions, high_risk_devices, open_alerts}, monthly:[quality_kpis_monthly aggregated by month,product_code], signals:[complaint_signals where signal, latest per series], recalls:[recall_summary], market:[market_exposure aggregated by country], suppliers:[supplier_quality top 5]}` |
| Device Trace | `GET /api/trace/search?q=` (serial prefix, UDI string, lot id; ≤ 20 `{serial_number, product_code, finished_lot_id, lifecycle_status, country_code}`) · `GET /api/trace/device/{serial}` (also accepts a GS1 UDI) → `{device, risk, lot, upstream:[lot_closure rows where downstream = finished lot], complaints, alerts, health:[30 d], recalls:[recall_affected_devices rows], timeline:[{ts, kind, title, detail}], lookup_ms}` |
| Lot Genealogy | `GET /api/genealogy/search?q=` · `GET /api/genealogy/{lot_id}?direction=both\|up\|down` → `{lot, nodes:[lot_summary fields + depth (neg = upstream)], edges:[{from: component_lot_id, to: assembly_lot_id, qty}]}` |
| Quality Signals | `GET /api/signals/spc/catalog` → series list with violations · `GET /api/signals/spc?plant_id&line_id&step&parameter` → spc_points · `GET /api/signals/complaints` → latest signal rows · `GET /api/signals/complaints/series?product_code&failure_mode_code` · `GET /api/signals/ncr-pareto?plant_id&product_code` · `GET /api/signals/suppliers` |
| Predictive Failure | `GET /api/predictive/summary` → `{metrics, importance, lead_time:{summary, rows}, distribution:[{risk_band, product_code, devices}], champion:{model_name, model_version}}` · `GET /api/predictive/devices?risk_band&product_code&limit` |
| Live Telemetry | `GET /api/telemetry/alerts?status=open\|all&severity&product_code&limit` (live_device_alerts ⋈ latest triage) · `GET /api/telemetry/stream` → `{progress:[stream_progress last 20], last_event_ts, job:{run_id, state, started_at}}` · `POST /api/telemetry/alerts/{alert_id}/triage {decision, note}` · `POST /api/telemetry/tick` (admin; runs stream-cycle) · `GET /api/telemetry/device/{serial}` |
| Recall Impact | `GET /api/recall/list` · `GET /api/recall/{recall_id}` → `{summary, scope, by_status, by_country, by_customer(top 50), devices(≤ 500)}` · `POST /api/recall/simulate {lot_ids:[...]}` → `{trigger_lots, finished_lots:[...], units, by_status, by_country, customers, patients, complaints, devices(≤ 500), compute_ms}` (Lakebase SQL over serving_lot_closure ⋈ serving_device_trace; warehouse fallback; snapshot fallback in Python) · `GET/POST /api/recall/investigations` · `GET /api/recall/investigations/{id}` · `POST /api/recall/investigations/{id}/sign {meaning, reason, confirm_email}` (signer must type their own email; approver ≠ creator, else 409 unless admin `waive_two_person: true` → `WAIVED_DEMO`; scope_hash must match) · `GET /api/recall/investigations/{id}/notifications.csv` (customer-level list, contact columns masked) |
| Pipeline & DQ | `GET /api/pipeline/overview` → `{layers:[{layer, tables, rows}], tables, expectations, quarantine, tests, last_update}` · `GET /api/pipeline/quarantine?source_table=` (≤ 50 rows, warehouse only, PII-masked) |
| Governance | `GET /api/governance/overview` → `{classification, policies, grant_plan, personas, controls}` (personas/controls from `app/mdt/content/governance.json`) · `GET /api/governance/lineage?table=` (UC lineage API as app SP; declared fallback) · `GET /api/governance/audit` → `{uc:[uc_audit], app:[audit_log]}` · `GET /api/governance/policy-check` → same query as the signed-in user (OBO `x-forwarded-access-token`) vs as the app SP: rows per region + a masked contact sample · `GET/POST /api/governance/gdpr-requests` · `POST /api/governance/gdpr-requests/{id}/apply` (admin → gdpr-erasure job) |

**As built (2026-12-09) — differences from the table above, honoured by both frontend tracks** (full reference:
`docs/API.md`):
- Object payloads instead of flat lists: trace search → `{results}`; telemetry alerts → `{alerts, counts, filters,
  live_table, ms}`; SPC → `{series, points, violations, lead}` (`lead.lead_days`, `lead.lead_weeks`); NCR Pareto →
  `{pareto, monthly}`.
- Added endpoints: `POST /api/recall/investigations/{id}/rescope {reason}` (re-snapshots a drifted scope so the
  stale-scope 409 is reachable and recoverable) and `GET /api/directory/workspace-users?q=` (admin; SCIM search as the
  app SP → `{users, reason}`).
- `GET /api/predictive/devices` returns devices **not yet failed** by default (`include_failed=true` adds failed
  ones); `kpis.high_risk_devices` counts the same set.
- E-signatures carry an HMAC-SHA256 seal (`MDT_ACTION_SIGNING_KEY`); signing answers 503 without the key. Sign body:
  `{meaning, reason, confirm_email, scope_hash, waive_two_person?}`.
- `/api/signals/complaints` returns each series' latest **signalling** week; `/api/ds` also filters on primary-key
  columns and defaults to `limit` 2,000 with a note when cut.

## 11. Frontend pages (sidebar order)

Group **Overview**: 1 `/how-it-works` **How It Works** (default; animated dots-between-boxes flow via the
`how-it-works-flow` skill: Sources lane SAP · Salesforce · MES · IoT · QMS → Auto Loader / Structured Streaming →
Bronze → Silver (expectations, SCD2, tokenization) → Gold → ML (MLflow / UC model) + Streaming alerts → Lakebase →
App, Unity Catalog governance lane; numbered STEPS legend; **Where it runs** panel) → FE-PLATFORM ·
2 `/command-center` **Quality Command Center** → FE-DOMAIN.
Group **Traceability**: 3 `/trace` **Device Trace** (search serial / UDI / lot → digital-thread timeline, component
genealogy, telemetry sparkline, complaints, recall status, risk, `lookup_ms` badge "real-time lookup") ·
4 `/genealogy` **Lot Genealogy** (@xyflow/react graph: upstream ← lot → downstream; node badges for NCR / complaints /
hold) → FE-DOMAIN.
Group **Quality Intelligence**: 5 `/signals` **Quality Signals** (SPC control chart with violation markers + "SPC
flagged N weeks before complaints" callout, complaint signal table with classification chips, NCR Pareto, supplier
quality) · 6 `/predictive` **Predictive Failure** (model card, ROC/PR metrics, feature importance, risk
distribution, at-risk device table, lead-time histogram) · 7 `/telemetry` **Live Telemetry** (alert feed with
triage actions, stream progress/latency, admin "Advance telemetry +6 h") → FE-DOMAIN.
Group **Recall**: 8 `/recall` **Recall Impact** (recall list → scope gap callout (QMS vs genealogy), units by
status, country map/table, customers, patients (tokens only); simulator: enter lots → blast radius in ms; create
investigation → e-signature flow; notification CSV) → FE-DOMAIN.
Group **Data Platform**: 9 `/pipeline` **Pipeline & Data Quality** · 10 `/governance` **Governance** (personas ×
data access matrix, classification + policies, live policy check (you vs app), lineage graph, UC + app audit
trail, HIPAA / GDPR / Part 11 controls, GDPR erasure requests) · 11 `/data-model` **Data Model** (er-data-model
explorer: Architecture → Domains → Entities → Columns; medallion + Lakebase swimlanes; SAP / Salesforce / MES / IoT
/ QMS outside the boundary "referenced, never written"; Export SVG / PNG) · 12 `/admin` **Admin** (app admins
delegation, tiers health, job runs, reset demo, audit) → FE-PLATFORM.

Every page: page header with one-line purpose, a "Synthetic data" badge, loading / empty / error states, source
chip per section. Pages register in `frontend/src/pages/registry.tsx` only when built.

## 12. Tests and acceptance

- `scripts/test_all.sh` runs: `tests/unit` (pytest + local PySpark, `JAVA_HOME` above) · `tests/app` (FastAPI
  TestClient with fakes: reads never 500 across all tiers down; writes 400 → 503 → 403 → 409) · `cd frontend &&
  npx vitest run` · hygiene (no TODO/stub, no hard-coded emails/hosts).
- Live: setup job SUCCESS end to end; `verify` writes 0 FAIL; deployed app `GET /api/health` 200 with
  `tiers.lakebase.ok = true`; every page loads in the browser with source = Lakebase where `serve_lakebase`.
- Every track: run your suite to a log file and branch on its own exit code (never `| tail && …`).
