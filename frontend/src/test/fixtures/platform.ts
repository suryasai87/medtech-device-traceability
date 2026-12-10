// Fixtures for the FRONTEND-PLATFORM pages, shaped like CONTRACT §10 payloads (envelope `data`). Synthetic values only;
// people use example.com addresses and the workspace host is a placeholder domain.
const HOST = "https://workspace.example";

export const ME_ADMIN = { email: "lead@example.com", display_name: "Lead", is_admin: true, admin_source: "deployer" };
export const ME_USER = { email: "analyst@example.com", display_name: "Analyst", is_admin: false, admin_source: null };

export const HEALTH = {
  status: "degraded", version: "0.1.0",
  tiers: { lakebase: { ok: false, reason: "Lakebase unreachable" }, warehouse: { ok: true, reason: null }, snapshot: { ok: true, tables: 31 } },
};

// GET /api/platform/resources → [{group, items:[{label, kind, url, detail}]}]
export const RESOURCES = [
  { group: "Databricks App", items: [{ label: "App", kind: "app", url: `${HOST}/apps/medtech-device-traceability`, detail: "medtech-device-traceability" }] },
  { group: "Unity Catalog", items: [
    { label: "Catalog", kind: "catalog", url: `${HOST}/explore/data/main`, detail: "main" },
    { label: "Gold", kind: "schema", url: null, detail: "main.mdt_gold" },
    { label: "Unsafe", kind: "schema", url: "javascript:alert(1)", detail: "never a link" },
  ] },
  { group: "Pipelines & jobs", items: [{ label: "Medallion pipeline", kind: "pipeline", url: `${HOST}/pipelines/abc-123`, detail: "medtech-device-traceability-medallion" }] },
  { group: "Empty group", items: [] },
];

// GET /api/pipeline/overview → {layers, tables, expectations, quarantine, tests, last_update}
export const PIPELINE = {
  layers: [
    { layer: "silver", tables: 20, rows: 3_190_000 },
    { layer: "bronze", tables: 23, rows: 3_350_000 },
    { layer: "gold", tables: 29, rows: 160_000 },
    { layer: "gov", tables: 7, rows: 4_200 },
  ],
  tables: [
    { full_name: "main.mdt_bronze.bronze_iot_telemetry", layer: "bronze", source_system: "IoT", table_type: "STREAMING_TABLE", rows: 2_909_000, last_modified: "2026-12-08T06:00:00Z", comment: "Connected-device telemetry (synthetic)." },
    { full_name: "main.mdt_silver.silver_serial", layer: "silver", source_system: "MES", table_type: "MATERIALIZED_VIEW", rows: 52_000, last_modified: "2026-12-08T06:05:00Z", comment: "Validated UDI per serial." },
    { full_name: "main.mdt_gold.gold_device_trace", layer: "gold", source_system: "", table_type: "MATERIALIZED_VIEW", rows: 52_000, last_modified: "2026-12-08T06:09:00Z", comment: "One row per device." },
  ],
  expectations: [
    { update_id: "u-old", update_ts: "2026-12-07T06:00:00Z", dataset: "silver_serial", expectation: "serial_udi_valid", passed_records: 51_990, failed_records: 10, pass_rate: 0.9998 },
    { update_id: "u-new", update_ts: "2026-12-08T06:00:00Z", dataset: "silver_serial", expectation: "serial_udi_valid", passed_records: 51_975, failed_records: 25, pass_rate: 0.99952 },
    { update_id: "u-new", update_ts: "2026-12-08T06:00:00Z", dataset: "silver_device_telemetry", expectation: "telemetry_known_serial", passed_records: 2_880_000, failed_records: 300, pass_rate: 0.99990 },
    { update_id: "u-new", update_ts: "2026-12-08T06:00:00Z", dataset: "silver_lot", expectation: "lot_id_not_null", passed_records: 1_460, failed_records: 0, pass_rate: 1 },
  ],
  quarantine: [
    { source_table: "main.mdt_bronze.bronze_mes_serial_assignment", source_system: "MES", rule_name: "serial_udi_valid", rejected_records: 25, first_seen: "2026-12-08T06:00:00Z", last_seen: "2026-12-08T06:00:00Z" },
    { source_table: "main.mdt_bronze.bronze_iot_telemetry", source_system: "IoT", rule_name: "telemetry_known_serial", rejected_records: 300, first_seen: "2026-12-08T06:00:00Z", last_seen: "2026-12-08T06:00:00Z" },
    { source_table: "main.mdt_bronze.bronze_iot_telemetry", source_system: "IoT", rule_name: "telemetry_battery_range", rejected_records: 120, first_seen: "2026-12-08T06:00:00Z", last_seen: "2026-12-08T06:00:00Z" },
  ],
  tests: [
    { run_id: "r1", run_ts: "2026-12-07T07:00:00Z", test_id: "OLD-1", category: "DQ", description: "old run", status: "FAIL", observed: "1", expected: "0" },
    { run_id: "r2", run_ts: "2026-12-08T07:00:00Z", test_id: "DQ-UDI-QUARANTINE", category: "DQ", description: "25 invalid GTIN check digits quarantined", status: "PASS", observed: "25", expected: "25" },
    { run_id: "r2", run_ts: "2026-12-08T07:00:00Z", test_id: "TRUTH-S1-SCOPE-GAP", category: "TRUTH", description: "Exactly one lot missed by QMS", status: "PASS", observed: "1", expected: "1" },
    { run_id: "r2", run_ts: "2026-12-08T07:00:00Z", test_id: "LAKEBASE-PARITY", category: "LAKEBASE", description: "serving row counts match gold", status: "WARN", observed: "51998", expected: "52000" },
  ],
  test_summary: { PASS: 2, WARN: 1 }, last_test_run: "2026-12-08T07:00:00Z",
  last_update: "2026-12-08T06:00:00Z",
  pipeline: { pipeline_id: "abc-123", name: "medtech-device-traceability-medallion", state: "IDLE", latest_update: { update_id: "u-new-0000", state: "COMPLETED", creation_time: 1765173600000 } },
};

// GET /api/pipeline/quarantine?source_table= → {source_table, rows (≤ 50, record PII-masked), masked}
export const QUARANTINE_SAMPLE = {
  source_table: "main.mdt_bronze.bronze_mes_serial_assignment", masked: true,
  rows: [{ source_table: "main.mdt_bronze.bronze_mes_serial_assignment", rule_name: "serial_udi_valid",
    record: { serial_number: "IP400-0001234", udi_di: "00812345000017", operator_email: "***" },
    _ingest_file: "/Volumes/main/mdt_bronze/landing/mes/serial_assignment/part-0001.parquet", quarantined_at: "2026-12-08T06:00:00Z" }],
};

// GET /api/governance/overview → {classification, policies, grant_plan, personas, controls}
export const GOV_OVERVIEW = {
  classification: [
    { full_name: "main.mdt_silver.silver_contact", column_name: "email", tag_key: "class", tag_value: "PII" },
    { full_name: "main.mdt_silver.silver_contact", column_name: "phone", tag_key: "class", tag_value: "PII" },
    { full_name: "main.mdt_silver.silver_implant", column_name: "patient_token", tag_key: "class", tag_value: "PHI_TOKEN" },
  ],
  policies: [
    { full_name: "main.mdt_gold.gold_complaints", column_name: "region", policy_type: "ROW_FILTER", function_name: "main.mdt_gov.fn_region_filter", description: "Complaints scoped to the reader's regions" },
    { full_name: "main.mdt_silver.silver_contact", column_name: "email", policy_type: "COLUMN_MASK", function_name: "main.mdt_gov.fn_mask_email", description: "Email masked unless privacy reader" },
  ],
  grant_plan: [
    { principal: "app-sp-client-id", securable: "main.mdt_gold", privilege: "SELECT", status: "APPLIED", detail: "", applied_at: "2026-12-08T07:30:00Z" },
    { principal: "mdt-quality-engineers", securable: "main.mdt_gold", privilege: "SELECT", status: "SKIPPED_NO_GROUP", detail: "group does not exist", applied_at: "2026-12-08T07:30:00Z" },
  ],
  personas: [
    { id: "quality", name: "Quality engineer", description: "Investigates signals and CAPAs", group: "mdt-quality-engineers",
      access: { device_trace: "FULL", complaints: { level: "REGION_FILTERED", note: "Own regions only" }, contacts: "MASKED", patients: "TOKENIZED" } },
    { id: "privacy", name: "Privacy officer", description: "Handles GDPR requests", group: "mdt-privacy-readers",
      access: [{ area: "contacts", level: "FULL", note: "Unmasked via PII vault" }, { area: "patients", level: "NONE" }] },
  ],
  controls: [
    { id: "hipaa-1", framework: "HIPAA", title: "Minimum necessary", description: "Patients appear only as keyed tokens.", implementation: "Keyed SHA-256 tokenization in silver", evidence: "silver_implant.patient_token" },
    { id: "gdpr-17", framework: "GDPR", title: "Right to erasure (Art. 17)", description: "Erase a contact everywhere.", implementation: "gdpr-erasure job", evidence: "gdpr_erasure_log" },
    { id: "p11-1", framework: "21 CFR Part 11", title: "Electronic signatures", description: "Signer, meaning, reason, time.", implementation: "recall_signature", evidence: "Recall Impact page" },
  ],
};

// GET /api/governance/lineage?table=
export const LINEAGE = {
  table: "main.mdt_gold.gold_recall_scope", source: "uc",
  upstream: [
    { name: "main.mdt_gold.gold_lot_closure", type: "MATERIALIZED_VIEW" },
    { name: "main.mdt_silver.silver_recall", type: "MATERIALIZED_VIEW" },
    { name: "main.mdt_silver.silver_genealogy", type: "MATERIALIZED_VIEW", depth: 2, to: "main.mdt_gold.gold_lot_closure" },
  ],
  downstream: [{ name: "main.mdt_gold.gold_recall_summary", type: "MATERIALIZED_VIEW" }],
  tables: ["main.mdt_gold.gold_recall_scope", "main.mdt_gold.gold_device_trace"],
};
export const LINEAGE_TRACE = {
  table: "main.mdt_gold.gold_device_trace", source: "declared",
  nodes: ["main.mdt_silver.silver_serial", "main.mdt_gold.gold_device_trace", "mdt_ops.serving_device_trace"],
  edges: [{ from: "main.mdt_silver.silver_serial", to: "main.mdt_gold.gold_device_trace" },
    { from: "main.mdt_gold.gold_device_trace", to: "mdt_ops.serving_device_trace" }],
  note: "UC lineage unavailable to the app identity; showing the declared pipeline graph",
};

// GET /api/governance/audit → {uc:[uc_audit], app:[audit_log]}
export const GOV_AUDIT = {
  uc: [{ event_time: "2026-12-08T08:00:00Z", user_identity: "analyst@example.com", service_name: "unityCatalog", action_name: "getTable", securable: "main.mdt_gold.gold_complaints", status_code: "200", source_ip: "10.0.0.1" }],
  app: [{ id: 7, at: "2026-12-08T09:00:00Z", actor: "lead@example.com", action: "gdpr.request", target: "003DEMOERASE0001", detail: { reason: "Subject request" } }],
};

// GET /api/governance/policy-check → the same query as you (OBO) vs as the app SP
export const POLICY_BOTH = {
  query: "SELECT region, count(*) FROM gold_complaints GROUP BY region",
  user: { principal: "analyst@example.com", ok: true, rows_by_region: [{ region: "NA", rows: 900 }, { region: "EU", rows: 0 }],
    contact_sample: [{ contact_token: "tok_1a2b", email: "****@****", country_code: "DE" }] },
  app: { principal: "app service principal", ok: true, rows_by_region: [{ region: "NA", rows: 900 }, { region: "EU", rows: 640 }],
    contact_sample: [{ contact_token: "tok_1a2b", email: "****@****", country_code: "DE" }] },
};
export const POLICY_ONE_SIDED = {
  query: "SELECT region, count(*) FROM gold_complaints GROUP BY region",
  user: { ok: false, reason: "No user token forwarded (local run): the on-behalf-of side cannot run." },
  app: { principal: "app service principal", ok: true, rows_by_region: { NA: 900, EU: 640 }, contact_sample: [] },
};

// GET /api/governance/gdpr-requests → gdpr_request rows
export const GDPR_REQUESTS = [
  { request_id: "11111111-aaaa", subject_type: "CONTACT", subject_id: "003DEMOERASE0001", request_type: "ERASURE", reason: "Subject request via DPO",
    status: "REQUESTED", requested_by: "lead@example.com", requested_at: "2026-12-08T09:00:00Z", applied_by: null, applied_at: null, job_run_id: null, evidence: null },
  { request_id: "22222222-bbbb", subject_type: "CONTACT", subject_id: "003DEMOOTHER002", request_type: "ERASURE", reason: "Earlier request",
    status: "APPLIED", requested_by: "lead@example.com", requested_at: "2026-12-07T09:00:00Z", applied_by: "lead@example.com", applied_at: "2026-12-07T09:20:00Z", job_run_id: 4242, evidence: { tables: 3 },
    run: { run_id: 4242, state: "TERMINATED", result_state: "SUCCESS", url: `${HOST}/jobs/104/runs/4242` } },
  { request_id: "33333333-dddd", subject_type: "CONTACT", subject_id: "003DEMOFAILED03", request_type: "ERASURE", reason: "Retry later",
    status: "FAILED", requested_by: "lead@example.com", requested_at: "2026-12-06T09:00:00Z", applied_by: "lead@example.com", applied_at: null, job_run_id: 4100, evidence: null,
    run: { run_id: 4100, state: "TERMINATED", result_state: "FAILED", url: `${HOST}/jobs/104/runs/4100` } },
];
// POST /api/governance/gdpr-requests/{id}/apply → {request, run}
export const GDPR_APPLY = { request: { request_id: "11111111-aaaa", subject_id: "003DEMOERASE0001", status: "APPLYING", job_run_id: 5151 },
  run: { job: "gdpr_erasure", job_id: 104, run_id: 5151, run_page_url: `${HOST}/jobs/104/runs/5151` } };
export const GDPR_LOG = [{ request_id: "22222222-bbbb", subject_id: "003DEMOOTHER002", table_name: "main.mdt_silver.silver_contact", rows_deleted: 1, delta_version: 17, applied_at: "2026-12-07T09:20:00Z" }];

// GET /api/admins · GET /api/audit · GET /api/admin/jobs · directory search
export const ADMINS = {
  admins: [
    { email: "lead@example.com", source: "deployer", revocable: false, granted_by: "deployment", granted_at: null, reason: "Deployer" },
    { email: "qa@example.com", source: "granted", revocable: true, granted_by: "lead@example.com", granted_at: "2026-12-08T10:00:00Z", reason: "QA lead" },
  ],
  me: "lead@example.com", can_manage: true, store_note: null,
};
export const AUDIT = [
  { id: 1, at: "2026-12-08T10:00:00Z", actor: "lead@example.com", action: "admin.grant", target: "qa@example.com", detail: { reason: "QA lead" } },
  { id: 2, at: "2026-12-08T10:05:00Z", actor: "planner@example.com", action: "triage.acknowledge", target: "alert-1", detail: {} },
];
// GET /api/admin/jobs → the 4 bundle jobs with their latest runs (newest first)
export const JOBS = [
  { job: "setup", label: "Setup", job_id: "101", name: "medtech-device-traceability-setup", url: `${HOST}/jobs/101`,
    runs: [
      { run_id: 9001, state: "TERMINATED", life_cycle_state: "TERMINATED", result_state: "SUCCESS", state_message: null, started_at: "2026-12-08T08:00:00Z", ended_at: "2026-12-08T08:40:00Z", duration_s: 2400, trigger: "ONE_TIME", url: `${HOST}/jobs/101/runs/9001` },
      { run_id: 8990, state: "TERMINATED", life_cycle_state: "TERMINATED", result_state: "FAILED", state_message: "verify: 1 FAIL", started_at: "2026-12-07T08:00:00Z", ended_at: "2026-12-07T08:42:00Z", duration_s: 2520, trigger: "ONE_TIME", url: `${HOST}/jobs/101/runs/8990` },
    ] },
  { job: "stream_cycle", label: "Stream cycle (+6 h telemetry)", job_id: "102", name: "medtech-device-traceability-stream-cycle", url: `${HOST}/jobs/102`,
    runs: [{ run_id: 9002, state: "RUNNING", life_cycle_state: "RUNNING", result_state: null, started_at: "2026-12-08T09:10:00Z", ended_at: null, duration_s: null, url: `${HOST}/jobs/102/runs/9002` }] },
  { job: "ml_retrain", label: "ML retrain", job_id: "103", name: "medtech-device-traceability-ml-retrain", url: `${HOST}/jobs/103`, runs: [] },
  { job: "gdpr_erasure", label: "GDPR erasure", job_id: null, name: "medtech-device-traceability-gdpr-erasure", url: null, runs: [],
    note: "GDPR erasure job not configured (MDT_GDPR_ERASURE_JOB_ID)" },
];
/** The older {latest_run} shape (epoch-ms times), still accepted. */
export const JOBS_LATEST_RUN = [
  { name: "medtech-device-traceability-gdpr-erasure", job_id: 104,
    latest_run: { run_id: 9004, result_state: "FAILED", state_message: "request not found", start_time: 1765184400000, end_time: 1765184490000 } },
];
export const DIRECTORY = { users: [{ email: "planner@example.com", display_name: "Plant Planner" }], source: "scim", reason: null };
