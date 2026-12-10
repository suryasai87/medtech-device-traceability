-- Governance bootstrap (governance_bootstrap task; idempotent). Runs BEFORE the medallion pipeline: the pipeline's
-- column masks and row filters reference these functions, which read the mapping tables below.
-- Placeholders: ${catalog} ${gov}. Principals are seeded by the task (deployer + the app's service principal);
-- nothing here names a person.

CREATE TABLE IF NOT EXISTS `${catalog}`.`${gov}`.region_access (
  principal STRING NOT NULL COMMENT 'User e-mail or service-principal application id (current_user()).',
  region STRING NOT NULL COMMENT 'Region the principal may read (NA, LATAM, EU, UK, CH, APAC) or ALL.',
  granted_by STRING COMMENT 'Who granted the access.',
  reason STRING COMMENT 'Business justification.',
  granted_at TIMESTAMP COMMENT 'When the access was granted.'
) COMMENT 'Row-level access mapping for mdt_gov.fn_region_filter (complaints by region). Synthetic project data.';

CREATE TABLE IF NOT EXISTS `${catalog}`.`${gov}`.pii_readers (
  principal STRING NOT NULL COMMENT 'User e-mail or service-principal application id (current_user()).',
  pii_class STRING NOT NULL COMMENT 'CONTACT, PATIENT or ALL.',
  granted_by STRING COMMENT 'Who granted the access.',
  reason STRING COMMENT 'Business justification (e.g. GDPR Art. 6 / HIPAA minimum necessary).',
  granted_at TIMESTAMP COMMENT 'When the access was granted.'
) COMMENT 'Principals allowed to see clear PII (column masks) and the PII vault (row filter). Synthetic project data.';

CREATE OR REPLACE FUNCTION `${catalog}`.`${gov}`.fn_region_filter(row_region STRING)
RETURNS BOOLEAN
COMMENT 'Row filter: a complaint row is visible to mdt_global_quality / mdt_privacy_officers members and to principals mapped to its region (or ALL) in region_access.'
RETURN is_account_group_member('mdt_global_quality')
    OR is_account_group_member('mdt_privacy_officers')
    OR EXISTS (SELECT 1 FROM `${catalog}`.`${gov}`.region_access a
               WHERE a.principal = current_user() AND (a.region = 'ALL' OR a.region = row_region));

CREATE OR REPLACE FUNCTION `${catalog}`.`${gov}`.fn_mask_email(email STRING)
RETURNS STRING
COMMENT 'Column mask: clear e-mail for PII readers (groups or pii_readers CONTACT / ALL), else first letter + domain.'
RETURN CASE
  WHEN email IS NULL THEN NULL
  WHEN is_account_group_member('mdt_global_quality') OR is_account_group_member('mdt_privacy_officers')
    OR EXISTS (SELECT 1 FROM `${catalog}`.`${gov}`.pii_readers r
               WHERE r.principal = current_user() AND r.pii_class IN ('CONTACT', 'ALL')) THEN email
  ELSE concat(substr(email, 1, 1), '***@', substring_index(email, '@', -1))
END;

CREATE OR REPLACE FUNCTION `${catalog}`.`${gov}`.fn_mask_phone(phone STRING)
RETURNS STRING
COMMENT 'Column mask: clear phone for PII readers, else only the last two digits.'
RETURN CASE
  WHEN phone IS NULL THEN NULL
  WHEN is_account_group_member('mdt_global_quality') OR is_account_group_member('mdt_privacy_officers')
    OR EXISTS (SELECT 1 FROM `${catalog}`.`${gov}`.pii_readers r
               WHERE r.principal = current_user() AND r.pii_class IN ('CONTACT', 'ALL')) THEN phone
  ELSE concat('***-***-', right(regexp_replace(phone, '[^0-9]', ''), 2))
END;

CREATE OR REPLACE FUNCTION `${catalog}`.`${gov}`.fn_mask_name(name STRING)
RETURNS STRING
COMMENT 'Column mask: clear name for PII readers, else the initial only.'
RETURN CASE
  WHEN name IS NULL THEN NULL
  WHEN is_account_group_member('mdt_global_quality') OR is_account_group_member('mdt_privacy_officers')
    OR EXISTS (SELECT 1 FROM `${catalog}`.`${gov}`.pii_readers r
               WHERE r.principal = current_user() AND r.pii_class IN ('CONTACT', 'ALL')) THEN name
  ELSE concat(left(name, 1), '.')
END;

CREATE OR REPLACE FUNCTION `${catalog}`.`${gov}`.fn_pii_vault_filter(row_pii_class STRING)
RETURNS BOOLEAN
COMMENT 'Row filter on silver_pii_vault: only mdt_global_quality / mdt_privacy_officers members and pii_readers of the row''s class (or ALL) see vault rows.'
RETURN is_account_group_member('mdt_global_quality')
    OR is_account_group_member('mdt_privacy_officers')
    OR EXISTS (SELECT 1 FROM `${catalog}`.`${gov}`.pii_readers r
               WHERE r.principal = current_user() AND (r.pii_class = 'ALL' OR r.pii_class = row_pii_class));
