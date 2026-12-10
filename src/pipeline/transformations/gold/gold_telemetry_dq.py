"""Gold telemetry & ML features, data-quality summary and the truth manifest (CONTRACT §6 items 10, 11, 18, 19)."""
from pyspark import pipelines as dp
from pyspark.sql import SparkSession
from pyspark.sql import functions as F

from mdt import dq, features, medallion
from mdt.medallion import comment, conform, contract_ddl
from synthetic import calibration as cal

spark = SparkSession.getActiveSession()
C = medallion.conf(spark)
S = C.silver_t
G = C.gold_t


@dp.materialized_view(name=G("gold_device_health_daily"), comment=comment("device_health_daily"),
                      schema=contract_ddl("device_health_daily"), cluster_by=["serial_number", "day"])
def gold_device_health_daily():
    return conform(spark.read.table("device_daily"), "device_health_daily")


@dp.materialized_view(name=G("gold_device_features_weekly"), comment=comment("device_features_weekly"),
                      schema=contract_ddl("device_features_weekly"))
def gold_device_features_weekly():
    daily = spark.read.table("device_daily")
    dev = spark.read.table("device_base").where("monitored").select(
        "serial_number", "product_code", "finished_lot_id", "country_code", "mfg_date", "install_date")
    ncr = spark.read.table(S("silver_ncr")).select("lot_id", "opened_date", "detected_step")
    cmp = spark.read.table(S("silver_complaint")).select("serial_number", "lot_id", "received_date", "event_date",
                                                        "failure_mode_code")
    clo = spark.read.table(G("gold_lot_closure")).select("upstream_lot_id", "downstream_lot_id",
                                                         "upstream_material_type", "depth")
    lots = spark.read.table(S("silver_lot")).select("lot_id", "coa_status")
    return conform(features.weekly_features(daily, dev, ncr, cmp, clo, lots), "device_features_weekly")


@dp.materialized_view(name=G("gold_dq_quarantine_summary"), comment=comment("dq_quarantine_summary"),
                      schema=contract_ddl("dq_quarantine_summary"))
def gold_dq_quarantine_summary():
    q = spark.read.table(S("silver_quarantine"))
    systems = F.create_map(*[x for k, v in dq.SOURCE_SYSTEM.items() for x in (F.lit(k), F.lit(v))])
    src = F.element_at(F.split("source_table", "_"), 2)
    return conform(q.groupBy("source_table", "rule_name").agg(
        F.count("*").alias("rejected_records"), F.min("quarantined_at").alias("first_seen"),
        F.max("quarantined_at").alias("last_seen"))
        .withColumn("source_system", F.coalesce(systems[src], F.lit("OTHER"))), "dq_quarantine_summary")


@dp.materialized_view(name=G("ref_truth_manifest"), comment=comment("ref_truth_manifest"),
                      schema=contract_ddl("ref_truth_manifest"))
def ref_truth_manifest():
    rows = [tuple(r) for r in cal.TRUTH_MANIFEST]
    return conform(spark.createDataFrame(rows, "signal_id STRING, title STRING, expectation STRING, entity_ids STRING"),
                   "ref_truth_manifest")
