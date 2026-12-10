# Streaming alerts and the failure model (synthetic data)

Two job-written paths sit beside the SDP medallion:

- a **Spark Structured Streaming** job that turns device telemetry into health alerts within one cycle, and
- a **failure-prediction model** (MLflow 3, Unity Catalog) that scores every monitored device each week.

Both write plain Delta tables in `mdt_gold` (never pipeline datasets) and copy them to Lakebase for the app. All
thresholds come from `src/synthetic/calibration.py`, the single file of tunables.

## 1. Near-real-time cycle (`…-stream-cycle` job)

```
simulate_tick ──► landing/iot/telemetry/telemetry_tick_<start>.json.gz       (one NDJSON-gz file, next 6 h)
pipeline      ──► Auto Loader picks up only the new file → bronze → silver_device_telemetry (+ gold MVs)
telemetry_alerts_stream ──► device_health_alerts (Delta MERGE) + mdt_ops.live_device_alerts (Lakebase upsert)
                            + stream_progress
load_lakebase ──► serving_device_trace, serving_device_health_daily, serving_health_alerts, serving_stream_progress
```

The app's admin button "Advance telemetry +6 h" (`POST /api/telemetry/tick`) starts the job. Its 30-minute schedule
ships paused.

### Simulator (`src/jobs/simulate_tick.py`)

- Uses DATA-CORE's `synthetic.telemetry_sim`: the fleet file written by `generate_sources`
  (`/Volumes/<catalog>/mdt_bronze/checkpoints/sim/fleet.json.gz`) and `simulate_window(fleet, start, end,
  rng_state)`. Trajectories are a pure function of event time, so a tick continues where the 120-day history
  stopped. S1 sagging units keep losing voltage and runtime, failures and precursors keep their schedule, and the S3
  firmware state carries on.
- State lives in `mdt_bronze.sim_state`, one row per tick: window, file, message and device counts, and the PCG64
  noise-generator state before and after. The first tick starts at `as_of` (2026-12-08T00:00Z).
- The file is written next to the folder and renamed in, so Auto Loader never reads a partial file.
- A window is simulated only after it has fully elapsed in wall-clock time. Devices cannot report from the future,
  and silver would quarantine readings more than a day ahead. Once the simulated clock has caught up with the wall
  clock, a run writes nothing and logs why. From `as_of` (2026-12-08) there is one 6-hour tick available per
  elapsed 6 hours.

### Alert rules (`src/jobs/telemetry_alerts_stream.py`)

`readStream.table(mdt_silver.silver_device_telemetry)` → `withWatermark("event_ts", "12 hours")` → one stateful
aggregation per serial and **1-day tumbling window**. The aggregation also evaluates the per-event predicates (a
reading under the product's battery threshold, a reading over temperature, alarm codes by family):

| Rule (`calibration.ALERT_RULES`) | Fires when, within one device-day | `metric_value` / `threshold` | Severity |
|---|---|---|---|
| `BATTERY_SAG` | ≥ 1 reading with `battery_v` below the product threshold (at the time of writing IP400 / VT3 10.8 V, PP20 / CM7 3.30 V) | min battery_v / product threshold | HIGH |
| `BATTERY_ALARM_BURST` | ≥ 2 BATTERY-family alarms (`E-BAT-201`, `E-BAT-205`) | alarm count / 2 | HIGH |
| `LEAD_OFF_BURST` | ≥ 3 `E-LEAD-OFF` alarms | alarm count / 3 | MEDIUM |
| `OVER_TEMP` | ≥ 1 reading with `temp_c` > 42 °C | max temp_c / 42 | HIGH |
| `OCCLUSION_BURST` | ≥ 3 OCCLUSION-family alarms (`E-OCC-110`, `E-AIR-120`) | alarm count / 3 | MEDIUM |

Alarm families come from `calibration.ALARM_CODES`, so a new alarm code joins its rule without a code change.

**`foreachBatch` per micro-batch:**

1. Explode the updated windows into the rules that fire. `alert_id = sha2(serial|rule|window_start)` is
   deterministic, so a re-run produces the same ids and app triage stays attached. The finished lot is joined from
   `gold_device_trace`.
2. Delta `MERGE` into `device_health_alerts`. When a window grows, its metric, counts and last event update, while
   the first `detected_at` and `batch_id` are kept.
3. Upsert the merged rows into Lakebase `mdt_ops.live_device_alerts` with `ON CONFLICT (alert_id) DO UPDATE`.
4. `MERGE` one `stream_progress` row: `max_event_ts`, `processed_at`, `latency_sec = processed_at − max_event_ts`,
   alerts upserted. After the run, `input_rows` per batch is filled from the query's progress reports.

**Runtime choices:**

- **Output mode `update`.** Windows are emitted as they change rather than only after the watermark closes them.
  An alert appears in the same cycle as the reading that triggers it, and a day's alert keeps updating until the
  watermark passes.
- **`trigger(availableNow=True)`.** Serverless supports only this trigger. Each cycle drains what is new and stops,
  and state carries over in the checkpoint.
- **Checkpoint** `/Volumes/<catalog>/mdt_bronze/checkpoints/telemetry_alerts/`, with a marker of the source
  table's id. When the checkpoint is new, or belongs to an older incarnation of the source table (for example
  after a full refresh), the job clears it and empties the three sinks, then rebuilds them from current telemetry.
- **Server-side `foreachBatch`.** Under Spark Connect the function runs in a server-side Python worker. It
  therefore captures only plain values: rule spec, table names, SQL text, and Lakebase connection parameters with
  a credential minted on the driver.

**Event-time latency.** `latency_sec` is measured against the *simulated* event time. Ticks start at `as_of` and
catch up with the wall clock 6 h per run, so until they have caught up the figure includes the simulated clock's
lag behind the wall clock, not only processing delay. Once caught up, the latency is at most one tick window plus
the cycle's processing time.

## 2. Failure model (`…-ml-retrain` job)

### Data and label

`gold_device_features_weekly` has one row per monitored device and week ending Sunday. Its numeric features are
`mdt.features.FEATURE_COLUMNS`: trailing 7 / 28-day battery, runtime, temperature, motor-current, pressure,
lead-impedance and cell-imbalance aggregates and slopes; alarm counts; device age and days in service; lot NCR and
complaint history known before the week; upstream supplier CoA and NCR flags. Nothing is known after `week_end`.
The label `failed_next_30d` is 1 when the device's first failure complaint event falls in
`(week_end, week_end + 30 d]`.

Rows at or after a device's own failure are dropped, because a failed device is no longer at risk.

### Training (`src/jobs/train_failure_model.py`)

- **Time split.** Train on `week_end < 2026-10-01`, test on `week_end ≥ 2026-10-01`. Rows are never shuffled
  across time. Test weeks in the last 30 days before `as_of` have a censored label (the horizon is not complete).
  `roc_auc_complete_horizon` reports the test AUC on the weeks with a complete horizon.
- **Model.** sklearn `HistGradientBoostingClassifier` with native missing values (cell imbalance exists only on
  IP400 firmware 4.3.0+), early stopping and a fixed seed. Parameters are in `PARAMS` and logged to MLflow.
- **Risk bands.** These are fixed at training time and stored as model-version tags (`risk_high_threshold`,
  `risk_medium_threshold`). They are chosen on **out-of-fold** scores of the training split (5-fold `GroupKFold` by
  device), because in-sample scores of a boosted model are over-confident. HIGH is the threshold that captures 70 %
  of the training positives, raised while its out-of-fold precision is below 20 %. MEDIUM is 0.35 × HIGH. The final
  model is then fit on the whole training split. `cv_roc_auc` and `cv_precision_at_high` / `cv_recall_at_high` are
  logged with the train metrics.
- **MLflow 3.** The run goes to `--experiment-path` (the bundle's experiment) with parameters, train and test
  metrics, a signature and an input example. The model is logged with the sklearn flavor (`pyfunc_predict_fn =
  predict_proba`) and registered with `mlflow.set_registry_uri("databricks-uc")` as
  `<catalog>.mdt_gold.device_failure_model`, alias `champion`.
- **Tables.** Merged by key, so the history of versions is kept:
  - `ml_model_metrics` for train and test: `roc_auc`, `pr_auc`, `brier`, `log_loss`, `prevalence`, `rows`,
    `positives`, `high_rate`, `precision_at_high`, `recall_at_high`, and the thresholds;
  - `ml_feature_importance`: permutation importance on the test split, as the mean ROC-AUC decrease over
    5 repeats.

### Scoring (`src/jobs/score_failure_risk.py`)

- Loads `@champion` and its band thresholds, then scores every at-risk week.
- `device_failure_risk_history` holds the champion's weekly scores.
- `device_failure_risk` holds each device's latest week. It adds `has_failed`, `first_high_risk_week` and
  `top_drivers`, a JSON array of up to three `{feature, value, direction}`. Each feature gets a robust z-score
  against its product's training-split median and IQR. The z-score is signed by the feature's risk direction (the
  sign of its Spearman correlation with the label) and weighted by the champion's permutation importance. The top
  three positive contributions are reported. `direction` says whether the value is above (`high`) or below (`low`)
  the product median. The heuristic explains the score. It does not decompose it the way SHAP would.
- `ml_lead_time` has one row per failed device: the first HIGH week strictly before the failure, `lead_days` =
  failure date − that week, and `s1_affected`. A device counts as S1-affected when its finished lot is downstream
  of the S1 cell lot in `gold_lot_closure`.

### Targets (CONTRACT §3) and how they are measured

| Target | Measured as |
|---|---|
| Test ROC-AUC ≥ 0.80 | `ml_model_metrics` (`split = 'test'`, `metric = 'roc_auc'`) for the champion version |
| ≥ 60 % of S1 units that failed were HIGH ≥ 7 days before their complaint | `ml_lead_time` where `s1_affected`: share with `lead_days ≥ 7`. `lead_days` counts to the **failure (event) date**, which is on or before the complaint date, so this is the stricter reading. |
| Median lead time ≥ 14 days | median `lead_days` over the S1 failed units flagged HIGH before failure |

`score_failure_risk` logs the S1 figures as metrics on the champion's MLflow run
(`s1_pct_high_7d_before_failure`, `s1_median_lead_days`).

Some S1 failures fall in the training period, so their lead times are partly in-sample. The test-split AUC is the
out-of-sample measure.

## 3. Lakebase copies

`load_lakebase` copies the job tables to Lakebase as `serving_<dataset>`. `stream-cycle` reloads `device_trace`,
`device_health_daily`, `health_alerts` and `stream_progress`. `ml-retrain` reloads `failure_risk`,
`model_metrics`, `feature_importance` and `lead_time`. Each table is COPYed into `serving_<name>__staging`,
indexed, and all staged tables are swapped in one transaction. `live_device_alerts` is written directly by the
stream job, so it is current before the serving copies reload.

## 4. Measured on the hosted install (2026-12-09, synthetic data)

| Item | Value |
|---|---|
| Training rows / positives (train · test) | 37,796 / 341 · 57,065 / 291 |
| Test ROC-AUC (target ≥ 0.80) | 0.9285 (0.9234 on complete-horizon weeks); out-of-fold train AUC 0.9569 |
| HIGH band | score ≥ 0.4393: test precision 0.90, recall 0.67 |
| S1 failed units HIGH ≥ 7 days before failure (target ≥ 60 %) | 94.1 % of 153 |
| Median lead of flagged S1 units (target ≥ 14 days) | 24 days |
| Initial alert build (2.67 M readings) | 2,197 alerts in 1 micro-batch: BATTERY_SAG 1,171 · BATTERY_ALARM_BURST 1,018 · LEAD_OFF_BURST 8 |
| One stream cycle (+6 h, 5,834 readings) | about 10–11 min end to end: simulate 8 s, pipeline about 4 min, alerts 3–4 min, Lakebase reload 18 s |

These come from `ml_model_metrics` (model v1), `ml_lead_time`, `device_health_alerts` and `stream_progress`. Re-read
those tables after a rebuild rather than trusting this table.
