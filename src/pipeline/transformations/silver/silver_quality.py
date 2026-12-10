"""Silver quality: complaints (linked to serial / lot, narrative redacted), NCRs, CAPAs, recalls (CONTRACT §5)."""
from pyspark import pipelines as dp
from pyspark.sql import SparkSession
from pyspark.sql import functions as F

from mdt import medallion, tokenize
from mdt.medallion import CDF, country_sql, expect, latest, quarantine_flow

spark = SparkSession.getActiveSession()
C = medallion.conf(spark)


def _bool(col: str):
    return F.when(F.col(col).cast("string").isin("true", "True", "TRUE", "1"), F.lit(True)) \
        .when(F.col(col).isNull(), F.lit(None).cast("boolean")).otherwise(F.lit(False))


# ------------------------------------------------------------------------------------------------ complaints
def prep_complaint(df):
    return df.select(
        "complaint_id", "sf_case_id", F.to_date("received_date").alias("received_date"),
        F.to_date("event_date").alias("event_date"), F.upper("product_code").alias("product_code"),
        F.expr("nullif(trim(serial_number), '')").alias("serial_number"),
        F.expr("nullif(trim(lot_id), '')").alias("reported_lot_id"),
        F.expr(country_sql("country_code")).alias("country_code"), "failure_mode_code",
        tokenize.redact_col(F.col("description")).alias("description_redacted"), "patient_involvement",
        _bool("reportable").alias("reportable"), "report_type", F.to_date("report_due_date").alias("report_due_date"),
        F.to_date("report_submitted_date").alias("report_submitted_date"), "investigation_status",
        F.expr("nullif(capa_id, '')").alias("capa_id"), "root_cause_category", "_ingest_file", "_ingest_ts")


@dp.materialized_view(name=C.silver_t("silver_complaint"), table_properties=CDF,
                      comment="QMS complaints linked by SERIAL (lot from the serial's genealogy), LOT (no serial) or "
                              "UNLINKED; narrative redacted. Synthetic data.")
@expect(dp, "silver_complaint")
def silver_complaint():
    c = latest(prep_complaint(spark.read.table(C.bronze_t("bronze_qms_complaint"))), ["complaint_id"],
               ["_ingest_ts"])
    ser = spark.read.table(C.silver_t("silver_serial")).select("serial_number", F.col("lot_id").alias("_serial_lot"))
    j = c.join(ser, "serial_number", "left")
    return (j.withColumn("lot_id", F.coalesce("_serial_lot", "reported_lot_id"))
            .withColumn("linked_by", F.when(F.col("serial_number").isNotNull(), "SERIAL")
                        .when(F.col("reported_lot_id").isNotNull(), "LOT").otherwise("UNLINKED"))
            .drop("_serial_lot"))


quarantine_flow(dp, spark, C, "silver_complaint", "bronze_qms_complaint", prep_complaint)


# ------------------------------------------------------------------------------------------------ NCR
def prep_ncr(df):
    return df.select(
        "ncr_id", "lot_id", "material_id", "plant_id", F.expr("nullif(line_id, '')").alias("line_id"),
        "detected_step", "defect_code", F.col("qty_affected").cast("double").alias("qty_affected"), "disposition",
        F.to_date("opened_date").alias("opened_date"), F.to_date("closed_date").alias("closed_date"),
        F.expr("nullif(capa_id, '')").alias("capa_id"), "_ingest_file", "_ingest_ts")


@dp.materialized_view(name=C.silver_t("silver_ncr"), table_properties=CDF,
                      comment="Nonconformance reports (in-process, final test and incoming inspection). Synthetic data.")
@expect(dp, "silver_ncr")
def silver_ncr():
    return latest(prep_ncr(spark.read.table(C.bronze_t("bronze_qms_ncr"))), ["ncr_id"], ["_ingest_ts"])


quarantine_flow(dp, spark, C, "silver_ncr", "bronze_qms_ncr", prep_ncr)


# ------------------------------------------------------------------------------------------------ CAPA
def prep_capa(df):
    return df.select(
        "capa_id", "title", "source", "product_code", F.to_date("opened_date").alias("opened_date"),
        F.to_date("due_date").alias("due_date"), F.to_date("closed_date").alias("closed_date"), "status",
        "risk_level", "root_cause", "_ingest_file", "_ingest_ts")


@dp.materialized_view(name=C.silver_t("silver_capa"), table_properties=CDF,
                      comment="Corrective and preventive actions (21 CFR 820 / QMSR, ISO 13485 8.5). Synthetic data.")
@expect(dp, "silver_capa")
def silver_capa():
    return latest(prep_capa(spark.read.table(C.bronze_t("bronze_qms_capa"))), ["capa_id"], ["_ingest_ts"])


quarantine_flow(dp, spark, C, "silver_capa", "bronze_qms_capa", prep_capa)


# ------------------------------------------------------------------------------------------------ recall
def prep_recall(df):
    arr = lambda c: F.coalesce(F.col(c).cast("array<string>"), F.array().cast("array<string>"))  # noqa: E731
    return df.select(
        "recall_id", "title", arr("product_codes").alias("product_codes"), "classification", "action_type",
        F.to_date("initiated_date").alias("initiated_date"), "status", "health_hazard",
        arr("scope_lots").alias("scope_lots"), arr("scope_firmware").alias("scope_firmware"),
        arr("trigger_component_lots").alias("trigger_component_lots"), arr("countries").alias("countries"),
        F.expr("nullif(capa_id, '')").alias("capa_id"), "description", "_ingest_file", "_ingest_ts")


@dp.materialized_view(name=C.silver_t("silver_recall"), table_properties=CDF,
                      comment="Recalls / field actions as declared in the QMS (21 CFR 806 / EU MDR FSCA): scope lots, "
                              "scope firmware, trigger component lots, countries. Synthetic data.")
@expect(dp, "silver_recall")
def silver_recall():
    return latest(prep_recall(spark.read.table(C.bronze_t("bronze_qms_recall"))), ["recall_id"], ["_ingest_ts"])


quarantine_flow(dp, spark, C, "silver_recall", "bronze_qms_recall", prep_recall)
