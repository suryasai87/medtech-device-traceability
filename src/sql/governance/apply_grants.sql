-- Least-privilege grants plan for the seven personas (docs/GOVERNANCE.md, "Personas x access"). governance_apply
-- parses every GRANT below, applies it ONLY when the group exists in the workspace (SCIM), and records each
-- privilege as APPLIED / SKIPPED_NO_GROUP / FAILED in ${gov}.grant_plan. Groups are never created here and nothing
-- is ever granted to `users` / `account users`. Row-level and column-level access is NOT decided here: the row
-- filters (region_access, pii_readers mappings) and column masks on the tables decide what a granted reader sees.
-- Template variables: ${catalog}, ${bronze}, ${silver}, ${gold}, ${gov}.

-- Quality engineers: SPC, NCRs, complaint signals, genealogy, device trace (contact PII masked, regions filtered)
GRANT USE CATALOG ON CATALOG `${catalog}` TO `mdt_quality_engineers`;
GRANT USE SCHEMA, SELECT ON SCHEMA `${catalog}`.`${gold}` TO `mdt_quality_engineers`;
GRANT USE SCHEMA, SELECT ON SCHEMA `${catalog}`.`${silver}` TO `mdt_quality_engineers`;
GRANT EXECUTE ON FUNCTION `${catalog}`.`${gold}`.`fn_recall_impact` TO `mdt_quality_engineers`;

-- Regulatory affairs: recall scope / scope gap, MDR / MIR timeliness, field actions, audit evidence
GRANT USE CATALOG ON CATALOG `${catalog}` TO `mdt_regulatory_affairs`;
GRANT USE SCHEMA, SELECT ON SCHEMA `${catalog}`.`${gold}` TO `mdt_regulatory_affairs`;
GRANT EXECUTE ON FUNCTION `${catalog}`.`${gold}`.`fn_recall_impact` TO `mdt_regulatory_affairs`;
GRANT USE SCHEMA ON SCHEMA `${catalog}`.`${gov}` TO `mdt_regulatory_affairs`;
GRANT SELECT ON TABLE `${catalog}`.`${gov}`.`audit_events` TO `mdt_regulatory_affairs`;
GRANT SELECT ON TABLE `${catalog}`.`${gov}`.`policy_inventory` TO `mdt_regulatory_affairs`;

-- Field service: the devices they service — trace, health, live alerts, risk, recall worklists (no silver, no PII)
GRANT USE CATALOG ON CATALOG `${catalog}` TO `mdt_field_service`;
GRANT USE SCHEMA ON SCHEMA `${catalog}`.`${gold}` TO `mdt_field_service`;
GRANT SELECT ON TABLE `${catalog}`.`${gold}`.`gold_device_trace` TO `mdt_field_service`;
GRANT SELECT ON TABLE `${catalog}`.`${gold}`.`gold_device_health_daily` TO `mdt_field_service`;
GRANT SELECT ON TABLE `${catalog}`.`${gold}`.`device_health_alerts` TO `mdt_field_service`;
GRANT SELECT ON TABLE `${catalog}`.`${gold}`.`device_failure_risk` TO `mdt_field_service`;
GRANT SELECT ON TABLE `${catalog}`.`${gold}`.`gold_recall_affected_devices` TO `mdt_field_service`;

-- Data scientists: features, telemetry, model metrics; can use (not replace) the registered model
GRANT USE CATALOG ON CATALOG `${catalog}` TO `mdt_data_scientists`;
GRANT USE SCHEMA, SELECT ON SCHEMA `${catalog}`.`${gold}` TO `mdt_data_scientists`;
GRANT USE SCHEMA ON SCHEMA `${catalog}`.`${silver}` TO `mdt_data_scientists`;
GRANT SELECT ON TABLE `${catalog}`.`${silver}`.`silver_device_telemetry` TO `mdt_data_scientists`;
GRANT EXECUTE ON FUNCTION `${catalog}`.`${gold}`.`device_failure_model` TO `mdt_data_scientists`;

-- Data engineers: build and operate the medallion (landing + checkpoints volumes, bronze / silver / gold DML)
GRANT USE CATALOG ON CATALOG `${catalog}` TO `mdt_data_engineers`;
GRANT USE SCHEMA, SELECT, MODIFY ON SCHEMA `${catalog}`.`${bronze}` TO `mdt_data_engineers`;
GRANT USE SCHEMA, SELECT, MODIFY ON SCHEMA `${catalog}`.`${silver}` TO `mdt_data_engineers`;
GRANT USE SCHEMA, SELECT, MODIFY ON SCHEMA `${catalog}`.`${gold}` TO `mdt_data_engineers`;
GRANT READ VOLUME, WRITE VOLUME ON VOLUME `${catalog}`.`${bronze}`.`landing` TO `mdt_data_engineers`;
GRANT READ VOLUME, WRITE VOLUME ON VOLUME `${catalog}`.`${bronze}`.`checkpoints` TO `mdt_data_engineers`;

-- Privacy officers: the PII vault (row filter admits pii_readers), GDPR erasure evidence, classification
GRANT USE CATALOG ON CATALOG `${catalog}` TO `mdt_privacy_officers`;
GRANT USE SCHEMA ON SCHEMA `${catalog}`.`${silver}` TO `mdt_privacy_officers`;
GRANT SELECT ON TABLE `${catalog}`.`${silver}`.`silver_pii_vault` TO `mdt_privacy_officers`;
GRANT SELECT ON TABLE `${catalog}`.`${silver}`.`silver_contact` TO `mdt_privacy_officers`;
GRANT USE SCHEMA, SELECT ON SCHEMA `${catalog}`.`${gov}` TO `mdt_privacy_officers`;

-- Global quality: cross-region view of quality and post-market data (region_access row filter maps them to ALL)
GRANT USE CATALOG ON CATALOG `${catalog}` TO `mdt_global_quality`;
GRANT USE SCHEMA, SELECT ON SCHEMA `${catalog}`.`${gold}` TO `mdt_global_quality`;
GRANT EXECUTE ON FUNCTION `${catalog}`.`${gold}`.`fn_recall_impact` TO `mdt_global_quality`;
GRANT USE SCHEMA ON SCHEMA `${catalog}`.`${gov}` TO `mdt_global_quality`;
GRANT SELECT ON TABLE `${catalog}`.`${gov}`.`classification_inventory` TO `mdt_global_quality`;
GRANT SELECT ON TABLE `${catalog}`.`${gov}`.`policy_inventory` TO `mdt_global_quality`;
