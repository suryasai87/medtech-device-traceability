-- TRUTH checks: every planted signal S1-S7 of ref_truth_manifest is re-found from the tables (run by verify).
-- Each statement returns rows (test_id, category, description, observed, expected, status PASS|FAIL|WARN).
-- Placeholders: ${catalog} ${bronze} ${silver} ${gold} ${gov}.

-- S1 ---------------------------------------------------------------------------------------------------------------
SELECT 's1.pack_lots' AS test_id, 'TRUTH' AS category,
       'Cell lot CL-24117 is consumed by exactly the battery-pack lots BP-26-0031/32/33/36' AS description,
       concat_ws(',', sort_array(collect_set(downstream_lot_id))) AS observed,
       'BP-26-0031,BP-26-0032,BP-26-0033,BP-26-0036' AS expected,
       CASE WHEN concat_ws(',', sort_array(collect_set(downstream_lot_id))) = 'BP-26-0031,BP-26-0032,BP-26-0033,BP-26-0036'
            THEN 'PASS' ELSE 'FAIL' END AS status
FROM `${catalog}`.`${gold}`.gold_lot_closure
WHERE upstream_lot_id = 'CL-24117' AND depth = 1;

SELECT 's1.finished_lots' AS test_id, 'TRUTH' AS category,
       'CL-24117 reaches 9 IP400 lots FL-IP400-26-0141..0149 + FL-VT3-26-0018 (genealogy closure)' AS description,
       concat_ws(',', sort_array(collect_set(downstream_lot_id))) AS observed,
       'FL-IP400-26-0141..FL-IP400-26-0149,FL-VT3-26-0018' AS expected,
       CASE WHEN concat_ws(',', sort_array(collect_set(downstream_lot_id))) =
                 'FL-IP400-26-0141,FL-IP400-26-0142,FL-IP400-26-0143,FL-IP400-26-0144,FL-IP400-26-0145,FL-IP400-26-0146,FL-IP400-26-0147,FL-IP400-26-0148,FL-IP400-26-0149,FL-VT3-26-0018'
            THEN 'PASS' ELSE 'FAIL' END AS status
FROM `${catalog}`.`${gold}`.gold_lot_closure
WHERE upstream_lot_id = 'CL-24117' AND downstream_material_type = 'FERT';

SELECT 's1.affected_units' AS test_id, 'TRUTH' AS category,
       'Serialized units downstream of CL-24117 = ~1,800 (+/- 10 %)' AS description,
       CAST(count(*) AS STRING) AS observed, '1620..1980' AS expected,
       CASE WHEN count(*) BETWEEN 1620 AND 1980 THEN 'PASS' ELSE 'FAIL' END AS status
FROM `${catalog}`.`${gold}`.gold_device_trace t
JOIN `${catalog}`.`${gold}`.gold_lot_closure c ON c.downstream_lot_id = t.finished_lot_id
WHERE c.upstream_lot_id = 'CL-24117';

SELECT 's1.missed_by_qms' AS test_id, 'TRUTH' AS category,
       'gold_recall_scope has exactly one MISSED_BY_QMS lot: FL-VT3-26-0018 in RCL-2026-007' AS description,
       concat_ws(',', collect_list(concat(recall_id, ':', lot_id))) AS observed,
       'RCL-2026-007:FL-VT3-26-0018' AS expected,
       CASE WHEN count(*) = 1 AND max(lot_id) = 'FL-VT3-26-0018' AND max(recall_id) = 'RCL-2026-007'
            THEN 'PASS' ELSE 'FAIL' END AS status
FROM `${catalog}`.`${gold}`.gold_recall_scope WHERE scope_gap = 'MISSED_BY_QMS';

SELECT 's1.qms_scope_match' AS test_id, 'TRUTH' AS category,
       'RCL-2026-007: the 9 IP400 lots are MATCH (QMS scope = genealogy)' AS description,
       CAST(count_if(scope_gap = 'MATCH') AS STRING) AS observed, '9' AS expected,
       CASE WHEN count_if(scope_gap = 'MATCH') = 9 THEN 'PASS' ELSE 'FAIL' END AS status
FROM `${catalog}`.`${gold}`.gold_recall_scope WHERE recall_id = 'RCL-2026-007';

WITH s1 AS (
  SELECT t.serial_number, t.complaint_count FROM `${catalog}`.`${gold}`.gold_device_trace t
  WHERE t.finished_lot_id IN (SELECT downstream_lot_id FROM `${catalog}`.`${gold}`.gold_lot_closure
                              WHERE upstream_lot_id = 'CL-24117' AND downstream_material_type = 'FERT')),
f AS (SELECT DISTINCT serial_number FROM `${catalog}`.`${silver}`.silver_complaint WHERE failure_mode_code = 'BATT-SHUTDOWN')
SELECT 's1.failure_rate' AS test_id, 'TRUTH' AS category,
       'Share of affected units with an unexpected-shutdown complaint ~9 %' AS description,
       CAST(round(count(f.serial_number) / count(*), 4) AS STRING) AS observed, '0.07..0.11' AS expected,
       CASE WHEN count(f.serial_number) / count(*) BETWEEN 0.07 AND 0.11 THEN 'PASS' ELSE 'FAIL' END AS status
FROM s1 LEFT JOIN f ON f.serial_number = s1.serial_number;

WITH b AS (
  SELECT t.serial_number FROM `${catalog}`.`${gold}`.gold_device_trace t
  WHERE t.product_code = 'IP400' AND t.lifecycle_status IN ('INSTALLED', 'RETURNED')
    AND t.finished_lot_id NOT IN (SELECT downstream_lot_id FROM `${catalog}`.`${gold}`.gold_lot_closure
                                  WHERE upstream_lot_id = 'CL-24117')),
f AS (SELECT DISTINCT serial_number FROM `${catalog}`.`${silver}`.silver_complaint WHERE failure_mode_code = 'BATT-SHUTDOWN')
SELECT 's1.baseline_rate' AS test_id, 'TRUTH' AS category,
       'Unaffected installed IP400 units with an unexpected-shutdown complaint <= 0.6 %' AS description,
       CAST(round(count(f.serial_number) / count(*), 5) AS STRING) AS observed, '<= 0.006' AS expected,
       CASE WHEN count(f.serial_number) / count(*) <= 0.006 THEN 'PASS' ELSE 'FAIL' END AS status
FROM b LEFT JOIN f ON f.serial_number = b.serial_number;

SELECT 's1.reportable' AS test_id, 'TRUTH' AS category,
       'BATT-SHUTDOWN complaints on affected lots: >= 10 MDR-reportable, no deaths' AS description,
       concat('reportable=', count_if(reportable), ', deaths=', count_if(patient_involvement = 'DEATH')) AS observed,
       'reportable>=10, deaths=0' AS expected,
       CASE WHEN count_if(reportable) >= 10 AND count_if(patient_involvement = 'DEATH') = 0 THEN 'PASS' ELSE 'FAIL' END AS status
FROM `${catalog}`.`${silver}`.silver_complaint
WHERE failure_mode_code = 'BATT-SHUTDOWN'
  AND lot_id IN (SELECT downstream_lot_id FROM `${catalog}`.`${gold}`.gold_lot_closure WHERE upstream_lot_id = 'CL-24117');

WITH s AS (SELECT * FROM `${catalog}`.`${gold}`.gold_complaint_signals
           WHERE product_code = 'IP400' AND failure_mode_code = 'BATT-SHUTDOWN' AND signal)
SELECT 's1.signal_lot_related' AS test_id, 'TRUTH' AS category,
       'IP400 BATT-SHUTDOWN signal: latest signal week LOT_RELATED, >= 80 % of signal weeks LOT_RELATED, none FIRMWARE_RELATED' AS description,
       concat('signal_weeks=', count(*), ', lot_related=', count_if(classification = 'LOT_RELATED'),
              ', latest=', max_by(classification, week_start), ', first=', CAST(min(week_start) AS STRING)) AS observed,
       'latest LOT_RELATED, share >= 0.8, firmware 0' AS expected,
       CASE WHEN count(*) > 0 AND max_by(classification, week_start) = 'LOT_RELATED'
             AND count_if(classification = 'LOT_RELATED') / count(*) >= 0.8
             AND count_if(classification = 'FIRMWARE_RELATED') = 0 THEN 'PASS' ELSE 'FAIL' END AS status
FROM s;

WITH fails AS (
  SELECT c.serial_number, min(c.event_date) AS failure_date
  FROM `${catalog}`.`${silver}`.silver_complaint c
  WHERE c.failure_mode_code = 'BATT-SHUTDOWN' AND c.event_date >= DATE'2026-09-15'
    AND c.lot_id IN (SELECT downstream_lot_id FROM `${catalog}`.`${gold}`.gold_lot_closure WHERE upstream_lot_id = 'CL-24117')
  GROUP BY c.serial_number),
sag AS (
  SELECT f.serial_number, min(h.battery_v_min) AS vmin
  FROM fails f JOIN `${catalog}`.`${gold}`.gold_device_health_daily h
    ON h.serial_number = f.serial_number AND h.day BETWEEN date_sub(f.failure_date, 21) AND f.failure_date
  GROUP BY f.serial_number)
SELECT 's1.battery_sag' AS test_id, 'TRUTH' AS category,
       'Monitored affected units that failed show under-load battery_v below 10.8 V in the 3 weeks before failure' AS description,
       concat(count_if(vmin < 10.8), '/', count(*)) AS observed, '>= 80 % of monitored failures' AS expected,
       CASE WHEN count(*) > 0 AND count_if(vmin < 10.8) / count(*) >= 0.8 THEN 'PASS' ELSE 'FAIL' END AS status
FROM sag;

-- S2 ---------------------------------------------------------------------------------------------------------------
SELECT 's2.first_spc_violation' AS test_id, 'TRUTH' AS category,
       'PP20 IE1-L2 SEAL seal_temp_c: first Western Electric violation 2026-08-25..2026-09-05' AS description,
       CAST(max(first_violation_date) AS STRING) AS observed, '2026-08-25..2026-09-05' AS expected,
       CASE WHEN max(first_violation_date) BETWEEN DATE'2026-08-25' AND DATE'2026-09-05' THEN 'PASS' ELSE 'FAIL' END AS status
FROM `${catalog}`.`${gold}`.gold_spc_points
WHERE line_id = 'IE1-L2' AND step = 'SEAL' AND parameter = 'seal_temp_c';

SELECT 's2.first_signal_week' AS test_id, 'TRUTH' AS category,
       'PP20 LEAK-SEAL complaint signal: first_signal_week 2026-10-12..2026-10-26' AS description,
       CAST(max(first_signal_week) AS STRING) AS observed, '2026-10-12..2026-10-26' AS expected,
       CASE WHEN max(first_signal_week) BETWEEN DATE'2026-10-12' AND DATE'2026-10-26' THEN 'PASS' ELSE 'FAIL' END AS status
FROM `${catalog}`.`${gold}`.gold_complaint_signals WHERE product_code = 'PP20' AND failure_mode_code = 'LEAK-SEAL';

WITH v AS (SELECT max(first_violation_date) AS d FROM `${catalog}`.`${gold}`.gold_spc_points
           WHERE line_id = 'IE1-L2' AND step = 'SEAL' AND parameter = 'seal_temp_c'),
s AS (SELECT max(first_signal_week) AS d FROM `${catalog}`.`${gold}`.gold_complaint_signals
      WHERE product_code = 'PP20' AND failure_mode_code = 'LEAK-SEAL')
SELECT 's2.spc_lead' AS test_id, 'TRUTH' AS category,
       'SPC flags the drift at least 5 weeks before the complaint signal' AS description,
       CAST(datediff(s.d, v.d) AS STRING) AS observed, '>= 35 days' AS expected,
       CASE WHEN datediff(s.d, v.d) >= 35 THEN 'PASS' ELSE 'FAIL' END AS status
FROM v CROSS JOIN s;

SELECT 's2.ncr_rise' AS test_id, 'TRUTH' AS category,
       'SEAL-LEAK NCRs on PP20 rise from September 2026' AS description,
       concat('before_aug=', count_if(opened_date < DATE'2026-08-01'), ', sep_oct=',
              count_if(opened_date BETWEEN DATE'2026-09-01' AND DATE'2026-10-31')) AS observed,
       'sep_oct > before_aug' AS expected,
       CASE WHEN count_if(opened_date BETWEEN DATE'2026-09-01' AND DATE'2026-10-31') > count_if(opened_date < DATE'2026-08-01')
            THEN 'PASS' ELSE 'FAIL' END AS status
FROM `${catalog}`.`${silver}`.silver_ncr WHERE defect_code = 'SEAL-LEAK';

-- S3 ---------------------------------------------------------------------------------------------------------------
WITH s AS (SELECT * FROM `${catalog}`.`${gold}`.gold_complaint_signals
           WHERE product_code = 'CM7' AND failure_mode_code = 'FW-FALSE-ALARM' AND signal)
SELECT 's3.firmware_related' AS test_id, 'TRUTH' AS category,
       'CM7 FW-FALSE-ALARM signal: latest signal week FIRMWARE_RELATED / top_firmware 3.8.0 / lot_concentration < 0.25; >= 80 % of signal weeks FIRMWARE_RELATED, none LOT_RELATED' AS description,
       concat('signal_weeks=', count(*), ', firmware_related=', count_if(classification = 'FIRMWARE_RELATED'),
              ', latest=', max_by(classification, week_start), '/', max_by(top_firmware, week_start), '/',
              CAST(round(max_by(lot_concentration, week_start), 3) AS STRING),
              ', max_lot_conc=', CAST(round(max(lot_concentration), 3) AS STRING)) AS observed,
       'latest FIRMWARE_RELATED/3.8.0/<0.25, share >= 0.8, lot_related 0' AS expected,
       CASE WHEN count(*) > 0 AND max_by(classification, week_start) = 'FIRMWARE_RELATED'
             AND max_by(top_firmware, week_start) = '3.8.0' AND max_by(lot_concentration, week_start) < 0.25
             AND count_if(classification = 'FIRMWARE_RELATED') / count(*) >= 0.8
             AND count_if(classification = 'LOT_RELATED') = 0 AND max(lot_concentration) < 0.25
            THEN 'PASS' ELSE 'FAIL' END AS status
FROM s;

WITH r AS (
  SELECT firmware_version = '3.8.0' AS on_380, sum(lead_off_alarm_count) / sum(readings) AS rate
  FROM `${catalog}`.`${gold}`.gold_device_health_daily WHERE product_code = 'CM7' GROUP BY 1)
SELECT 's3.lead_off_multiplier' AS test_id, 'TRUTH' AS category,
       'E-LEAD-OFF rate per reading on firmware 3.8.0 is ~6x the other CM7 firmware' AS description,
       CAST(round(max(CASE WHEN on_380 THEN rate END) / max(CASE WHEN NOT on_380 THEN rate END), 2) AS STRING) AS observed,
       '4..8' AS expected,
       CASE WHEN max(CASE WHEN on_380 THEN rate END) / max(CASE WHEN NOT on_380 THEN rate END) BETWEEN 4 AND 8
            THEN 'PASS' ELSE 'FAIL' END AS status
FROM r;

SELECT 's3.fsn_firmware_scope' AS test_id, 'TRUTH' AS category,
       'FSN-2026-011 is scoped by firmware: affected devices all FIRMWARE basis, CM7 only' AS description,
       concat('devices=', count(*), ', non_firmware=', count_if(scope_basis <> 'FIRMWARE'), ', non_cm7=', count_if(product_code <> 'CM7')) AS observed,
       'devices > 500, 0, 0' AS expected,
       CASE WHEN count(*) > 500 AND count_if(scope_basis <> 'FIRMWARE') = 0 AND count_if(product_code <> 'CM7') = 0
            THEN 'PASS' ELSE 'FAIL' END AS status
FROM `${catalog}`.`${gold}`.gold_recall_affected_devices WHERE recall_id = 'FSN-2026-011';

-- S4 ---------------------------------------------------------------------------------------------------------------
WITH l AS (SELECT DISTINCT downstream_lot_id FROM `${catalog}`.`${gold}`.gold_lot_closure
           WHERE upstream_lot_id = 'TI-5531' AND downstream_material_type = 'FERT'),
t AS (SELECT * FROM `${catalog}`.`${gold}`.gold_device_trace WHERE finished_lot_id IN (SELECT downstream_lot_id FROM l))
SELECT 's4.implant_what_if' AS test_id, 'TRUTH' AS category,
       'TI-5531 -> 6 TK9 lots, ~300 units, ~220 implanted in >= 25 hospitals in US, DE, GB, JP; patients tokenized' AS description,
       concat('lots=', (SELECT count(*) FROM l), ', units=', count(*), ', implanted=', count_if(lifecycle_status = 'IMPLANTED'),
              ', hospitals=', count(DISTINCT CASE WHEN lifecycle_status = 'IMPLANTED' THEN install_account_id END),
              ', countries=', concat_ws('|', sort_array(collect_set(CASE WHEN lifecycle_status = 'IMPLANTED' THEN country_code END))),
              ', tokens_missing=', count_if(lifecycle_status = 'IMPLANTED' AND patient_token IS NULL)) AS observed,
       'lots=6, units 270..330, implanted 190..250, hospitals>=25, DE|GB|JP|US, 0' AS expected,
       CASE WHEN (SELECT count(*) FROM l) = 6 AND count(*) BETWEEN 270 AND 330
             AND count_if(lifecycle_status = 'IMPLANTED') BETWEEN 190 AND 250
             AND count(DISTINCT CASE WHEN lifecycle_status = 'IMPLANTED' THEN install_account_id END) >= 25
             AND concat_ws('|', sort_array(collect_set(CASE WHEN lifecycle_status = 'IMPLANTED' THEN country_code END))) = 'DE|GB|JP|US'
             AND count_if(lifecycle_status = 'IMPLANTED' AND patient_token IS NULL) = 0
            THEN 'PASS' ELSE 'FAIL' END AS status
FROM t;

SELECT 's4.coa_concession' AS test_id, 'TRUTH' AS category,
       'TI-5531 CoA oxygen 0.14 % > 0.13 % accepted as CONCESSION under DEV-2026-019' AS description,
       concat(max(result), ' ', max(deviation_id), ' ', CAST(max(value) AS STRING)) AS observed,
       'CONCESSION DEV-2026-019 0.14' AS expected,
       CASE WHEN max(result) = 'CONCESSION' AND max(deviation_id) = 'DEV-2026-019' AND max(value) > max(usl)
            THEN 'PASS' ELSE 'FAIL' END AS status
FROM `${catalog}`.`${silver}`.silver_coa WHERE lot_id = 'TI-5531';

-- S5 ---------------------------------------------------------------------------------------------------------------
SELECT 's5.sap_duplicate_serial_rows' AS test_id, 'TRUTH' AS category,
       'Exactly 12 duplicate SAP delivery-serial rows, removed in silver' AS description,
       CAST((SELECT count(*) FROM `${catalog}`.`${bronze}`.bronze_sap_serials)
            - (SELECT count(*) FROM `${catalog}`.`${silver}`.silver_delivery_serial) AS STRING) AS observed,
       '12' AS expected,
       CASE WHEN (SELECT count(*) FROM `${catalog}`.`${bronze}`.bronze_sap_serials)
                 - (SELECT count(*) FROM `${catalog}`.`${silver}`.silver_delivery_serial) = 12 THEN 'PASS' ELSE 'FAIL' END AS status;

WITH q AS (SELECT rule_name, count(*) AS n FROM `${catalog}`.`${silver}`.silver_quarantine GROUP BY rule_name),
e AS (SELECT * FROM VALUES ('serial_udi_check_digit', 25), ('telemetry_serial_registered', 300),
                           ('telemetry_event_time_not_future', 60), ('telemetry_battery_v_range', 120) AS t(rule_name, n))
SELECT concat('s5.quarantine.', e.rule_name) AS test_id, 'TRUTH' AS category,
       concat('Quarantined records for ', e.rule_name, ' (exact)') AS description,
       CAST(coalesce(q.n, 0) AS STRING) AS observed, CAST(e.n AS STRING) AS expected,
       CASE WHEN coalesce(q.n, 0) = e.n THEN 'PASS' ELSE 'FAIL' END AS status
FROM e LEFT JOIN q ON q.rule_name = e.rule_name;

SELECT 's5.udi_invalid_kept' AS test_id, 'TRUTH' AS category,
       'The 25 invalid-GTIN serials stay traceable with udi_valid = false' AS description,
       CAST(count_if(NOT udi_valid) AS STRING) AS observed, '25' AS expected,
       CASE WHEN count_if(NOT udi_valid) = 25 THEN 'PASS' ELSE 'FAIL' END AS status
FROM `${catalog}`.`${gold}`.gold_device_trace;

WITH b AS (SELECT count(*) AS n FROM `${catalog}`.`${bronze}`.bronze_iot_telemetry),
q AS (SELECT count(DISTINCT record_json) AS n FROM `${catalog}`.`${silver}`.silver_quarantine
      WHERE source_table = 'bronze_iot_telemetry'),
s AS (SELECT count(*) AS n FROM `${catalog}`.`${silver}`.silver_device_telemetry)
SELECT 's5.telemetry_duplicates' AS test_id, 'TRUTH' AS category,
       'Exact duplicate telemetry messages removed by dropDuplicatesWithinWatermark ~1 %' AS description,
       concat(b.n - q.n - s.n, ' (', CAST(round((b.n - q.n - s.n) / b.n * 100, 2) AS STRING), ' %)') AS observed,
       '0.7..1.3 %' AS expected,
       CASE WHEN (b.n - q.n - s.n) / b.n BETWEEN 0.007 AND 0.013 THEN 'PASS' ELSE 'FAIL' END AS status
FROM b CROSS JOIN q CROSS JOIN s;

SELECT 's5.orphan_assets' AS test_id, 'TRUTH' AS category,
       'Exactly 15 Salesforce assets with a serial unknown to SAP / MES (kept, orphan = true)' AS description,
       CAST(count_if(orphan) AS STRING) AS observed, '15' AS expected,
       CASE WHEN count_if(orphan) = 15 THEN 'PASS' ELSE 'FAIL' END AS status
FROM `${catalog}`.`${silver}`.silver_asset;

SELECT 's5.billing_country' AS test_id, 'TRUTH' AS category,
       'Dirty Salesforce BillingCountry (UK, lower case, USA) conformed to ISO alpha-2' AS description,
       concat('dirty_raw=', count_if(billing_country_raw <> upper(billing_country_raw) OR billing_country_raw IN ('UK', 'USA', 'United Kingdom')),
              ', non_iso=', count_if(country_code NOT IN (SELECT country_code FROM `${catalog}`.`${bronze}`.ref_country))) AS observed,
       'dirty_raw > 0, non_iso = 0' AS expected,
       CASE WHEN count_if(billing_country_raw <> upper(billing_country_raw) OR billing_country_raw IN ('UK', 'USA', 'United Kingdom')) > 0
             AND count_if(country_code NOT IN (SELECT country_code FROM `${catalog}`.`${bronze}`.ref_country)) = 0
            THEN 'PASS' ELSE 'FAIL' END AS status
FROM `${catalog}`.`${silver}`.silver_account;

SELECT 's5.lot_linked_complaints' AS test_id, 'TRUTH' AS category,
       'Exactly 40 complaints without a serial but with a lot (linked_by LOT)' AS description,
       CAST(count_if(linked_by = 'LOT') AS STRING) AS observed, '40' AS expected,
       CASE WHEN count_if(linked_by = 'LOT') = 40 THEN 'PASS' ELSE 'FAIL' END AS status
FROM `${catalog}`.`${silver}`.silver_complaint;

SELECT 's5.event_after_received' AS test_id, 'TRUTH' AS category,
       'Exactly 10 complaints with event_date > received_date (warn expectation, rows kept)' AS description,
       CAST(count_if(event_date > received_date) AS STRING) AS observed, '10' AS expected,
       CASE WHEN count_if(event_date > received_date) = 10 THEN 'PASS' ELSE 'FAIL' END AS status
FROM `${catalog}`.`${silver}`.silver_complaint;

SELECT 's5.cell_imbalance_evolution' AS test_id, 'TRUTH' AS category,
       'metrics.cell_imbalance_mv appears only for IP400 firmware 4.3.0 readings from 2026-10-01 (schema evolution)' AS description,
       concat('with=', count_if(cell_imbalance_mv IS NOT NULL), ', outside=',
              count_if(cell_imbalance_mv IS NOT NULL AND (product_code <> 'IP400' OR firmware_version <> '4.3.0' OR event_ts < TIMESTAMP'2026-10-01 00:00:00'))) AS observed,
       'with > 0, outside = 0' AS expected,
       CASE WHEN count_if(cell_imbalance_mv IS NOT NULL) > 0
             AND count_if(cell_imbalance_mv IS NOT NULL AND (product_code <> 'IP400' OR firmware_version <> '4.3.0' OR event_ts < TIMESTAMP'2026-10-01 00:00:00')) = 0
            THEN 'PASS' ELSE 'FAIL' END AS status
FROM `${catalog}`.`${silver}`.silver_device_telemetry;

-- S7 ---------------------------------------------------------------------------------------------------------------
SELECT 's7.c100245_versions' AS test_id, 'TRUTH' AS category,
       'C100245 has 2 SCD2 versions: IE until 2026-06-15, then NL' AS description,
       concat_ws(' > ', transform(array_sort(collect_list(struct(__START_AT, country_code))), x -> x.country_code)) AS observed,
       'IE > NL' AS expected,
       CASE WHEN concat_ws(' > ', transform(array_sort(collect_list(struct(__START_AT, country_code))), x -> x.country_code)) = 'IE > NL'
             AND CAST(max(__START_AT) AS DATE) = DATE'2026-06-15' THEN 'PASS' ELSE 'FAIL' END AS status
FROM `${catalog}`.`${silver}`.silver_customer WHERE customer_id = 'C100245';

SELECT 's7.multi_version_customers' AS test_id, 'TRUTH' AS category,
       '>= 250 customers have more than one SCD2 version' AS description,
       CAST(count(*) AS STRING) AS observed, '>= 250' AS expected,
       CASE WHEN count(*) >= 250 THEN 'PASS' ELSE 'FAIL' END AS status
FROM (SELECT customer_id FROM `${catalog}`.`${silver}`.silver_customer GROUP BY customer_id HAVING count(*) > 1);

SELECT 's7.point_in_time_shipments' AS test_id, 'TRUTH' AS category,
       'Devices shipped to C100245 carry IE before 2026-06-15 and NL after (point-in-time join)' AS description,
       concat('IE_before=', count_if(ship_date < DATE'2026-06-15' AND country_code = 'IE'),
              ', NL_after=', count_if(ship_date >= DATE'2026-06-15' AND country_code = 'NL'),
              ', wrong=', count_if((ship_date < DATE'2026-06-15' AND country_code <> 'IE') OR (ship_date >= DATE'2026-06-15' AND country_code <> 'NL'))) AS observed,
       'IE_before > 0, NL_after > 0, wrong = 0' AS expected,
       CASE WHEN count_if(ship_date < DATE'2026-06-15' AND country_code = 'IE') > 0
             AND count_if(ship_date >= DATE'2026-06-15' AND country_code = 'NL') > 0
             AND count_if((ship_date < DATE'2026-06-15' AND country_code <> 'IE') OR (ship_date >= DATE'2026-06-15' AND country_code <> 'NL')) = 0
            THEN 'PASS' ELSE 'FAIL' END AS status
FROM `${catalog}`.`${gold}`.gold_device_trace WHERE customer_id = 'C100245';
