# Governance — HIPAA, GDPR, 21 CFR Part 11 and EU MDR controls (synthetic data)

This page maps each control the demo shows to the object that implements it. Everything is **synthetic**: the
devices, hospitals, contacts and patients are fictional. The demo shows controls. It does not claim that this
deployment is compliant with any regulation. Compliance is a property of a validated system run under a
manufacturer's quality system, with its procedures, training and audits.

Names below use the hosted install: catalog `main`, schemas `mdt_bronze`, `mdt_silver`, `mdt_gold`,
`mdt_gov`, and Lakebase schema `mdt_ops` in project medtech-device-traceability. Other installs swap in their own catalog and prefix.

## 1. What runs where

| Control | Object | Written by |
|---|---|---|
| Policy functions (row filters, masks) and access mapping tables `region_access`, `pii_readers` | `mdt_gov.fn_region_filter`, `fn_mask_email`, `fn_mask_phone`, `fn_mask_name`, `fn_pii_vault_filter` | `governance_bootstrap` (`src/sql/governance/bootstrap.sql`) |
| Masks and row filters attached to tables | silver / gold table definitions in the pipeline | SDP pipeline |
| Tokenization of patient identifiers | `silver_implant.patient_token` (keyed SHA-256, secret `pii-token-key`) | SDP pipeline |
| PII vault (clear identifiers, row-filtered) | `mdt_silver.silver_pii_vault` | SDP pipeline |
| Classification tags (`classification`, `pii_type`, `data_layer`, `source_system`) | every table and personal-data column in the four schemas | `governance_apply` |
| Classification inventory (tags read back from Unity Catalog) | `mdt_gov.classification_inventory` | `governance_apply` |
| Policy inventory (row filters and masks actually attached) | `mdt_gov.policy_inventory` | `governance_apply` |
| Persona grants plan and its outcome | `src/sql/governance/apply_grants.sql` → `mdt_gov.grant_plan` | `governance_apply` |
| Analyst recall-impact function | `mdt_gold.fn_recall_impact(lot_ids STRING)` | `governance_apply` |
| UC audit evidence (last 14 days, this project only) | `system.access.audit` → `mdt_gov.audit_events` | `audit_snapshot` |
| App service-principal access | UC grants + Lakebase `LAKEBASE_OAUTH_V1` role + Postgres grants | `grant_app` |
| GDPR erasure workflow and evidence | `mdt_ops.gdpr_request` → `mdt_gov.gdpr_erasure_log` | app (request) + `apply_gdpr_erasure` (job) |
| E-signatures, two-person rule, app audit trail | `mdt_ops.recall_signature`, `mdt_ops.audit_log` | app |
| Lineage | Unity Catalog lineage, captured from every pipeline and job read / write | platform |

## 2. Classification

`governance_apply` classifies by rule, not by a hand-kept list. Rules match column names (and table names where a
name is ambiguous, such as `Id`), so a new column is classified on the next run without a code change. The rules
live in `COLUMN_RULES` in `src/jobs/governance_apply.py`.

| `classification` | Meaning | Examples (`pii_type`) |
|---|---|---|
| `phi` | Health information about an individual, or an identifier derived from one | `Patient_MRN__c` (`medical_record_number`), `Patient_Initials__c`, `Patient_Birth_Year__c`, `Patient_Sex__c`, `patient_token` (`pseudonymous_patient_id`), `implant_date` in implant / trace / recall tables (`date_of_service`), `age_band` and `sex` in `silver_implant` (`quasi_identifier`), `silver_pii_vault.value` |
| `pii` | Personal data that is not health data | contact `email`, `phone`, `first_name`, `last_name`, `contact_token`, `GDPR_Consent__c`, `ContactId`, `Surgeon_Name__c` (`hcp_name`), SAP `SMTP_ADDR` / `TELF1`, free-text `Description` in bronze, `user_identity` / `source_ip` in `audit_events`, `principal` in the mapping tables |
| `confidential` | Business data without personal data: manufacturing, quality, supply chain | most silver and gold tables |
| `public` | Reference data | `ref_country`, `ref_product`, `ref_failure_mode`, `ref_alarm_code` |

A table takes the most sensitive class of its columns. `data_layer` is the schema's layer (`bronze`, `silver`,
`gold`, `governance`). `source_system` is `sap_erp`, `salesforce`, `mes`, `iot`, `qms` or a comma-separated list
for conformed tables. Tags are set with `SET TAG ON TABLE` / `SET TAG ON COLUMN`, which works for tables,
streaming tables and materialized views. `classification_inventory` is then read back from
`information_schema.table_tags` and `column_tags`, so it shows what Unity Catalog actually holds.

**Governed tags.** Tag keys can be governed by account-level tag policies that restrict their values. The shared
FE account governs all four keys: `classification` ∈ {confidential, restricted, public, internal}, `pii_type` ∈
{ssn, email, phone, credit_card, name, address}, `data_layer` ∈ {Bronze, Silver, Gold} and `source_system` ∈ {jira,
salesforce, …}. `governance_apply` reads the policies (`w.tag_policies.get_tag_policy`) on every run and never
writes a value a policy rejects:

- a value inside the vocabulary is written in the policy's spelling (`silver` → `Silver`);
- a value with a faithful mapping is mapped (`phi` / `pii` → `restricted`; `first_name` / `last_name` /
  `hcp_name` → `name`);
- when any of the project's values for a key falls outside the vocabulary, the exact value is also written, for
  every object, under the ungoverned twin key `mdt_<key>` (`mdt_classification = phi`, `mdt_pii_type =
  medical_record_number`, `mdt_data_layer = governance`, `mdt_source_system = sap_erp`).

On a workspace without such policies the contract keys carry the exact values and no twins are written. Queries
that need the project vocabulary read `coalesce(mdt_<key>, <key>)`.

`patient_token` is classified `phi`, not de-identified. It is a keyed hash of the MRN, and HIPAA's
re-identification-code provision (45 CFR 164.514(c)) requires a code that is *not* derived from the individual's
information. A keyed hash of the MRN is derived from it, so it is treated as a pseudonymous identifier. Gold tables
that carry it, together with implant dates and hospitals, are a limited-data-set style extract
(45 CFR 164.514(e)), not Safe Harbor de-identified data.

## 3. Fine-grained access

| Policy | Attached to | Effect |
|---|---|---|
| Column masks `fn_mask_email`, `fn_mask_phone`, `fn_mask_name` | `silver_contact.email`, `phone`, `first_name`, `last_name` | Masked unless the reader is a mapped PII reader (`pii_readers`) |
| Row filter `fn_pii_vault_filter(pii_class)` | `silver_pii_vault` | Only principals mapped in `pii_readers` for that class (CONTACT / PATIENT) see the rows |
| Row filter `fn_region_filter(region)` | `gold_complaints` | Regional teams see their regions (`region_access`); `mdt_global_quality` and mapped principals see all |

The mapping tables make access a governed data change (who, why, when, granted by) rather than a code change.
`policy_inventory` is read from `information_schema.row_filters` and `information_schema.column_masks` on every
`governance_apply` run, with each function's comment as its description. It shows the policies that are attached,
not the ones we meant to attach.

**Hosted-workspace caveat.** On <your-workspace>, `account users` hold `ALL_PRIVILEGES` on `main`, and
every schema inherits it. Schema and table grants therefore do not restrict reads in this workspace. The row filters
and column masks above are what actually limit what each identity sees, which is why they are attached when the
tables are created. In a customer workspace the persona grants plan below is the first line of control.

## 4. Personas × access

`src/sql/governance/apply_grants.sql` is the least-privilege plan. `governance_apply` applies a GRANT only when the
group exists in the workspace (SCIM lookup). It never creates groups and never grants to `users`,
`account users` or `admins`. Every planned privilege is recorded in `mdt_gov.grant_plan` as `APPLIED`,
`SKIPPED_NO_GROUP` or `FAILED`, with the reason.

| Persona (group) | bronze | silver | gold | gov | Row / column effect |
|---|---|---|---|---|---|
| Quality engineers (`mdt_quality_engineers`) | – | SELECT | SELECT, `fn_recall_impact` | – | contact PII masked; complaints filtered to mapped regions |
| Regulatory affairs (`mdt_regulatory_affairs`) | – | – | SELECT, `fn_recall_impact` | `audit_events`, `policy_inventory` | complaints filtered to mapped regions |
| Field service (`mdt_field_service`) | – | – | `gold_device_trace`, `gold_device_health_daily`, `device_health_alerts`, `device_failure_risk`, `gold_recall_affected_devices` | – | no silver, no PII vault |
| Data scientists (`mdt_data_scientists`) | – | `silver_device_telemetry` | SELECT, model EXECUTE | – | no contact or patient data |
| Data engineers (`mdt_data_engineers`) | SELECT, MODIFY, landing + checkpoints volumes | SELECT, MODIFY | SELECT, MODIFY | – | masks and filters still apply when reading |
| Privacy officers (`mdt_privacy_officers`) | – | `silver_pii_vault`, `silver_contact` | – | SELECT | see vault rows when mapped in `pii_readers` |
| Global quality (`mdt_global_quality`) | – | – | SELECT, `fn_recall_impact` | `classification_inventory`, `policy_inventory` | all regions |
| App service principal | USE SCHEMA only | SELECT | SELECT, `fn_recall_impact`, model EXECUTE | SELECT, EXECUTE | reads as itself; the policy check page compares it with the signed-in user (on-behalf-of) |

The app SP gets no SELECT on bronze because bronze holds the raw identifiers (MRNs, contact details) and the app
never needs them. In Lakebase the SP has SELECT on the `serving_*` copies and `live_device_alerts`, SELECT /
INSERT / UPDATE / DELETE on triage, investigations, signatures and GDPR requests, SELECT / INSERT / UPDATE on
`app_admin` (revocation is an update), and SELECT / INSERT only on `audit_log`. The audit trail is append-only for
the app.

## 5. HIPAA (45 CFR Parts 160 and 164)

| Requirement | Control here |
|---|---|
| Minimum necessary (164.502(b), 164.514(d)) | Gold and the app carry `patient_token`, age band and sex only. MRN, initials, birth year and surgeon name stay in bronze and the vault. The app SP has no bronze SELECT. |
| De-identification / limited data set (164.514(b), (e)) | Tokenization at silver, so clear identifiers never reach gold. Tokens are classified `phi` (see §2). |
| Access control (164.312(a)(1)) | Unity Catalog grants plan, vault row filter, masks, OAuth-only Lakebase access, no shared passwords |
| Audit controls (164.312(b)) | `system.access.audit` → `mdt_gov.audit_events` (UC reads, writes, permission changes, denials), and the app's `audit_log` |
| Integrity (164.312(c)(1)) | Delta transaction log and table history; Change Data Feed on silver |
| Person or entity authentication (164.312(d)) | Workspace SSO for people; OAuth M2M for the app SP; per-identity Lakebase credentials that expire after an hour |
| Transmission security (164.312(e)(1)) | TLS to the workspace, the SQL warehouse and Lakebase (`sslmode=require`) |

## 6. GDPR (and UK GDPR / Swiss FADP for GB and CH)

| Article | Control here |
|---|---|
| Art. 5(1)(c) data minimisation, Art. 25 data protection by design | Contacts are split at silver: business attributes in `silver_contact` (masked), identifiers in the vault. Gold has no direct identifiers. `gdpr_scope` marks EEA, GB and CH countries and customers. |
| Art. 4(5), Art. 32 pseudonymisation and security | `contact_token` / `patient_token`, the vault row filter, masks, encryption in transit and at rest (platform) |
| Art. 30 records of processing | `classification_inventory`, `policy_inventory`, lineage and this page describe what is processed, where, and by whom |
| Art. 17 right to erasure | The erasure workflow in §8, with evidence in `gdpr_erasure_log` and on the request |
| Art. 17(3)(b) and (c) exemptions | Complaint and case records are kept (see §8). They are regulated records under 21 CFR 803, 21 CFR 820.35 (QMSR) / ISO 13485 §8.2.2 and EU MDR Art. 87 vigilance. |

## 7. 21 CFR Part 11 and ALCOA+ (electronic records and signatures)

| Requirement | Control here | Demo limit |
|---|---|---|
| 11.10(e) secure, computer-generated, time-stamped audit trails | Delta history on every table; `mdt_ops.audit_log` append-only for the app role; UC audit snapshot | Audit snapshot is a 14-day copy; the system table is the source |
| 11.10(d), (g) limited access, authority checks | UC grants plan, Lakebase grants, admin-only app actions | Admin delegation is an app table, not an IdP group |
| 11.50 signature manifestation | `recall_signature`: signer, `signed_at`, `meaning` (REVIEWED / APPROVED / REJECTED), `reason` | — |
| 11.70 signature / record linking | Each signature stores the investigation's `scope_hash`; a changed scope no longer matches | — |
| Two-person rule | Approver ≠ creator, enforced by the app (`two_person_rule = MET`); an admin waiver is recorded as `WAIVED_DEMO` | Waiver exists only for single-presenter demos |
| 11.200 signature components | Signer types their own e-mail on top of the SSO session | Production needs re-authentication (two components) at signing |
| 11.10(a) validation | Unit, API and UI tests; `verify` checks the contract, data quality, planted signals and Lakebase parity on every setup run | Not an IQ/OQ/PQ |

## 8. EU MDR 2017/745 and US device rules

| Rule | Control here |
|---|---|
| UDI (MDR Art. 27, 21 CFR 830) | GS1 UDI parsed and validated in `silver_serial` (`udi_valid`); invalid check digits quarantined; device lookup by serial or UDI |
| Traceability and recall scope (MDR Art. 25, 21 CFR 806) | `gold_lot_closure` genealogy, `gold_recall_scope` (QMS scope vs genealogy scope), `fn_recall_impact` |
| Vigilance and MDR reporting (MDR Art. 87, 21 CFR 803) | `gold_complaints.report_due_date`, `days_to_report`, `report_on_time` |
| Post-market surveillance (MDR Art. 83) | SPC, complaint signals, telemetry alerts, the failure model |
| Risk management (ISO 14971) | Signals are labelled "signal" or "suspected". The app never states a confirmed root cause, and nothing is written back to the QMS. |

## 9. GDPR erasure procedure and evidence

1. **Request.** An admin creates a request in the app (Governance page): `mdt_ops.gdpr_request` with subject
   (`CONTACT`, the Salesforce contact id), reason and requester. A partial UNIQUE index allows only one open
   request per subject.
2. **Apply.** The app starts the `…-gdpr-erasure` job with `request_id`. `apply_gdpr_erasure`:
   - locks the request row, checks it is `CONTACT` / `ERASURE` in status `REQUESTED` or `APPLYING`, and sets
     `APPLYING` with the job run id;
   - checks that the job identity passes `fn_pii_vault_filter('CONTACT')`. A DELETE through a row filter only sees
     the permitted rows, so an identity that cannot see the vault would delete nothing and look successful. The
     task fails instead.
   - deletes the subject from `bronze_sf_contact`, `silver_contact` and `silver_pii_vault` (CONTACT rows, by
     subject id or the subject's contact token). Deletes on streaming tables are allowed for this purpose. The
     downstream streams read with `skipChangeCommits`, so the deletes do not break them;
   - physically purges the rows with `REORG TABLE … APPLY (PURGE)` where the table supports it. Otherwise the
     deleted rows leave storage at the next VACUUM after the retention period. The outcome is recorded either way;
   - removes the subject's records from the Salesforce contact landing files, which are the raw copy Auto Loader
     read. Rewritten files are not re-ingested;
   - checks the subject is absent from every table, then writes one `mdt_gov.gdpr_erasure_log` row per table
     (rows deleted, Delta version of the delete) plus one for the landing folder;
   - sets the request `APPLIED` with `evidence` jsonb: per-table rows before / deleted / remaining, Delta
     versions, purge outcome, landing files rewritten, job identity and run id.

   Any error sets the request `FAILED` with the error in `evidence`, and the task fails. It never reports success
   without the absence check.
3. **Refresh.** The job then runs the pipeline incrementally and reloads the Lakebase serving copies.

**Retained on purpose.** Salesforce cases and QMS complaints keep the contact id as a link. Complaint files are
regulated records (21 CFR 803; 21 CFR 820.35 under the QMSR / ISO 13485 §8.2.2; EU MDR Art. 87), which is the
Art. 17(3)(b) / (c) exemption. With the vault row and the contact row gone, the remaining id no longer leads to
the person.

**Time travel.** Deleted rows stay readable in earlier Delta versions until VACUUM removes the files. The default
retention is 7 days. A production erasure procedure schedules VACUUM after the retention period and records it.

## 10. Retention

| Data | Retention in this demo | Production reference |
|---|---|---|
| Delta table history (time travel) | `delta.deletedFileRetentionDuration` 7 days, log 30 days (defaults) | Set per table by the records schedule; erasure needs VACUUM after the window |
| Complaint, MDR and CAPA records | Kept for the whole synthetic window | QMSR (21 CFR 820, incorporating ISO 13485:2016 §4.2.5): at least the lifetime of the device as defined by the manufacturer, and not less than 2 years from release; MDR event files 2 years from the event or the expected life of the device, whichever is greater (21 CFR 803.18); EU MDR technical documentation 10 years after the last device is placed on the market, 15 for implantables (Art. 10(8)) |
| UC audit snapshot | 14 days (rebuilt each setup run) | `system.access.audit` per the account's system-table retention; export for longer |
| App audit log, e-signatures | Kept; the demo reset clears investigations and signatures but keeps admins and the audit log | Retained as electronic records under Part 11 |
| Telemetry | 120 days of history plus simulator ticks | Per the PMS plan |
| GDPR erasure evidence | Kept | Kept as accountability records (Art. 5(2)) |

## 11. Lineage and audit you can query

```sql
-- what feeds the trace table (Unity Catalog lineage)
SELECT source_table_full_name, target_table_full_name, entity_type, event_time
FROM system.access.table_lineage
WHERE target_table_full_name = 'main.mdt_gold.gold_device_trace'
  AND event_date >= current_date() - 7;

-- who read or was denied PII in the last 14 days
SELECT event_time, user_identity, action_name, securable, status_code
FROM main.mdt_gov.audit_events
WHERE securable LIKE '%silver_pii_vault%' OR securable LIKE '%silver_contact%'
ORDER BY event_time DESC;

-- recall blast radius for any lot list
SELECT country_code, lifecycle_status, count(*) AS devices
FROM main.mdt_gold.fn_recall_impact('CL-24117')
GROUP BY ALL ORDER BY devices DESC;
```
