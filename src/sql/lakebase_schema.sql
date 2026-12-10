-- Lakebase operational schema for the MedTech Device Traceability app (CONTRACT §8). Applied by the
-- `lakebase_schema` job task (src/jobs/lakebase_schema.py) in ONE transaction as the job identity, which owns the
-- schema; the app's service principal only gets the grants written by `grant_app`. Idempotent: IF NOT EXISTS
-- everywhere, nothing is dropped. `${schema}` is the job parameter `lakebase_schema` (default mdt_ops).
--
-- NOT here: the serving_<dataset> copies of the gold tables — `load_lakebase` creates, COPYs and swaps those.

CREATE SCHEMA IF NOT EXISTS "${schema}";

COMMENT ON SCHEMA "${schema}" IS
  'MedTech Device Traceability (synthetic data): serving copies of gold tables, live device alerts and the app''s governed writes (triage, recall investigations, e-signatures, GDPR requests, admins, audit).';

-- Live device alerts: same columns as UC mdt_gold.device_health_alerts; upserted by the Structured Streaming job
CREATE TABLE IF NOT EXISTS "${schema}".live_device_alerts (
  alert_id        text PRIMARY KEY,
  serial_number   text NOT NULL,
  product_code    text,
  finished_lot_id text,
  country_code    text,
  rule_code       text NOT NULL,
  severity        text,
  window_start    timestamptz,
  window_end      timestamptz,
  metric_value    double precision,
  threshold       double precision,
  event_count     integer,
  first_event_ts  timestamptz,
  last_event_ts   timestamptz,
  detected_at     timestamptz,
  batch_id        bigint
);
COMMENT ON TABLE "${schema}".live_device_alerts IS
  'Device health alerts from the telemetry Structured Streaming job (same columns as UC device_health_alerts; alert_id = sha2(serial|rule|window_start)). Signals for triage, not confirmed failures.';
CREATE INDEX IF NOT EXISTS live_device_alerts_detected_idx ON "${schema}".live_device_alerts (detected_at DESC);
CREATE INDEX IF NOT EXISTS live_device_alerts_serial_idx ON "${schema}".live_device_alerts (serial_number, window_start DESC);
CREATE INDEX IF NOT EXISTS live_device_alerts_filter_idx ON "${schema}".live_device_alerts (severity, product_code);

-- Alert triage decisions (append-only history; latest row per alert_id = current status)
CREATE TABLE IF NOT EXISTS "${schema}".alert_triage (
  triage_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  alert_id  text NOT NULL,
  decision  text CHECK (decision IN ('ACKNOWLEDGE', 'ESCALATE_COMPLAINT', 'DISMISS_FALSE_POSITIVE')),
  note      text,
  actor     text NOT NULL,
  at        timestamptz DEFAULT now()
);
COMMENT ON TABLE "${schema}".alert_triage IS
  'Human triage decisions on live device alerts (who, what, when, why). Escalation records intent only — nothing is written to Salesforce or the QMS.';
CREATE INDEX IF NOT EXISTS alert_triage_alert_at_idx ON "${schema}".alert_triage (alert_id, at DESC);

-- Recall investigations (simulator → draft → e-signature review)
CREATE TABLE IF NOT EXISTS "${schema}".recall_investigation (
  investigation_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  title            text NOT NULL,
  trigger_lot_ids  text NOT NULL,
  hazard_class     text CHECK (hazard_class IN ('CLASS_I', 'CLASS_II', 'CLASS_III')),
  rationale        text,
  status           text CHECK (status IN ('DRAFT', 'IN_REVIEW', 'APPROVED', 'REJECTED')) DEFAULT 'DRAFT',
  scope            jsonb NOT NULL,
  scope_hash       text NOT NULL,
  created_by       text NOT NULL,
  created_at       timestamptz DEFAULT now(),
  updated_at       timestamptz DEFAULT now(),
  version          int DEFAULT 1
);
COMMENT ON TABLE "${schema}".recall_investigation IS
  'Recall investigations created from the recall simulator: trigger lots, genealogy scope (jsonb + scope_hash), hazard class, review status. A decision-support record, not a regulatory filing.';
CREATE INDEX IF NOT EXISTS recall_investigation_created_idx ON "${schema}".recall_investigation (created_at DESC);

CREATE TABLE IF NOT EXISTS "${schema}".recall_investigation_device (
  investigation_id uuid REFERENCES "${schema}".recall_investigation,
  serial_number    text,
  product_code     text,
  finished_lot_id  text,
  lifecycle_status text,
  customer_id      text,
  country_code     text,
  patient_token    text,
  PRIMARY KEY (investigation_id, serial_number)
);
COMMENT ON TABLE "${schema}".recall_investigation_device IS
  'Frozen device scope of a recall investigation at creation (patients as tokens only).';

-- 21 CFR Part 11-style electronic signatures on investigations
CREATE TABLE IF NOT EXISTS "${schema}".recall_signature (
  signature_id     uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  investigation_id uuid REFERENCES "${schema}".recall_investigation,
  signer           text NOT NULL,
  meaning          text CHECK (meaning IN ('REVIEWED', 'APPROVED', 'REJECTED')),
  reason           text NOT NULL,
  scope_hash       text NOT NULL,
  two_person_rule  text CHECK (two_person_rule IN ('MET', 'WAIVED_DEMO')),
  signed_at        timestamptz DEFAULT now()
);
COMMENT ON TABLE "${schema}".recall_signature IS
  'Electronic signatures (signer, meaning, reason, signed scope_hash, time). At most one APPROVED signature per investigation.';
CREATE UNIQUE INDEX IF NOT EXISTS recall_signature_one_approval_uq
  ON "${schema}".recall_signature (investigation_id) WHERE meaning = 'APPROVED';
CREATE INDEX IF NOT EXISTS recall_signature_investigation_idx
  ON "${schema}".recall_signature (investigation_id, signed_at);

-- GDPR Art. 17 erasure requests (applied by the gdpr-erasure job, evidence jsonb)
CREATE TABLE IF NOT EXISTS "${schema}".gdpr_request (
  request_id    uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  subject_type  text CHECK (subject_type IN ('CONTACT')),
  subject_id    text NOT NULL,
  request_type  text CHECK (request_type IN ('ERASURE')),
  reason        text NOT NULL,
  status        text CHECK (status IN ('REQUESTED', 'APPLYING', 'APPLIED', 'FAILED')) DEFAULT 'REQUESTED',
  requested_by  text NOT NULL,
  requested_at  timestamptz DEFAULT now(),
  applied_by    text,
  applied_at    timestamptz,
  job_run_id    bigint,
  evidence      jsonb
);
COMMENT ON TABLE "${schema}".gdpr_request IS
  'GDPR erasure requests for business contacts. The gdpr-erasure job deletes the subject from bronze, silver and the PII vault and records the evidence here and in UC mdt_gov.gdpr_erasure_log.';
CREATE UNIQUE INDEX IF NOT EXISTS gdpr_request_one_open_uq
  ON "${schema}".gdpr_request (subject_id) WHERE status IN ('REQUESTED', 'APPLYING');
CREATE INDEX IF NOT EXISTS gdpr_request_requested_idx ON "${schema}".gdpr_request (requested_at DESC);

-- Delegated app administrators (revocation keeps the row)
CREATE TABLE IF NOT EXISTS "${schema}".app_admin (
  email         text PRIMARY KEY,
  granted_by    text,
  granted_at    timestamptz,
  reason        text,
  revoked_by    text,
  revoked_at    timestamptz,
  revoke_reason text
);
COMMENT ON TABLE "${schema}".app_admin IS
  'Delegated app administrators: who granted, when, why; revocation is recorded, never deleted.';

-- App audit trail (append-only for the app: grant_app gives the app role SELECT + INSERT only)
CREATE TABLE IF NOT EXISTS "${schema}".audit_log (
  id     bigserial PRIMARY KEY,
  at     timestamptz DEFAULT now(),
  actor  text,
  action text,
  target text,
  detail jsonb
);
COMMENT ON TABLE "${schema}".audit_log IS
  'Append-only audit trail of every governed app write (actor, action, target, detail).';
CREATE INDEX IF NOT EXISTS audit_log_at_idx ON "${schema}".audit_log (at DESC);
CREATE INDEX IF NOT EXISTS audit_log_target_idx ON "${schema}".audit_log (target, at DESC);
