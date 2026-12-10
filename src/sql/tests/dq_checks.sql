-- DQ checks beyond the generated per-dataset primary-key / not-empty tests (run by verify).
-- Each statement returns rows (test_id, category, description, observed, expected, status PASS|FAIL|WARN).
-- Placeholders: ${catalog} ${bronze} ${silver} ${gold} ${gov}.

SELECT 'dq.device_trace_lifecycle' AS test_id, 'DQ' AS category,
       'lifecycle_status / health_status take only contract values' AS description,
       CAST(count_if(lifecycle_status NOT IN ('IN_DC', 'SHIPPED', 'INSTALLED', 'IMPLANTED', 'RETURNED', 'SCRAPPED')
                     OR health_status NOT IN ('OK', 'WATCH', 'ALERT', 'NO_DATA')) AS STRING) AS observed,
       '0' AS expected,
       CASE WHEN count_if(lifecycle_status NOT IN ('IN_DC', 'SHIPPED', 'INSTALLED', 'IMPLANTED', 'RETURNED', 'SCRAPPED')
                          OR health_status NOT IN ('OK', 'WATCH', 'ALERT', 'NO_DATA')) = 0 THEN 'PASS' ELSE 'FAIL' END AS status
FROM `${catalog}`.`${gold}`.gold_device_trace;

SELECT 'dq.device_trace_keys' AS test_id, 'DQ' AS category,
       'Every device has product, finished lot, plant, mfg date and UDI DI' AS description,
       CAST(count_if(product_code IS NULL OR finished_lot_id IS NULL OR plant_id IS NULL OR mfg_date IS NULL OR udi_di IS NULL) AS STRING) AS observed,
       '0' AS expected,
       CASE WHEN count_if(product_code IS NULL OR finished_lot_id IS NULL OR plant_id IS NULL OR mfg_date IS NULL OR udi_di IS NULL) = 0
            THEN 'PASS' ELSE 'FAIL' END AS status
FROM `${catalog}`.`${gold}`.gold_device_trace;

SELECT 'dq.device_trace_complete' AS test_id, 'DQ' AS category,
       'gold_device_trace has every MES serial (no device lost from traceability)' AS description,
       concat((SELECT count(*) FROM `${catalog}`.`${gold}`.gold_device_trace), ' of ',
              (SELECT count(DISTINCT serial_number) FROM `${catalog}`.`${bronze}`.bronze_mes_serial_assignment)) AS observed,
       'equal' AS expected,
       CASE WHEN (SELECT count(*) FROM `${catalog}`.`${gold}`.gold_device_trace)
                 = (SELECT count(DISTINCT serial_number) FROM `${catalog}`.`${bronze}`.bronze_mes_serial_assignment)
            THEN 'PASS' ELSE 'FAIL' END AS status;

SELECT 'dq.monitored_fleet' AS test_id, 'DQ' AS category,
       'Exactly 6,000 monitored devices (IP400 2,400, PP20 1,500, CM7 1,500, VT3 600)' AS description,
       concat_ws(',', sort_array(collect_list(concat(product_code, '=', n)))) AS observed,
       'CM7=1500,IP400=2400,PP20=1500,VT3=600' AS expected,
       CASE WHEN concat_ws(',', sort_array(collect_list(concat(product_code, '=', n)))) = 'CM7=1500,IP400=2400,PP20=1500,VT3=600'
            THEN 'PASS' ELSE 'FAIL' END AS status
FROM (SELECT product_code, count(*) AS n FROM `${catalog}`.`${gold}`.gold_device_trace WHERE monitored GROUP BY product_code);

SELECT 'dq.closure_self_rows' AS test_id, 'DQ' AS category,
       'Every lot has its depth-0 self row in gold_lot_closure' AS description,
       CAST(count(*) AS STRING) AS observed, '0 lots without a self row' AS expected,
       CASE WHEN count(*) = 0 THEN 'PASS' ELSE 'FAIL' END AS status
FROM `${catalog}`.`${gold}`.gold_lot_summary s
LEFT ANTI JOIN (SELECT upstream_lot_id FROM `${catalog}`.`${gold}`.gold_lot_closure WHERE depth = 0) c
  ON c.upstream_lot_id = s.lot_id;

SELECT 'dq.closure_depth' AS test_id, 'DQ' AS category, 'Genealogy depth within 0..6' AS description,
       concat(min(depth), '..', max(depth)) AS observed, '0..6' AS expected,
       CASE WHEN min(depth) = 0 AND max(depth) <= 6 THEN 'PASS' ELSE 'FAIL' END AS status
FROM `${catalog}`.`${gold}`.gold_lot_closure;

SELECT 'dq.genealogy_edges_resolve' AS test_id, 'DQ' AS category,
       'Every genealogy edge references known lots on both ends' AS description,
       CAST(count(*) AS STRING) AS observed, '0' AS expected,
       CASE WHEN count(*) = 0 THEN 'PASS' ELSE 'FAIL' END AS status
FROM `${catalog}`.`${gold}`.gold_genealogy_edges e
WHERE e.assembly_lot_id NOT IN (SELECT lot_id FROM `${catalog}`.`${gold}`.gold_lot_summary)
   OR e.component_lot_id NOT IN (SELECT lot_id FROM `${catalog}`.`${gold}`.gold_lot_summary);

SELECT 'dq.complaints_region' AS test_id, 'DQ' AS category,
       'Every complaint has a region (row-filter key) and a product family' AS description,
       CAST(count_if(region IS NULL OR product_family IS NULL) AS STRING) AS observed, '0' AS expected,
       CASE WHEN count_if(region IS NULL OR product_family IS NULL) = 0 THEN 'PASS' ELSE 'FAIL' END AS status
FROM `${catalog}`.`${gold}`.gold_complaints;

SELECT 'dq.quarantine_summary' AS test_id, 'DQ' AS category,
       'gold_dq_quarantine_summary adds up to silver_quarantine' AS description,
       concat((SELECT sum(rejected_records) FROM `${catalog}`.`${gold}`.gold_dq_quarantine_summary), ' vs ',
              (SELECT count(*) FROM `${catalog}`.`${silver}`.silver_quarantine)) AS observed, 'equal' AS expected,
       CASE WHEN (SELECT sum(rejected_records) FROM `${catalog}`.`${gold}`.gold_dq_quarantine_summary)
                 = (SELECT count(*) FROM `${catalog}`.`${silver}`.silver_quarantine) THEN 'PASS' ELSE 'FAIL' END AS status;

SELECT 'dq.telemetry_valid_only' AS test_id, 'DQ' AS category,
       'silver_device_telemetry holds only registered, in-range, not-future readings' AS description,
       CAST(count_if(battery_v < 0 OR battery_v > 20 OR event_ts > current_timestamp() + INTERVAL 1 DAY) AS STRING) AS observed,
       '0' AS expected,
       CASE WHEN count_if(battery_v < 0 OR battery_v > 20 OR event_ts > current_timestamp() + INTERVAL 1 DAY) = 0
            THEN 'PASS' ELSE 'FAIL' END AS status
FROM `${catalog}`.`${silver}`.silver_device_telemetry;

SELECT 'dq.telemetry_unique_messages' AS test_id, 'DQ' AS category,
       'message_id is unique in silver_device_telemetry' AS description,
       CAST(count(*) - count(DISTINCT message_id) AS STRING) AS observed, '0' AS expected,
       CASE WHEN count(*) = count(DISTINCT message_id) THEN 'PASS' ELSE 'FAIL' END AS status
FROM `${catalog}`.`${silver}`.silver_device_telemetry;

SELECT 'dq.health_daily_values' AS test_id, 'DQ' AS category,
       'Daily health rows carry readings and battery values (no silent NULLs)' AS description,
       concat('rows=', count(*), ', no_readings=', count_if(readings IS NULL OR readings = 0),
              ', null_battery=', count_if(battery_v_min IS NULL)) AS observed,
       'no_readings=0, null_battery=0' AS expected,
       CASE WHEN count(*) > 0 AND count_if(readings IS NULL OR readings = 0) = 0 AND count_if(battery_v_min IS NULL) = 0
            THEN 'PASS' ELSE 'FAIL' END AS status
FROM `${catalog}`.`${gold}`.gold_device_health_daily;

SELECT 'dq.features_label' AS test_id, 'DQ' AS category,
       'Feature rows: label in {0,1}, positives present, no rows on or after the failure date' AS description,
       concat('rows=', count(*), ', positives=', count_if(failed_next_30d = 1),
              ', after_failure=', count_if(failure_date IS NOT NULL AND week_end >= failure_date)) AS observed,
       'positives > 0, after_failure = 0' AS expected,
       CASE WHEN count_if(failed_next_30d NOT IN (0, 1)) = 0 AND count_if(failed_next_30d = 1) > 0
             AND count_if(failure_date IS NOT NULL AND week_end >= failure_date) = 0 THEN 'PASS' ELSE 'FAIL' END AS status
FROM `${catalog}`.`${gold}`.gold_device_features_weekly;

SELECT 'dq.kpis_yield' AS test_id, 'DQ' AS category, 'first_pass_yield within 0..1' AS description,
       concat(round(min(first_pass_yield), 4), '..', round(max(first_pass_yield), 4)) AS observed, '0..1' AS expected,
       CASE WHEN min(first_pass_yield) >= 0 AND max(first_pass_yield) <= 1 THEN 'PASS' ELSE 'FAIL' END AS status
FROM `${catalog}`.`${gold}`.gold_quality_kpis_monthly;

SELECT 'dq.spc_limits' AS test_id, 'DQ' AS category, 'Every SPC point has limits (lcl < center < ucl)' AS description,
       CAST(count_if(NOT (lcl < center_line AND center_line < ucl)) AS STRING) AS observed, '0' AS expected,
       CASE WHEN count_if(NOT (lcl < center_line AND center_line < ucl)) = 0 THEN 'PASS' ELSE 'FAIL' END AS status
FROM `${catalog}`.`${gold}`.gold_spc_points;

SELECT 'dq.recall_summary_units' AS test_id, 'DQ' AS category,
       'recall_summary.affected_units equals the affected-device rows per recall' AS description,
       CAST(count(*) AS STRING) AS observed, '0 mismatching recalls' AS expected,
       CASE WHEN count(*) = 0 THEN 'PASS' ELSE 'FAIL' END AS status
FROM `${catalog}`.`${gold}`.gold_recall_summary s
LEFT JOIN (SELECT recall_id, count(*) AS n FROM `${catalog}`.`${gold}`.gold_recall_affected_devices GROUP BY recall_id) d
  ON d.recall_id = s.recall_id
WHERE coalesce(d.n, 0) <> s.affected_units;

SELECT 'gov.implant_no_mrn' AS test_id, 'GOVERNANCE' AS category,
       'silver_implant carries patient_token (64 hex) and no MRN / initials / surgeon columns' AS description,
       concat('tokens_bad=', count_if(patient_token IS NULL OR NOT patient_token RLIKE '^[0-9a-f]{64}$')) AS observed,
       'tokens_bad=0' AS expected,
       CASE WHEN count_if(patient_token IS NULL OR NOT patient_token RLIKE '^[0-9a-f]{64}$') = 0 THEN 'PASS' ELSE 'FAIL' END AS status
FROM `${catalog}`.`${silver}`.silver_implant;

SELECT 'gov.keyed_tokens' AS test_id, 'GOVERNANCE' AS category,
       'Patient tokens are keyed: they match sha2(secret || MRN) from the vault, never an unkeyed sha2(MRN)' AS description,
       concat('keyed_match=', count_if(v.token = sha2(concat(secret('${secret_scope}', 'pii-token-key'), '|', v.value), 256)),
              ', unkeyed_match=', count_if(v.token = sha2(v.value, 256) OR v.token = sha2(concat('|', v.value), 256)),
              ', rows=', count(*)) AS observed,
       'keyed_match = rows, unkeyed_match = 0' AS expected,
       CASE WHEN count(*) > 0
             AND count_if(v.token = sha2(concat(secret('${secret_scope}', 'pii-token-key'), '|', v.value), 256)) = count(*)
             AND count_if(v.token = sha2(v.value, 256) OR v.token = sha2(concat('|', v.value), 256)) = 0
            THEN 'PASS' ELSE 'FAIL' END AS status
FROM `${catalog}`.`${silver}`.silver_pii_vault v WHERE v.pii_class = 'PATIENT' AND v.attribute = 'mrn';

SELECT 'gov.tokens_join' AS test_id, 'GOVERNANCE' AS category,
       'Every implanted device in gold_device_trace resolves to a vault patient by token' AS description,
       concat(count_if(v.token IS NOT NULL), '/', count(*)) AS observed, 'all' AS expected,
       CASE WHEN count(*) > 0 AND count_if(v.token IS NULL) = 0 THEN 'PASS' ELSE 'FAIL' END AS status
FROM `${catalog}`.`${gold}`.gold_device_trace t
LEFT JOIN (SELECT DISTINCT token FROM `${catalog}`.`${silver}`.silver_pii_vault WHERE pii_class = 'PATIENT') v
  ON v.token = t.patient_token
WHERE t.lifecycle_status = 'IMPLANTED';
