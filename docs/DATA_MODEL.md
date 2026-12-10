# Data model — MedTech Device Traceability (100 % synthetic)

Sources → bronze → silver → gold, the keys that join them, and how genealogy, SCD2 and PII are handled. The
app-facing contract (every gold / job / governance dataset with its columns, types, comments, primary keys, filters,
relationships and domains) is `app/mdt/data/contract.json`; `scripts/refresh_snapshot.py --check` validates it against
Unity Catalog. All tunables of the synthetic world live in `src/synthetic/calibration.py`.

## 1. Sources (landing volume `/Volumes/<catalog>/mdt_bronze/landing/`)

| System | Folders (format) | What it carries |
|---|---|---|
| SAP ERP | `sap/mara`, `lfa1`, `kna1` (initial + monthly change files), `mch1`, `deliveries`, `serials` (CSV) | materials (ROH / HALB / FERT, GTIN-14 in EAN11), suppliers, customers with I/U/D changes, every batch, outbound deliveries and delivered serials |
| Salesforce | `salesforce/account`, `contact`, `asset`, `case`, `implant` (NDJSON) | accounts linked to SAP customers, business contacts (PII), installed assets, service cases, implant registry (PHI) |
| MES | `mes/production_order`, `genealogy`, `process_measurement`, `serial_assignment` (Parquet) | orders, component consumption, SPC data, serial + UDI + final test |
| IoT device cloud | `iot/telemetry` (NDJSON gzip, one file per day) | 6-hourly readings of 6,000 monitored devices: metrics, alarms, connectivity, country |
| QMS | `qms/complaint`, `recall` (NDJSON); `ncr`, `capa`, `supplier_coa` (CSV) | complaints with vigilance fields, recalls / field actions with scope arrays, NCRs, CAPAs, supplier CoAs |
| Reference | `ref/country`, `product`, `failure_mode`, `alarm_code` (CSV) | ISO countries + region + GDPR scope, product classes, failure-mode taxonomy, alarm rule families |

## 2. Bronze (`mdt_bronze`)

One Auto Loader streaming table per folder (`bronze_<system>_<entity>`), source columns as landed (CSV as strings),
plus `_rescued_data`, `_ingest_file`, `_ingest_ts`, `_source_system`. Reference data are materialized views
`ref_country`, `ref_product`, `ref_failure_mode`, `ref_alarm_code`.

## 3. Silver (`mdt_silver`) — conformed entities

| Table | Type | Key | Notes |
|---|---|---|---|
| `silver_material` | MV (SCD1) | material_id | `gtin_valid` for finished goods |
| `silver_supplier` | MV | supplier_id | fictional suppliers |
| `silver_customer` | **AUTO CDC SCD Type 2** | customer_id + `__START_AT` | from KNA1 changes; `CHANGE_TYPE = D` closes the version; no street / phone / e-mail |
| `silver_account` | MV (SCD1) | account_id | `customer_id` link; BillingCountry conformed (`UK` → `GB`, lower case → upper) |
| `silver_contact` | **AUTO CDC SCD Type 1** | contact_id | `contact_token`; `first_name`, `last_name`, `email`, `phone` under UC column masks |
| `silver_pii_vault` | ST (append flows) | token, attribute | contacts, customer address data, implant patients; **row filter** `fn_pii_vault_filter(pii_class)` |
| `silver_lot` | MV | lot_id | MCH1 + MES order + worst CoA result |
| `silver_genealogy` | MV | consumption_id | component lot → assembly lot |
| `silver_serial` | MV | serial_number | UDI validated: GTIN-14 check digit + parsed `(11)(17)(10)(21)`; invalid GTINs kept with `udi_valid = false` |
| `silver_delivery_serial` | MV | delivery_id, serial_number | serial rows deduplicated; ship-to customer version **point-in-time** (ship date between `__START_AT` and `__END_AT`) |
| `silver_asset` | MV | asset_id | `orphan = true` when the serial is unknown to SAP / MES |
| `silver_implant` | MV | implant_id | `patient_token` = keyed SHA-256 of the MRN, `age_band`, `sex`; no MRN, initials or surgeon |
| `silver_case`, `silver_complaint` | MV | case_id / complaint_id | narratives redacted; complaints `linked_by` SERIAL / LOT / UNLINKED, lot resolved from the serial |
| `silver_ncr`, `silver_capa`, `silver_recall`, `silver_coa`, `silver_process_measurement` | MV | natural ids | typed QMS / MES records (recall arrays kept in silver only) |
| `silver_device_telemetry` | ST | message_id | flattened, typed, valid readings only, `dropDuplicatesWithinWatermark(message_id)` |
| `silver_quarantine` | ST (append flows) | — | `source_table, rule_name, record_json, _ingest_file, quarantined_at` |

Change Data Feed is enabled on every silver table.

## 4. Gold (`mdt_gold`) and job-written tables

Pipeline materialized views (contract items 1–19): `gold_device_trace`, `gold_lot_closure`, `gold_genealogy_edges`,
`gold_lot_summary`, `gold_quality_kpis_monthly`, `gold_complaints` (row filter `fn_region_filter(region)`),
`gold_complaint_signals`, `gold_vigilance_timeliness` (SQL), `gold_spc_points`, `gold_ncr_pareto`, `gold_device_health_daily`,
`gold_device_features_weekly`, `gold_recall_scope`, `gold_recall_affected_devices`, `gold_recall_summary`,
`gold_market_exposure`, `gold_supplier_quality`, `gold_dim_customer`, `gold_dq_quarantine_summary`,
`ref_truth_manifest`. Every gold MV is published with an explicit schema generated from `contract.json`
(`src/mdt/medallion.py: contract_ddl`), so names, types and comments are the contract. Arrays never reach gold app
datasets (comma-separated `*_list` / `*_ids` / `*_lots` strings instead).

Job-written tables (items 20–29; plain Delta, never pipeline datasets): ML risk / history / metrics / importance /
lead time (DATA-ADV), streaming alerts + stream progress (DATA-ADV), `dq_expectation_results`, `dq_test_results`,
`dq_table_inventory` (`src/jobs/verify.py`). Governance tables in `mdt_gov`: `region_access`, `pii_readers`
(`governance_bootstrap`), classification / policy inventories, grant plan, audit events, GDPR erasure log (DATA-ADV).

## 5. Keys and joins (ER summary)

```
SAP KNA1 ──customer_id── silver_customer (SCD2) ──point-in-time── silver_delivery_serial ──serial_number──┐
Salesforce Account ──customer_id── silver_account ──install_account_id── silver_asset / silver_implant ───┤
MES serial_assignment ── silver_serial (serial_number, lot_id = finished lot, udi_di = GTIN-14) ──────────┼── gold_device_trace
MES genealogy ── silver_genealogy ── gold_lot_closure (upstream_lot_id, downstream_lot_id, depth, path) ──┘      │
SAP MCH1 + MES orders + CoA ── silver_lot ── gold_lot_summary (lot_id) ─────────────────────────────────────────┤
QMS complaints ── silver_complaint (serial_number → lot_id) ── gold_complaints / gold_complaint_signals ─────────┤
QMS recalls (scope_lots, trigger_component_lots, scope_firmware) ── gold_recall_scope / _affected_devices ───────┘
IoT telemetry ── silver_device_telemetry (serial_number, event_ts) ── gold_device_health_daily ── features_weekly
```

The declared logical foreign keys (`relationships` in `contract.json`, unit-tested against real columns) include
device → lot (`finished_lot_id → gold_lot_summary.lot_id`), device → customer, closure / edges → lots, lots →
suppliers, complaints → device / lot / recall, recall scope / affected devices → recall, device and customer, and
health / features / risk / alerts → device.

## 6. Genealogy

- Bill of materials depth 2–3: purchased lots (ROH: cells `CL-*`, titanium `TI-*`, MCUs, PCBs, sensors, motors,
  housings, pouches …) → sub-assemblies (HALB: battery packs `BP-yy-nnnn`, PCBAs and BMS boards `PCB-yy-nnnn`, pump
  mechanisms `PM-yy-nnnn`, machined trays `MT-yy-nnnn`) → finished lots (FERT `FL-<code>-yy-nnnn`). Example
  depth 3: MCU lot → BMS board → battery pack → finished IP400 lot.
- `gold_lot_closure` (`src/mdt/genealogy.py`): iterative self-join of the direct edges up to depth 6, one row per
  (upstream, downstream) pair with the shortest path (`depth`, `path` like `CL-24117>BP-26-0031>FL-IP400-26-0141`)
  plus a depth-0 self row for every lot. Blast radius of a component lot = its closure rows with
  `downstream_material_type = 'FERT'`; affected devices = serials of those finished lots.
- Recall scope gap (`gold_recall_scope`): QMS-declared `scope_lots` vs the closure of `trigger_component_lots` →
  `MATCH`, `MISSED_BY_QMS` (genealogy finds it, QMS did not list it) or `OVER_SCOPED`. Firmware field actions are
  scoped by firmware (`scope_basis = FIRMWARE`) and have no lot rows.

## 7. SCD Type 2 customers

`silver_customer` keeps one row per version with `__START_AT` / `__END_AT` (timestamps from `CHANGED_AT`); a `D`
change closes the current version. Shipments join the version valid at noon of the ship date, so a device shipped to
`C100245` before 2026-06-15 carries Ireland and one shipped after carries the Netherlands. `gold_dim_customer` is the
current version (`__END_AT IS NULL`) with its version count.

## 8. PII, PHI and policies

| Data | Where it lives | Control |
|---|---|---|
| Contact names / e-mail / phone | `silver_contact` | column masks `fn_mask_name`, `fn_mask_email`, `fn_mask_phone` |
| Contact, customer address and patient identifiers | `silver_pii_vault` | row filter `fn_pii_vault_filter(pii_class)` |
| Patient MRN | bronze + vault only | `patient_token = sha2(secret('<scope>','pii-token-key') || '|' || MRN)` |
| Complaints by region | `gold_complaints` | row filter `fn_region_filter(region)` |

The functions (`src/sql/governance/bootstrap.sql`) show a clear value / row to members of `mdt_global_quality` or
`mdt_privacy_officers` or to principals listed in `mdt_gov.pii_readers` / `mdt_gov.region_access` (seeded with the
deployer and the app's service principal). GDPR erasure deletes the subject from `bronze_sf_contact`,
`silver_contact` and `silver_pii_vault`; every streaming reader of `bronze_sf_contact` uses `skipChangeCommits`.

## 9. Planted signals (truth manifest `mdt_gold.ref_truth_manifest`)

S1 battery cell lot `CL-24117` → 4 pack lots → 9 IP400 + 1 VT3 lots, ~1,800 units, ~9 % fail with battery sag,
`RCL-2026-007` misses `FL-VT3-26-0018` · S2 PP20 `IE1-L2` SEAL temperature drift (SPC first violation late August,
LEAK-SEAL complaint signal mid-October) · S3 CM7 firmware 3.8.0 false lead-off alarms (FIRMWARE_RELATED) · S4 Ti bar
lot `TI-5531` concession → 6 TK9 lots, ~220 implanted · S5 exact data-quality traps · S6 GDPR subject
`003DEMOERASE0001` · S7 `C100245` IE → NL. `src/jobs/verify.py` + `src/sql/tests/truth_checks.sql` re-find each one
from the tables on every setup run.
