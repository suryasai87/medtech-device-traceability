-- Vigilance-reporting timeliness: the SQL-defined dataset of the medallion pipeline (the other layers are PySpark).
-- 21 CFR 803 (US MDR) and EU MDR 2017/745 Art. 87 (MIR) deadlines arrive per complaint from the QMS as
-- report_due_date. complaints_enriched (gold_quality.py) already decides on time / late / not yet due against the
-- data's as-of date, so this view only aggregates. It reads that pipeline-private view, never the region-row-filtered
-- gold_complaints, like every other aggregate in the pipeline.
CREATE OR REFRESH MATERIALIZED VIEW ${mdt.catalog}.${mdt.gold}.gold_vigilance_timeliness (
  CONSTRAINT vigilance_report_type_known EXPECT (report_type IN ('MDR', 'MIR')),
  CONSTRAINT vigilance_month_present EXPECT (month IS NOT NULL) ON VIOLATION DROP ROW,
  CONSTRAINT vigilance_counts_add_up EXPECT (on_time_reports + late_reports + not_yet_due = reportable_complaints)
    ON VIOLATION FAIL UPDATE
)
COMMENT 'Vigilance reporting timeliness per month x product x report type (MDR / MIR) x region: reportable complaints, on time, late (submitted late or overdue unsubmitted), not yet due, serious events, days to report. SQL dataset of the medallion pipeline. Synthetic data.'
AS SELECT
  CAST(date_trunc('MONTH', received_date) AS DATE)                                        AS month,
  product_code,
  report_type,
  region,
  CAST(COUNT(*) AS INT)                                                                   AS reportable_complaints,
  CAST(COUNT_IF(report_on_time) AS INT)                                                   AS on_time_reports,
  CAST(COUNT_IF(NOT report_on_time) AS INT)                                               AS late_reports,
  CAST(COUNT_IF(report_on_time IS NULL) AS INT)                                           AS not_yet_due,
  CAST(COUNT_IF(patient_involvement IN ('SERIOUS_INJURY', 'DEATH')) AS INT)               AS serious_events,
  CAST(ROUND(AVG(days_to_report), 1) AS DOUBLE)                                           AS avg_days_to_report,
  MAX(days_to_report)                                                                     AS max_days_to_report,
  CAST(ROUND(100.0 * COUNT_IF(report_on_time)
             / NULLIF(COUNT_IF(report_on_time IS NOT NULL), 0), 1) AS DOUBLE)             AS on_time_pct
FROM complaints_enriched
WHERE reportable
GROUP BY ALL
