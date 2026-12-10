"""Gold recall impact (CONTRACT §6 items 12–15): lot-level scope gap (QMS vs genealogy), affected devices, recall
summary and market exposure. Firmware-scoped field actions (FSN) have devices but no lot scope.
"""
from pyspark import pipelines as dp
from pyspark.sql import SparkSession
from pyspark.sql import functions as F

from mdt import medallion
from mdt.medallion import comment, conform, contract_ddl
from synthetic import calibration as cal

spark = SparkSession.getActiveSession()
C = medallion.conf(spark)
S = C.silver_t
G = C.gold_t
B = C.bronze_t
IN_FIELD = ("SHIPPED", "INSTALLED", "IMPLANTED")


def recall_header():
    return spark.read.table(S("silver_recall")).select(
        "recall_id", F.col("title").alias("recall_title"), "classification", "action_type", "status", "initiated_date",
        F.concat_ws(",", "trigger_component_lots").alias("trigger_lots"), "product_codes", "scope_lots", "capa_id",
        "title")


@dp.materialized_view(name=G("gold_recall_scope"), comment=comment("recall_scope"), schema=contract_ddl("recall_scope"))
def gold_recall_scope():
    scope = spark.read.table("recall_lot_scope")
    hdr = recall_header()
    lot = spark.read.table(S("silver_lot")).select("lot_id", "product_code")
    dev = spark.read.table(G("gold_device_trace")).groupBy(F.col("finished_lot_id").alias("lot_id")).agg(
        F.count("*").cast("int").alias("units"),
        F.count_if(F.col("lifecycle_status").isin(*IN_FIELD)).cast("int").alias("units_in_field"))
    gap = (F.when(F.col("in_qms_scope") & F.col("in_genealogy_scope"), "MATCH")
           .when(F.col("in_genealogy_scope"), "MISSED_BY_QMS").otherwise("OVER_SCOPED"))
    j = scope.join(hdr, "recall_id").join(lot, "lot_id", "left").join(dev, "lot_id", "left")
    return conform(j.select("recall_id", "recall_title", "classification", "action_type", "status", "initiated_date",
                            "lot_id", "product_code", "in_qms_scope", "in_genealogy_scope", gap.alias("scope_gap"),
                            "trigger_lots", F.coalesce("units", F.lit(0)).alias("units"),
                            F.coalesce("units_in_field", F.lit(0)).alias("units_in_field")), "recall_scope")


@dp.materialized_view(name=G("gold_recall_affected_devices"), comment=comment("recall_affected_devices"),
                      schema=contract_ddl("recall_affected_devices"))
def gold_recall_affected_devices():
    mem = spark.read.table("recall_membership").groupBy("recall_id", "serial_number").agg(
        F.max("in_qms_scope").alias("in_qms_scope"),
        F.min(F.expr("CASE scope_basis WHEN 'QMS' THEN 1 WHEN 'FIRMWARE' THEN 2 ELSE 3 END")).alias("_b"))
    dev = spark.read.table(G("gold_device_trace"))
    j = mem.join(dev, "serial_number")
    return conform(j.select("recall_id", "serial_number", "product_code", "finished_lot_id", "lifecycle_status",
                            "customer_id", "customer_name", "country_code", "region", "install_account_id",
                            "patient_token", "complaint_count", "in_qms_scope",
                            F.expr("CASE _b WHEN 1 THEN 'QMS' WHEN 2 THEN 'FIRMWARE' ELSE 'GENEALOGY' END")
                            .alias("scope_basis")), "recall_affected_devices")


@dp.materialized_view(name=G("gold_recall_summary"), comment=comment("recall_summary"),
                      schema=contract_ddl("recall_summary"))
def gold_recall_summary():
    hdr = recall_header()
    scope = spark.read.table(G("gold_recall_scope")).groupBy("recall_id").agg(
        F.count_if("in_qms_scope").cast("int").alias("qms_scope_lots"),
        F.count_if("in_genealogy_scope").cast("int").alias("genealogy_scope_lots"),
        F.count_if(F.col("scope_gap") == "MISSED_BY_QMS").cast("int").alias("missed_lots"))
    aff = spark.read.table(G("gold_recall_affected_devices"))
    a = aff.groupBy("recall_id").agg(
        F.count("*").cast("int").alias("affected_units"),
        F.count_if(F.col("lifecycle_status") == "IN_DC").cast("int").alias("units_in_dc"),
        F.count_if(F.col("lifecycle_status") == "SHIPPED").cast("int").alias("units_shipped"),
        F.count_if(F.col("lifecycle_status") == "INSTALLED").cast("int").alias("units_installed"),
        F.count_if(F.col("lifecycle_status") == "IMPLANTED").cast("int").alias("units_implanted"),
        F.countDistinct("customer_id").cast("int").alias("customers"),
        F.countDistinct("country_code").cast("int").alias("countries"),
        F.concat_ws(",", F.array_sort(F.collect_set("country_code"))).alias("country_list"),
        F.countDistinct("patient_token").cast("int").alias("patients"),
        F.sum("complaint_count").cast("int").alias("complaints"))
    rep = (aff.select("recall_id", "serial_number")
           .join(spark.read.table(S("silver_complaint")).where("reportable").select("serial_number", "complaint_id"),
                 "serial_number")
           .groupBy("recall_id").agg(F.countDistinct("complaint_id").cast("int").alias("reportable_complaints")))
    j = hdr.join(scope, "recall_id", "left").join(a, "recall_id", "left").join(rep, "recall_id", "left")
    z = lambda c: F.coalesce(F.col(c), F.lit(0))  # noqa: E731
    return conform(j.select(
        "recall_id", "title", "classification", "action_type", "status", "initiated_date",
        F.concat_ws(",", "product_codes").alias("product_codes"), "trigger_lots",
        z("qms_scope_lots").alias("qms_scope_lots"), z("genealogy_scope_lots").alias("genealogy_scope_lots"),
        z("missed_lots").alias("missed_lots"), z("affected_units").alias("affected_units"),
        z("units_in_dc").alias("units_in_dc"), z("units_shipped").alias("units_shipped"),
        z("units_installed").alias("units_installed"), z("units_implanted").alias("units_implanted"),
        z("customers").alias("customers"), z("countries").alias("countries"), "country_list",
        z("patients").alias("patients"), z("complaints").alias("complaints"),
        z("reportable_complaints").alias("reportable_complaints"), "capa_id"), "recall_summary")


@dp.materialized_view(name=G("gold_market_exposure"), comment=comment("market_exposure"),
                      schema=contract_ddl("market_exposure"))
def gold_market_exposure():
    dev = spark.read.table(G("gold_device_trace")).where(F.col("lifecycle_status").isin(*IN_FIELD))
    units = dev.groupBy("country_code", "product_code").agg(
        F.count("*").cast("int").alias("units_in_market"),
        F.count_if("under_recall").cast("int").alias("units_under_recall"))
    since = F.date_sub(F.lit(cal.AS_OF_DATE.isoformat()).cast("date"), 365)
    cmp = (spark.read.table("complaints_enriched").where(F.col("received_date") > since)
           .groupBy("country_code", "product_code").agg(F.count("*").cast("int").alias("complaints_12m")))
    ctry = spark.read.table(B("ref_country")).select("country_code", "country_name", "region",
                                                     F.col("gdpr_scope").cast("boolean").alias("gdpr_scope"))
    j = units.join(cmp, ["country_code", "product_code"], "full").join(ctry, "country_code", "left") \
        .where("country_code IS NOT NULL AND product_code IS NOT NULL")
    z = lambda c: F.coalesce(F.col(c), F.lit(0))  # noqa: E731
    return conform(j.select("country_code", "country_name", "region", "gdpr_scope", "product_code",
                            z("units_in_market").alias("units_in_market"),
                            z("units_under_recall").alias("units_under_recall"),
                            z("complaints_12m").alias("complaints_12m"),
                            F.when(z("units_in_market") > 0, z("complaints_12m") * 1000.0 / z("units_in_market"))
                            .alias("complaints_per_1k")), "market_exposure")
