"""Declared medallion metadata the contract does not carry (CONTRACT §4 landing/bronze, §5 silver, §6 governance,
§8 Lakebase ``mdt_ops``) — used by ``/api/data-model`` and as the declared fallback of ``/api/governance/lineage``.

Live Unity Catalog metadata (columns, types, comments) replaces the declared columns whenever the warehouse answers;
the declared lists are what the CONTRACT names (bronze = the source columns + ingest metadata; silver = the columns
the CONTRACT fixes — other silver columns appear only from live UC metadata). ``LINEAGE`` is the declared design
lineage (table → its upstream tables), labelled as such wherever it is shown; Unity Catalog lineage wins when
available.
"""
from __future__ import annotations

from typing import Any

SYSTEMS: dict[str, dict[str, str]] = {
    "SAP": {"label": "SAP ERP", "detail": "Materials, suppliers, customers, batches, deliveries, serials",
            "route": "CSV extracts → landing volume → Auto Loader"},
    "SALESFORCE": {"label": "Salesforce", "detail": "Accounts, contacts, installed assets, service cases, implants",
                   "route": "NDJSON exports → landing volume → Auto Loader"},
    "MES": {"label": "Manufacturing MES", "detail": "Production orders, genealogy, process measurements, serials",
            "route": "Parquet drops → landing volume → Auto Loader"},
    "IOT": {"label": "IoT device telemetry", "detail": "6-hourly connected-device messages (battery, alarms, …)",
            "route": "NDJSON gzip → landing volume → Auto Loader (Structured Streaming)"},
    "QMS": {"label": "QMS", "detail": "Complaints, NCRs, CAPAs, recalls, supplier CoAs",
            "route": "NDJSON / CSV exports → landing volume → Auto Loader"},
}
INGEST_COLS = [("_ingest_file", "STRING"), ("_ingest_ts", "TIMESTAMP"), ("_source_system", "STRING"),
               ("_rescued_data", "STRING")]


def _cols(names: str, default: str = "STRING") -> list[tuple[str, str]]:
    return [(n.strip(), default) for n in names.split(",") if n.strip()]


# bronze: name → (system, source path, columns as delivered)
BRONZE: dict[str, tuple[str, str, list[tuple[str, str]]]] = {
    "bronze_sap_mara": ("SAP", "sap/mara/", _cols("MATNR, MAKTX, MTART, MATKL, MEINS, PRDHA, EAN11, LIFNR, ERSDA")),
    "bronze_sap_lfa1": ("SAP", "sap/lfa1/", _cols("LIFNR, NAME1, LAND1, ORT01, KTOKK, SPERR")),
    "bronze_sap_kna1": ("SAP", "sap/kna1/", _cols("KUNNR, NAME1, KTOKD, LAND1, ORT01, PSTLZ, STRAS, TELF1, SMTP_ADDR, "
                                                  "LOEVM, CHANGE_TYPE, CHANGED_AT")),
    "bronze_sap_mch1": ("SAP", "sap/mch1/", _cols("MATNR, CHARG, WERKS, LIFNR, LICHA, HSDAT, VFDAT, BATCH_STATUS")),
    "bronze_sap_deliveries": ("SAP", "sap/deliveries/", _cols("VBELN, POSNR, KUNNR, VSTEL, WADAT_IST, MATNR, CHARG, "
                                                              "LFIMG, LAND1")),
    "bronze_sap_serials": ("SAP", "sap/serials/", _cols("VBELN, POSNR, MATNR, CHARG, SERNR")),
    "bronze_sf_account": ("SALESFORCE", "salesforce/account/", _cols(
        "Id, Name, SAP_Customer_Number__c, Type, BillingCountry, BillingCity, Region__c, IsDeleted, LastModifiedDate")),
    "bronze_sf_contact": ("SALESFORCE", "salesforce/contact/", _cols(
        "Id, AccountId, FirstName, LastName, Email, Phone, Title, MailingCountry, GDPR_Consent__c, IsDeleted, "
        "LastModifiedDate")),
    "bronze_sf_asset": ("SALESFORCE", "salesforce/asset/", _cols(
        "Id, AccountId, SerialNumber, Product_Code__c, InstallDate, Status, Firmware_Version__c, LastModifiedDate")),
    "bronze_sf_case": ("SALESFORCE", "salesforce/case/", _cols(
        "Id, CaseNumber, AccountId, ContactId, AssetId, Device_Serial__c, Lot_Number__c, Type, Subject, Description, "
        "Origin, Priority, Status, Patient_Involved__c, CreatedDate, ClosedDate")),
    "bronze_sf_implant": ("SALESFORCE", "salesforce/implant/", _cols(
        "Id, Hospital_Account__c, Device_Serial__c, Lot_Number__c, Implant_Date__c, Procedure__c, Surgeon_Name__c, "
        "Patient_MRN__c, Patient_Initials__c, Patient_Birth_Year__c, Patient_Sex__c, LastModifiedDate")),
    "bronze_mes_production_order": ("MES", "mes/production_order/", _cols(
        "order_id, material_id, lot_id, plant_id, line_id, start_ts, end_ts, qty_planned, qty_good, qty_scrap, status")),
    "bronze_mes_genealogy": ("MES", "mes/genealogy/", _cols(
        "consumption_id, assembly_lot_id, assembly_material_id, component_lot_id, component_material_id, qty_consumed, "
        "consumed_ts, plant_id")),
    "bronze_mes_process_measurement": ("MES", "mes/process_measurement/", _cols(
        "measurement_id, lot_id, material_id, plant_id, line_id, step, parameter, value, uom, target, lsl, usl, "
        "sample_ts")),
    "bronze_mes_serial_assignment": ("MES", "mes/serial_assignment/", _cols(
        "serial_number, lot_id, material_id, udi_di, udi_pi, mfg_ts, line_id, final_test_result, final_test_score, "
        "firmware_version")),
    "bronze_iot_telemetry": ("IOT", "iot/telemetry/", _cols(
        "messageId, deviceSerial, productCode, eventTime, firmware, metrics, alarms, connectivity, geo")),
    "bronze_qms_complaint": ("QMS", "qms/complaint/", _cols(
        "complaint_id, sf_case_id, received_date, event_date, product_code, serial_number, lot_id, country_code, "
        "failure_mode_code, description, patient_involvement, reportable, report_type, report_due_date, "
        "report_submitted_date, investigation_status, capa_id, root_cause_category")),
    "bronze_qms_ncr": ("QMS", "qms/ncr/", _cols(
        "ncr_id, lot_id, material_id, plant_id, line_id, detected_step, defect_code, qty_affected, disposition, "
        "opened_date, closed_date, capa_id")),
    "bronze_qms_capa": ("QMS", "qms/capa/", _cols(
        "capa_id, title, source, product_code, opened_date, due_date, closed_date, status, risk_level, root_cause")),
    "bronze_qms_recall": ("QMS", "qms/recall/", _cols(
        "recall_id, title, product_codes, classification, action_type, initiated_date, status, health_hazard, "
        "scope_lots, scope_firmware, trigger_component_lots, countries, capa_id, description")),
    "bronze_qms_supplier_coa": ("QMS", "qms/supplier_coa/", _cols(
        "coa_id, supplier_id, material_id, supplier_lot, lot_id, characteristic, value, lsl, usl, result, deviation_id, "
        "received_date")),
}
REF: dict[str, list[tuple[str, str]]] = {
    "ref_country": _cols("country_code, country_name, region, gdpr_scope"),
    "ref_product": _cols("product_code, family, us_class, eu_class, connected, plant_id"),
    "ref_failure_mode": _cols("failure_mode_code, description, severity"),
    "ref_alarm_code": _cols("alarm_code, description, severity, rule_family"),
}

# silver: name → (comment, CONTRACT-fixed columns)
SILVER: dict[str, tuple[str, list[tuple[str, str]]]] = {
    "silver_material": ("Materials (SCD1): ROH / HALB / FERT with product family and GTIN.", []),
    "silver_supplier": ("Suppliers from SAP LFA1.", []),
    "silver_customer": ("Customers, AUTO CDC SCD Type 2 from KNA1 change files; no street / phone / email (vault).",
                        [("__START_AT", "TIMESTAMP"), ("__END_AT", "TIMESTAMP")]),
    "silver_account": ("Salesforce accounts (SCD1) linked to the SAP customer.", [("customer_id", "STRING")]),
    "silver_contact": ("Salesforce business contacts (SCD1); email / phone / names carry UC column masks.",
                       _cols("contact_token, first_name, last_name, email, phone")),
    "silver_pii_vault": ("Tokenized PII vault (CONTACT / PATIENT); UC row filter: privacy readers only.",
                         _cols("token, pii_class, subject_id, attribute, value, source_table")),
    "silver_lot": ("Lots: SAP batch master + MES order + supplier CoA status.", []),
    "silver_genealogy": ("Lot genealogy edges (assembly ← component consumption).", []),
    "silver_serial": ("Serialized units with validated GS1 UDI (01)(11)(17)(10)(21).", [("udi_valid", "BOOLEAN")]),
    "silver_delivery_serial": ("Deliveries ⋈ serials, deduplicated, point-in-time customer version.", []),
    "silver_asset": ("Installed assets (Salesforce); orphan = serial unknown to SAP / MES.", [("orphan", "BOOLEAN")]),
    "silver_implant": ("Implant records: keyed-hash patient_token, age band, sex — no MRN, initials or surgeon.",
                       _cols("patient_token, age_band, sex")),
    "silver_case": ("Salesforce service cases.", []),
    "silver_complaint": ("QMS complaints linked to a serial or lot; description redacted.",
                         _cols("linked_by, description_redacted")),
    "silver_ncr": ("QMS nonconformance reports.", []),
    "silver_capa": ("QMS CAPAs.", []),
    "silver_recall": ("QMS recalls / field actions with declared scope.", []),
    "silver_coa": ("Supplier certificates of analysis per lot and characteristic.", []),
    "silver_process_measurement": ("MES process measurements (SPC input).", []),
    "silver_device_telemetry": ("Flattened, typed device telemetry (valid rows; dropDuplicatesWithinWatermark).",
                                [("message_id", "STRING"), ("serial_number", "STRING"), ("product_code", "STRING"),
                                 ("event_ts", "TIMESTAMP"), ("firmware_version", "STRING"), ("battery_v", "DOUBLE"),
                                 ("battery_soc_pct", "DOUBLE"), ("temp_c", "DOUBLE"), ("motor_current_ma", "DOUBLE"),
                                 ("pressure_kpa", "DOUBLE"), ("flow_rate_ml_h", "DOUBLE"),
                                 ("lead_impedance_kohm", "DOUBLE"), ("runtime_on_battery_min", "DOUBLE"),
                                 ("cell_imbalance_mv", "DOUBLE"), ("alarm_codes", "ARRAY<STRING>"),
                                 ("alarm_count", "INT"), ("rssi_dbm", "DOUBLE"), ("country_code", "STRING"),
                                 ("_ingest_ts", "TIMESTAMP")]),
    "silver_quarantine": ("Rows rejected by expectations (source table, rule, raw record).",
                          [("source_table", "STRING"), ("rule_name", "STRING"), ("record_json", "STRING"),
                           ("_ingest_file", "STRING"), ("quarantined_at", "TIMESTAMP")]),
}
SILVER_PK = {"silver_device_telemetry": ["message_id"], "silver_pii_vault": ["token"]}

# governance tables that are not app datasets
GOV_EXTRA: dict[str, tuple[str, list[tuple[str, str]]]] = {
    "region_access": ("Principal → region grants read by the fn_region_filter row filter.",
                      _cols("principal, region, granted_by, reason") + [("granted_at", "TIMESTAMP")]),
    "pii_readers": ("Principals allowed to read the PII vault / unmasked contact columns.",
                    _cols("principal, pii_class, granted_by, reason") + [("granted_at", "TIMESTAMP")]),
}

# Lakebase mdt_ops tables the app writes / reads (CONTRACT §8)
OPS_TABLES: dict[str, dict[str, Any]] = {
    "live_device_alerts": {"domain": "Telemetry & ML", "pk": ["alert_id"],
                           "comment": "Live device-health alerts upserted by the Structured Streaming job "
                                      "(same columns as gold device_health_alerts).", "columns": []},
    "alert_triage": {"domain": "Telemetry & ML", "pk": ["triage_id"],
                     "comment": "Human triage of an alert (ACKNOWLEDGE / ESCALATE_COMPLAINT / DISMISS_FALSE_POSITIVE).",
                     "columns": [("triage_id", "uuid"), ("alert_id", "text"), ("decision", "text"), ("note", "text"),
                                 ("actor", "text"), ("at", "timestamptz")]},
    "recall_investigation": {"domain": "Recall", "pk": ["investigation_id"],
                             "comment": "Recall investigation with the frozen scope (jsonb) and its sha256 scope hash.",
                             "columns": [("investigation_id", "uuid"), ("title", "text"), ("trigger_lot_ids", "text"),
                                         ("hazard_class", "text"), ("rationale", "text"), ("status", "text"),
                                         ("scope", "jsonb"), ("scope_hash", "text"), ("created_by", "text"),
                                         ("created_at", "timestamptz"), ("updated_at", "timestamptz"),
                                         ("version", "int")]},
    "recall_investigation_device": {"domain": "Recall", "pk": ["investigation_id", "serial_number"],
                                    "comment": "Every device in an investigation's frozen scope.",
                                    "columns": [("investigation_id", "uuid"), ("serial_number", "text"),
                                                ("product_code", "text"), ("finished_lot_id", "text"),
                                                ("lifecycle_status", "text"), ("customer_id", "text"),
                                                ("country_code", "text"), ("patient_token", "text")]},
    "recall_signature": {"domain": "Recall", "pk": ["signature_id"],
                         "comment": "21 CFR Part 11 e-signatures (signer, meaning, reason, scope hash, two-person "
                                    "rule); one APPROVED per investigation (partial UNIQUE).",
                         "columns": [("signature_id", "uuid"), ("investigation_id", "uuid"), ("signer", "text"),
                                     ("meaning", "text"), ("reason", "text"), ("scope_hash", "text"),
                                     ("two_person_rule", "text"), ("signed_at", "timestamptz")]},
    "gdpr_request": {"domain": "Governance", "pk": ["request_id"],
                     "comment": "GDPR erasure requests; one open request per subject (partial UNIQUE).",
                     "columns": [("request_id", "uuid"), ("subject_type", "text"), ("subject_id", "text"),
                                 ("request_type", "text"), ("reason", "text"), ("status", "text"),
                                 ("requested_by", "text"), ("requested_at", "timestamptz"), ("applied_by", "text"),
                                 ("applied_at", "timestamptz"), ("job_run_id", "bigint"), ("evidence", "jsonb")]},
    "app_admin": {"domain": "Governance", "pk": ["email"],
                  "comment": "In-app admin delegation (bootstrap admins come from the deployment, not stored here).",
                  "columns": [("email", "text"), ("granted_by", "text"), ("granted_at", "timestamptz"),
                              ("reason", "text"), ("revoked_by", "text"), ("revoked_at", "timestamptz"),
                              ("revoke_reason", "text")]},
    "audit_log": {"domain": "Governance", "pk": ["id"],
                  "comment": "Append-only audit of every governed write (actor, action, target, detail).",
                  "columns": [("id", "bigserial"), ("at", "timestamptz"), ("actor", "text"), ("action", "text"),
                              ("target", "text"), ("detail", "jsonb")]},
}

DOMAIN_OF: dict[str, str] = {
    **{t: "Traceability" for t in (
        "bronze_sap_mara", "bronze_sap_kna1", "bronze_sap_mch1", "bronze_sap_deliveries", "bronze_sap_serials",
        "bronze_sf_account", "bronze_sf_asset", "bronze_sf_implant", "bronze_mes_production_order",
        "bronze_mes_genealogy", "bronze_mes_serial_assignment", "ref_product", "ref_country", "silver_material",
        "silver_customer", "silver_account", "silver_lot", "silver_genealogy", "silver_serial",
        "silver_delivery_serial", "silver_asset", "silver_implant")},
    **{t: "Manufacturing Quality" for t in (
        "bronze_sap_lfa1", "bronze_mes_process_measurement", "bronze_qms_ncr", "bronze_qms_capa",
        "bronze_qms_supplier_coa", "silver_supplier", "silver_ncr", "silver_capa", "silver_coa",
        "silver_process_measurement")},
    **{t: "Post-market" for t in ("bronze_sf_case", "bronze_qms_complaint", "silver_case", "silver_complaint",
                                  "ref_failure_mode")},
    **{t: "Recall" for t in ("bronze_qms_recall", "silver_recall")},
    **{t: "Telemetry & ML" for t in ("bronze_iot_telemetry", "silver_device_telemetry", "ref_alarm_code")},
    "silver_quarantine": "Data Quality",
    **{t: "Governance" for t in ("bronze_sf_contact", "silver_contact", "silver_pii_vault", "region_access",
                                 "pii_readers")},
}

_ALL_BRONZE = tuple(BRONZE)
LINEAGE: dict[str, tuple[str, ...]] = {
    "silver_material": ("bronze_sap_mara", "ref_product"),
    "silver_supplier": ("bronze_sap_lfa1",),
    "silver_customer": ("bronze_sap_kna1", "ref_country"),
    "silver_account": ("bronze_sf_account", "silver_customer"),
    "silver_contact": ("bronze_sf_contact",),
    "silver_pii_vault": ("bronze_sf_contact", "bronze_sf_implant", "bronze_sap_kna1"),
    "silver_lot": ("bronze_sap_mch1", "bronze_mes_production_order", "bronze_qms_supplier_coa"),
    "silver_genealogy": ("bronze_mes_genealogy",),
    "silver_serial": ("bronze_mes_serial_assignment",),
    "silver_delivery_serial": ("bronze_sap_deliveries", "bronze_sap_serials", "silver_customer"),
    "silver_asset": ("bronze_sf_asset", "silver_serial"),
    "silver_implant": ("bronze_sf_implant",),
    "silver_case": ("bronze_sf_case",),
    "silver_complaint": ("bronze_qms_complaint", "silver_serial", "silver_case"),
    "silver_ncr": ("bronze_qms_ncr",),
    "silver_capa": ("bronze_qms_capa",),
    "silver_recall": ("bronze_qms_recall",),
    "silver_coa": ("bronze_qms_supplier_coa",),
    "silver_process_measurement": ("bronze_mes_process_measurement",),
    "silver_device_telemetry": ("bronze_iot_telemetry", "silver_serial"),
    "silver_quarantine": _ALL_BRONZE,
    "gold_device_trace": ("silver_serial", "silver_lot", "silver_material", "silver_genealogy",
                          "silver_delivery_serial", "silver_customer", "silver_asset", "silver_implant",
                          "silver_complaint", "silver_recall", "silver_device_telemetry", "ref_product",
                          "ref_country"),
    "gold_lot_closure": ("silver_genealogy", "silver_lot", "silver_material"),
    "gold_genealogy_edges": ("silver_genealogy", "silver_lot", "silver_material"),
    "gold_lot_summary": ("silver_lot", "silver_material", "silver_supplier", "silver_serial", "silver_delivery_serial",
                         "silver_ncr", "silver_complaint", "silver_coa", "silver_capa", "silver_recall",
                         "gold_spc_points", "gold_lot_closure"),
    "gold_quality_kpis_monthly": ("silver_serial", "silver_ncr", "silver_delivery_serial", "silver_asset",
                                  "silver_complaint", "silver_capa", "silver_recall"),
    "gold_complaints": ("silver_complaint", "silver_serial", "silver_recall", "ref_failure_mode", "ref_country"),
    "gold_complaint_signals": ("gold_complaints",),
    "gold_spc_points": ("silver_process_measurement",),
    "gold_ncr_pareto": ("silver_ncr",),
    "gold_device_health_daily": ("silver_device_telemetry", "ref_alarm_code"),
    "gold_device_features_weekly": ("gold_device_health_daily", "gold_device_trace", "gold_lot_summary",
                                    "gold_complaints"),
    "gold_recall_scope": ("silver_recall", "gold_lot_closure", "gold_device_trace"),
    "gold_recall_affected_devices": ("gold_recall_scope", "gold_device_trace"),
    "gold_recall_summary": ("gold_recall_scope", "gold_recall_affected_devices", "gold_complaints"),
    "gold_market_exposure": ("gold_device_trace", "gold_complaints", "ref_country"),
    "gold_supplier_quality": ("silver_supplier", "silver_coa", "silver_ncr", "gold_lot_closure", "gold_complaints",
                              "gold_recall_affected_devices"),
    "gold_dim_customer": ("silver_customer",),
    "gold_dq_quarantine_summary": ("silver_quarantine",),
    "device_failure_risk": ("gold_device_features_weekly",),
    "device_failure_risk_history": ("gold_device_features_weekly",),
    "ml_model_metrics": ("gold_device_features_weekly",),
    "ml_feature_importance": ("gold_device_features_weekly",),
    "ml_lead_time": ("device_failure_risk_history", "gold_device_features_weekly"),
    "device_health_alerts": ("silver_device_telemetry",),
}


def upstream(table: str) -> list[str]:
    return list(LINEAGE.get(table, ()))


def downstream(table: str) -> list[str]:
    return sorted(t for t, ups in LINEAGE.items() if table in ups)
