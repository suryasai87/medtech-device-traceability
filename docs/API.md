# API — MedTech Device Traceability app (synthetic data)

FastAPI monolith (`app/app.py`), all endpoints under `/api`, JSON. OpenAPI at `/api/docs`. Owner: BACKEND.
Contract: `CONTRACT.md` §10 (this file documents the implemented payloads, including the additive fields).

## Conventions

- **Read envelope** (every read): `{"data": <payload>, "source": "lakebase"|"warehouse"|"snapshot", "as_of": iso,
  "notes": [str]}`. `source` is the most degraded tier that answered any part of the payload; `notes` say why a tier
  was skipped. `as_of` is the contract's snapshot date for `snapshot`, else now. **Reads never answer 500**: a failure
  degrades to the snapshot (or an empty payload) with a note. Client errors on reads: 400 (bad parameter), 403
  (admin-only read), 404 (unknown dataset / serial / lot / recall).
- **Errors**: `{"detail": str, "code": str, ...extra}`. Write order: **400** validation → **503** store down / not set up
  (`store_unavailable`; "run the setup job" when a table or partial UNIQUE index is missing) or a dependency not
  configured (`job_not_configured`, `signing_key_missing`) → **403** (not signed in, not an admin, identity mismatch,
  `job_permission` when the Jobs API answers 401/403) → **404** → **409** (rule conflict; `code` names it).
- **Tiers**: Lakebase `mdt_ops.serving_<dataset>` → SQL warehouse gold (`<catalog>.mdt_gold.*`, Statement Execution
  API, `wait_timeout` 30 s) → bundled snapshot `app/mdt/data/snapshot/<name>.json.gz`. Per-tier circuit breaker
  (60 s) and per-table marks (SQLSTATE 42xxx / `TABLE_OR_VIEW_NOT_FOUND` mark one table, not the tier).
- **Identity**: `X-Forwarded-Email` (Apps proxy); locally `MDT_LOCAL_USER` or the CLI profile's user. Admins =
  `MDT_PLATFORM_ADMINS` (bootstrap, not revocable) ∪ active `app_admin` rows (10 s cache).
- Rows are objects keyed by contract column names with typed values (DATE `YYYY-MM-DD`, TIMESTAMP naive-UTC ISO).

## Platform

| Endpoint | Payload |
|---|---|
| `GET /api/health[?probe=1]` | `{status, version, as_of, tiers:{lakebase:{ok,reason,configured,circuit,missing_tables}, warehouse:{…}, snapshot:{ok,tables}}, store:{ok,reason,missing,unique_indexes}, contract:{datasets,as_of}, bindings:{ok, problems}, config}` (not enveloped). Probes a tier the first time it is asked. |
| `GET /api/me` | `{email, display_name, is_admin, admin_source: "bootstrap"|"delegated"|null, signed_in, origin, user_token}` (not enveloped) |
| `GET /api/platform/resources` | `[{group, items:[{label, kind, url, detail}]}]` — built from env + workspace host at request time; url `null` without a host |
| `GET /api/data-model` | er-data-model payload: `{title, catalog, schemas[], lakebase{schema,database,project,tier}, tables[], domains[], relationships[], primary_keys{}, architecture{nodes[], edges[]}, contract{}, counts{}, synthetic}`. Each table: `{name, table:"<schema>.<name>", dataset, schema, full_name, layer (bronze/ref/silver/gold/gov/lakebase), lane (bronze/silver/gold/ml/gov/lakebase), store (uc/lakebase), comment, columns[{name,type,comment}], primary_key, primary_key_source, row_count, row_count_source, domain, source_system?}` |
| `GET /api/ds` | allow-list: `[{name, layer, table, domain, filters, serve_lakebase, snapshot, primary_key, columns}]` |
| `GET /api/ds/{dataset}?<col>=<v>&limit=` | rows; filters on declared `filters` ∪ primary-key columns only (else 400); default limit 2,000 (note when cut), max 60,000 |

## Admin (admin only → 403 otherwise)

| Endpoint | Payload |
|---|---|
| `GET /api/admins` | `{admins:[{email, source, revocable, granted_by, granted_at, reason}], me, can_manage, store_note}` |
| `POST /api/admins {email, reason}` | 201 `{admin}` · 400 · 503 · 403 · 409 already admin |
| `DELETE /api/admins/{email}?reason=` | `{revoked}` · 409 bootstrap admin / last admin · 404 not a delegated admin |
| `GET /api/audit?limit=` | `audit_log` rows newest first (`{id, at, actor, action, target, detail}`) |
| `GET /api/admin/jobs` | `[{job, label, job_id, name, url, note, runs:[{run_id, state, life_cycle_state, result_state, state_message, started_at, ended_at, duration_s, trigger, url}]}]` for setup / stream_cycle / ml_retrain / gdpr_erasure |
| `GET /api/directory/workspace-users?q=` | `{users:[{email, display_name}], reason}` — SCIM `users.list` as the app SP (`"`/`\` stripped); never fails (empty + reason) |
| `POST /api/admin/reset-demo {reason}` | `{deleted:{table:n}, total, kept:["app_admin","audit_log"], reason, by}` — clears triage, investigations (+devices, signatures), GDPR requests |

## Pages

| Page | Endpoint → `data` |
|---|---|
| Command Center | `GET /api/overview` → `{kpis:{units_in_market, monitored_devices, complaints_12m, complaints_per_1k, reportable_12m, open_capas, open_field_actions, high_risk_devices, open_alerts}, monthly:[per month × product: sums + recomputed first_pass_yield, complaints_per_1k_installed, reports_on_time_pct, avg_capa_cycle_days], signals:[latest row of every series that signalled], recalls, market:[per country], suppliers:[top 5], as_of, window, definitions}` |
| Device Trace | `GET /api/trace/search?q=` (serial prefix, GS1 UDI, lot id; ≥ 2 chars) → `{query, kind:"text"|"udi", udi, results:[{serial_number, product_code, finished_lot_id, lifecycle_status, country_code}] (≤ 20), ms}` |
| | `GET /api/trace/device/{serial or GS1 UDI}` → `{device, udi, risk (+drivers[] parsed from top_drivers), lot, upstream:[lot_closure rows where downstream = the finished lot, + material_desc, supplier_name, coa_status, batch_status, ncr_count], complaints, alerts (same rows as the alert feed), health (≤ 30 days), recalls:[recall_affected_devices + title, classification, action_type, status, initiated_date], timeline:[{ts, kind, title, detail}], lookup_ms}` — kinds MANUFACTURED, SHIPPED, INSTALLED, IMPLANTED, ALERT, COMPLAINT, RECALL, RISK, TELEMETRY |
| Lot Genealogy | `GET /api/genealogy/search?q=` → `[{lot_id, material_id, material_desc, material_type, product_code, supplier_name, batch_status, coa_status}]` |
| | `GET /api/genealogy/{lot_id}?direction=both|up|down` → `{lot, direction, nodes:[lot_summary fields + depth (neg = upstream)], edges:[{from: component_lot_id, to: assembly_lot_id, qty, consumed_date}], counts:{upstream, downstream, finished_lots}, ms}` (≤ 250 nodes) |
| Quality Signals | `GET /api/signals/spc/catalog` → `[{plant_id, line_id, product_code, step, parameter, uom, points, violations, first_violation_date, first_sample, last_sample, lsl, usl, center_line}]` (most violations first) |
| | `GET /api/signals/spc?plant_id&line_id&step&parameter` → `{series:{…limits, first_violation_date}, points:[spc_points], violations:[{sample_date, mean_value, rules}], lead:{first_violation_date, first_signal_week, failure_mode_code, classification, lead_days, lead_weeks}|null}`; missing params pick the matching series with the most violations (note) |
| | `GET /api/signals/complaints[?only_signals=true]` → one row per (product_code, failure_mode_code): the latest **signalling** week when the series ever signalled (else its latest week), + `signal_weeks`, `last_week`, `active` (latest week signals); signalled series first, earliest first signal first · `GET /api/signals/complaints/series?product_code&failure_mode_code` → weekly rows |
| | `GET /api/signals/ncr-pareto?plant_id&product_code` → `{pareto:[{defect_code, ncr_count, qty_affected, share_pct, cum_pct}], monthly:[ncr_pareto rows], filters}` · `GET /api/signals/suppliers` → supplier_quality (HIGH first) |
| Predictive Failure | `GET /api/predictive/summary` → `{champion:{model_name, model_version, source}, metrics:[rows of the champion version], metric_map:{split:{metric:value}}, importance, lead_time:{summary:{failed_devices, with_lead, median_lead_days, pct_lead_ge_7d, pct_lead_ge_14d, s1_failed, s1_median_lead_days, s1_pct_high_ge_7d}, rows}, distribution:[{risk_band, product_code, devices}], versions}` · `GET /api/predictive/devices?risk_band&product_code&limit` → failure_risk rows by score (+ drivers[]) |
| Live Telemetry | `GET /api/telemetry/alerts?status=open|all&severity&product_code&limit` → `{alerts:[device_health_alerts columns + triage_state (OPEN/ACKNOWLEDGED/ESCALATED/DISMISSED), triage_decision, triage_note, triage_actor, triage_at], counts:{total, open, by_state, open_by_severity, open_by_rule, open_by_product}, filters, live_table, ms}`; open = OPEN ∪ ACKNOWLEDGED |
| | `POST /api/telemetry/alerts/{alert_id}/triage {decision, note}` → 201 `{triage, alert_id, triage_state, note}`; DISMISS needs a note; 404 unknown live alert; 409 `alert_closed` / `duplicate_decision` |
| | `GET /api/telemetry/stream` → `{progress:[stream_progress, newest 20], last_event_ts, batches, avg_latency_sec, job:{run_id, state, started_at, …}|null}` · `POST /api/telemetry/tick` (admin) → 202 `{job, job_id, run_id, run_page_url}` · `GET /api/telemetry/device/{serial}` → `{device, health, risk, alerts, counts}` |
| Recall Impact | `GET /api/recall/list` → recall_summary (newest first) · `GET /api/recall/{recall_id}` → `{summary, scope, scope_gap:{missed_lots, over_scoped_lots, units_missed, units_in_field_missed, devices_outside_qms_scope}, by_status:[{lifecycle_status, units}], by_country:[{country_code, region, units}], by_customer:[{customer_id, customer_name, country_code, units, installed, implanted, patients}] (top 50), devices (≤ 500, outside-QMS first), devices_total, patients}` |
| | `POST /api/recall/simulate {lot_ids}` → `{trigger_lots, finished_lots:[{lot_id, product_code, units}], units, by_status, by_country, by_product, customers, countries, patients, complaints, devices (≤ 500), devices_truncated, scope_hash, compute_ms, sql_ms}` |
| | `GET /api/recall/investigations` · `POST /api/recall/investigations {title, trigger_lot_ids, hazard_class, rationale}` → 201 `{investigation, devices}` (400 `empty_scope`) · `GET /api/recall/investigations/{id}` → `{investigation, signatures:[… + seal, seal_verified], devices (≤ 500), device_count, drift:{checked, source, current_scope_hash, current_units, drifted}}` |
| | `POST /api/recall/investigations/{id}/sign {meaning, reason, confirm_email, scope_hash, waive_two_person?}` → 201 `{signature (+seal), investigation, replayed:false}` or 200 replay; 403 `signature_identity_mismatch` / `waiver_requires_admin`; 503 `signing_key_missing`; 409 `already_approved` / `investigation_closed` / `stale_scope` (+`current_scope_hash`) / `two_person_rule` |
| | `POST /api/recall/investigations/{id}/rescope {reason}` → `{investigation, devices, changed}` (status back to DRAFT) · `GET /api/recall/investigations/{id}/notifications.csv` → customer-level CSV, contact columns `[masked]` |
| Pipeline & DQ | `GET /api/pipeline/overview` → `{layers:[{layer, tables, rows}], tables, expectations (latest per dataset × expectation), quarantine, tests (latest run), test_summary, last_test_run, last_update, pipeline:{pipeline_id, name, state, latest_update}|null}` · `GET /api/pipeline/quarantine?source_table=` → `{source_table, rows:[{source_table, rule_name, record (PII-masked), _ingest_file, quarantined_at}], masked}` (warehouse only, ≤ 50) |
| Governance | `GET /api/governance/overview` → `{classification, policies, grant_plan, personas:[{id, name, description, group, access:{area: LEVEL | {level, note}}, uses}], areas, levels, controls:[{id, framework, reference, title, description, implementation, evidence, where[], status, limitation?}], grants_note, disclaimer}` |
| | `GET /api/governance/lineage?table=` → `{table, source:"uc"|"declared", upstream:[{name, type, depth, to?}], downstream:[{name, type, depth, from?}], entity_kinds, tables:[full names for the selector], note}` |
| | `GET /api/governance/audit` → `{uc:[uc_audit], app:[audit_log]}` · `GET /api/governance/policy-check` → `{query, queries:{regions, contacts}, enforced_by, app:{principal, ok, reason, rows_by_region:[{region, rows}], total_rows, contact_sample, contacts_ok, errors}, user:{same}, comparison}` |
| | `GET /api/governance/gdpr-requests` → gdpr_request rows (+ `run`) · `POST /api/governance/gdpr-requests {subject_type:"CONTACT", subject_id, request_type:"ERASURE", reason}` (admin) → 201 `{request}` (409 `request_open`) · `POST /api/governance/gdpr-requests/{id}/apply` (admin) → 202 `{request (APPLYING, job_run_id), run}` (409 `not_requested`) |

## Local run

`scripts/run_local.sh` (port 8850, profile `DEFAULT`, ids from `databricks bundle summary`; `MDT_TIERS=snapshot` to
force the snapshot). Tests: `uv run --no-project --python 3.11 --with-requirements app/requirements.txt --with
pytest==8.4.2 --with httpx==0.28.1 python -m pytest tests/app` (run `tests/app` in its own pytest process — `app/mdt`
and `src/mdt` share the package name `mdt`).
