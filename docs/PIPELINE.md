# Pipeline — Lakeflow Spark Declarative Pipelines medallion

Pipeline `${app_name}-medallion` (`resources/mdt.pipeline.yml`): serverless, triggered, `root_path: src`, source
glob `src/pipeline/transformations/**`, modern Python API (`from pyspark import pipelines as dp`). Datasets are
published by fully qualified names from the configuration `mdt.catalog`, `mdt.bronze`, `mdt.silver`, `mdt.gold`,
`mdt.gov`, `mdt.landing`, `mdt.secret_scope` (`src/mdt/medallion.py: conf`). The event log is published to
`mdt_gold.pipeline_event_log`.

| Layer | File | Datasets |
|---|---|---|
| bronze | `bronze/bronze_sources.py` | 21 Auto Loader streaming tables + 4 reference MVs |
| silver | `silver/silver_master.py` | quarantine target, material, supplier, customer (SCD2), account, contact (SCD1 + masks), PII vault |
| silver | `silver/silver_manufacturing.py` | CoA, lot, genealogy, serial (UDI), process measurements |
| silver | `silver/silver_commercial.py` | delivery serials (point-in-time), assets, implants (tokenized), cases |
| silver | `silver/silver_quality.py` | complaints, NCRs, CAPAs, recalls |
| silver | `silver/silver_telemetry.py` | device telemetry (validated, deduplicated) |
| gold | `gold/gold_trace.py` | genealogy edges + closure, device trace, lot summary, dim customer (+ private views) |
| gold | `gold/gold_quality.py` | complaints (row filter), complaint signals, SPC, NCR Pareto, KPIs, supplier quality |
| gold | `gold/gold_recall.py` | recall scope, affected devices, recall summary, market exposure |
| gold | `gold/gold_telemetry_dq.py` | device health daily, features weekly, quarantine summary, truth manifest |
| gold | `gold/gold_vigilance_timeliness.sql` | **SQL dataset:** vigilance reporting timeliness (MDR / MIR) per month × product × region, with SQL expectations (`vigilance_report_type_known` warn, `vigilance_month_present` drop, `vigilance_counts_add_up` fail) |

Library code (pure PySpark, unit-tested offline): `src/mdt/udi.py`, `genealogy.py`, `spc.py`, `signals.py`,
`features.py`, `dq.py`, `tokenize.py`, `medallion.py`.

## Ingestion (Auto Loader)

- `cloudFiles.format` csv / json / parquet; `cloudFiles.schemaEvolutionMode = addNewColumns`;
  `rescuedDataColumn = _rescued_data`; the pipeline manages schema location and checkpoints.
- CSV: `header = true`, `cloudFiles.inferColumnTypes = false` (bronze keeps SAP / QMS values as landed strings —
  leading zeros of GTINs and serials survive; silver types them).
- JSON: `cloudFiles.inferColumnTypes = true` with schema hints for identifiers (`Id`, `CaseNumber`,
  `Patient_MRN__c`, `serial_number` … as STRING) and for the telemetry metric types (`metrics.battery_v DOUBLE` …).
- Telemetry schema evolution: `metrics.cell_imbalance_mv` first appears in the 2026-10-01 files (IP400 firmware
  4.3.0). It is not hinted; Auto Loader adds it (`addNewColumns`) and silver reads it through
  `get_json_object(to_json(metrics), '$.cell_imbalance_mv')`, so silver stays valid whether or not the field exists.
- Every bronze table adds `_ingest_file` (`_metadata.file_path`), `_ingest_ts`, `_source_system`.

## Expectations catalogue (`src/mdt/dq.py: RULES`)

Rules are named `<entity>_<rule>`, written null-safe (`coalesce((rule), false)`) so the expectation and the
quarantine flow agree row for row. `drop` = `expect_all_or_drop` + quarantine; `flag` = `expect_all` (row kept) +
quarantine copy; `warn` = `expect_all` only.

| Entity | Rules (action) |
|---|---|
| material | `material_id_not_null`, `material_type_valid` (drop); `material_fert_gtin_valid` (flag) |
| supplier | `supplier_id_not_null` (drop) |
| customer | `customer_id_not_null`, `customer_type_valid`, `customer_country_valid` (drop) |
| account | `account_id_not_null` (drop); `account_country_valid` (flag) |
| contact | `contact_id_not_null`, `contact_account_not_null` (drop) |
| lot | `lot_id_not_null`, `lot_material_not_null` (drop) |
| genealogy | `genealogy_ids_not_null`, `genealogy_no_self_loop`, `genealogy_qty_positive` (drop) |
| serial | `serial_number_not_null`, `serial_lot_not_null` (drop); `serial_udi_check_digit` (flag — 25 planted) |
| delivery serial | `delivery_serial_not_null` (drop) |
| asset / implant / case | `asset_serial_not_null`, `implant_serial_not_null`, `implant_date_not_null`, `case_id_not_null` (drop) |
| complaint | `complaint_id_not_null`, `complaint_failure_mode_not_null` (drop); `complaint_event_before_received` (warn — 10 planted) |
| NCR / CAPA / recall / CoA | `ncr_id_not_null`, `capa_id_not_null`, `recall_id_not_null`, `coa_result_valid` (drop) |
| process measurement | `measurement_value_not_null`, `measurement_spec_consistent` (drop) |
| telemetry | `telemetry_serial_registered` (300), `telemetry_event_time_parsed`, `telemetry_event_time_not_future` (60), `telemetry_battery_v_range` (120) (drop) |

The future-time rule is `event_ts <= greatest(as_of, current_timestamp()) + INTERVAL 1 DAY`: the 60 planted readings
carry the 2036 NTP-rollover timestamp, and live 6-hour ticks after `as_of` stay valid.

## Quarantine

`silver_quarantine` is a streaming table fed by one append flow per entity (`quarantine_<entity>`): the bronze stream
is prepared exactly like the silver dataset, and every failed `drop` / `flag` rule yields one row
(`source_table, rule_name, record_json, _ingest_file, quarantined_at`). `gold_dq_quarantine_summary` counts them per
source table and rule. Expectation pass / fail counts per update are copied from the event log to
`mdt_gold.dq_expectation_results` by `verify`.

## Telemetry: validation before the watermark

`telemetry_validated` (temporary view) flattens the nested message, joins the serial registry
(`silver_serial`, stream–static) and drops invalid readings with the expectations above; only then does
`silver_device_telemetry` apply `withWatermark("event_ts", "2 days").dropDuplicatesWithinWatermark(["message_id"])`.
A far-future event time therefore never advances the watermark. Changing the dedup keys needs a full refresh of
`silver_device_telemetry` (`full_refresh_selection`).

## CDC

- `silver_customer`: `dp.create_auto_cdc_flow(keys=[customer_id], sequence_by=changed_at, stored_as_scd_type=2,
  apply_as_deletes="change_type = 'D'", track_history_except_column_list=[changed_at])` from the KNA1 change files.
- `silver_contact`: AUTO CDC SCD Type 1 keyed by `contact_id`, sequenced by `LastModifiedDate`, soft deletes applied;
  the target schema carries the column masks. Its source reads `bronze_sf_contact` with `skipChangeCommits`, as do
  the PII-vault and quarantine flows (GDPR erasure deletes rows in bronze).

## Tokenization

`src/mdt/tokenize.py`: `sha2(concat(secret('<mdt.secret_scope>', 'pii-token-key'), '|', value), 256)` — the SQL
`secret()` function runs inside the pipeline, so the key never appears in code, configuration or logs. `verify`
proves the tokens are keyed (`gov.keyed_tokens`: every vault MRN token equals the keyed hash and none equals an
unkeyed one).

## Gold analytics (one definition each, in `src/mdt`)

- **SPC** (`spc.py`): daily X-bar per (plant, line, step, parameter); center line and sigma from the first 90 days
  of the series; Western Electric rule 1 (beyond 3 sigma), rule 2 (9 on one side), rule 3 (6 trending);
  `first_violation_date` per series.
- **Complaint signals** (`signals.py`): weekly observed vs expected (trailing baseline rate x installed base, weeks
  w-30..w-5), Poisson z, 8-week windowed CUSUM; signal = observed >= 3 and z >= 3 and CUSUM >= 4. Lot concentration
  = complaints of the top 3 lots / (complaints + 15) over the trailing 8 weeks (the pseudo-count keeps a handful of
  complaints from looking lot-concentrated), firmware concentration = share of the top firmware. Classification:
  FIRMWARE_RELATED (firmware >= 0.80 and lot < 0.25), LOT_RELATED (lot >= 0.25), else DIFFUSE. The first signal week
  of a series can still be DIFFUSE while evidence is thin; `verify` asserts the latest signal week and >= 80 % of the
  signal weeks (S1 LOT_RELATED, S3 FIRMWARE_RELATED).
- **Device health / features** (`features.py`): daily aggregates + OK / WATCH / ALERT; weekly features with trailing
  7 / 28-day windows and slopes; label `failed_next_30d`; nothing after `week_end` enters a feature.
- **Monitored fleet**: exactly 6,000 devices report telemetry (`dq.monitored_fleet`). The generator only enrols
  devices that are installed by 2026-12-04 and have not failed by 2026-08-12, and a monitored device can fail only
  after it has reported for two days.

## Running

```bash
databricks bundle deploy -t new_workspace -p DEFAULT
# setup subset owned by the data layer: policies + mapping tables, landing files, full-refresh medallion
databricks bundle run setup -t new_workspace -p <profile> --only governance_bootstrap,generate_sources,pipeline
# incremental update (e.g. after simulate_tick appended a telemetry file)
databricks pipelines start-update <pipeline_id> -p DEFAULT
# full refresh of selected tables (e.g. after changing dedup keys)
databricks pipelines start-update <pipeline_id> --full-refresh-selection main.mdt_silver.silver_device_telemetry -p DEFAULT
```

Poll the update (`databricks pipelines get-update <pipeline_id> <update_id>`), not the pipeline state; on failure read
`error.exceptions[0].message` from `list-pipeline-events`. `governance_bootstrap` must have run before the first
update (masks and row filters reference its functions). After the medallion: `verify` (contract, DQ, truth,
governance, Lakebase parity) and `python3 scripts/refresh_snapshot.py` (bundled app snapshot) /
`--check` (contract vs live tables).
