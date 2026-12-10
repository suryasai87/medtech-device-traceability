"""Silver manufacturing: lots (MCH1 + MES order + CoA status), genealogy edges, serial / UDI validation, process
measurements and supplier CoAs (CONTRACT §5).

``silver_serial`` validates the UDI: the GTIN-14 check digit (``udi_di``) and the GS1 production identifier
``(11) mfg (17) expiry (10) lot (21) serial`` parsed from ``udi_pi``. Serials whose GTIN fails the check digit are
KEPT (``udi_valid = false`` — a device must never drop out of traceability) and copied to ``silver_quarantine``
under ``serial_udi_check_digit`` for data-steward correction.
"""
from pyspark import pipelines as dp
from pyspark.sql import SparkSession
from pyspark.sql import functions as F

from mdt import medallion, udi
from mdt.medallion import CDF, expect, latest, quarantine_flow

spark = SparkSession.getActiveSession()
C = medallion.conf(spark)


# ------------------------------------------------------------------------------------------------ CoA
def prep_coa(df):
    return df.select(
        "coa_id", "supplier_id", "material_id", "supplier_lot", "lot_id", "characteristic",
        F.col("value").cast("double").alias("value"), F.col("lsl").cast("double").alias("lsl"),
        F.col("usl").cast("double").alias("usl"), F.upper("result").alias("result"),
        F.expr("nullif(deviation_id, '')").alias("deviation_id"), F.to_date("received_date").alias("received_date"),
        "_ingest_file", "_ingest_ts")


@dp.materialized_view(name=C.silver_t("silver_coa"), table_properties=CDF,
                      comment="Supplier certificates of analysis per purchased lot (PASS / FAIL / CONCESSION under a "
                              "deviation). Synthetic data.")
@expect(dp, "silver_coa")
def silver_coa():
    return latest(prep_coa(spark.read.table(C.bronze_t("bronze_qms_supplier_coa"))), ["coa_id"], ["_ingest_ts"])


quarantine_flow(dp, spark, C, "silver_coa", "bronze_qms_supplier_coa", prep_coa)


# ------------------------------------------------------------------------------------------------ lot
def prep_lot(df):
    return df.select(
        F.col("CHARG").alias("lot_id"), F.col("MATNR").alias("material_id"), F.col("WERKS").alias("plant_id"),
        F.expr("nullif(LIFNR, '')").alias("supplier_id"), F.expr("nullif(LICHA, '')").alias("supplier_lot"),
        F.to_date("HSDAT").alias("mfg_date"), F.to_date("VFDAT").alias("expiry_date"),
        F.col("BATCH_STATUS").alias("batch_status"), "_ingest_file", "_ingest_ts")


@dp.materialized_view(name=C.silver_t("silver_lot"), table_properties=CDF,
                      comment="One row per lot (purchased, sub-assembly, finished): SAP batch + MES production order "
                              "+ worst supplier CoA result. Synthetic data.")
@expect(dp, "silver_lot")
def silver_lot():
    lots = latest(prep_lot(spark.read.table(C.bronze_t("bronze_sap_mch1"))), ["lot_id"], ["_ingest_ts"])
    mat = spark.read.table(C.silver_t("silver_material")).select(
        "material_id", "material_desc", "material_type", "product_code")
    po = latest(spark.read.table(C.bronze_t("bronze_mes_production_order")), ["lot_id"], ["_ingest_ts"]).select(
        "lot_id", "order_id", "line_id", F.col("start_ts").cast("timestamp").alias("order_start_ts"),
        F.col("end_ts").cast("timestamp").alias("order_end_ts"), F.col("qty_planned").cast("double").alias("qty_planned"),
        F.col("qty_good").cast("double").alias("qty_good"), F.col("qty_scrap").cast("double").alias("qty_scrap"),
        F.col("status").alias("order_status"))
    sev = F.expr("CASE result WHEN 'FAIL' THEN 3 WHEN 'CONCESSION' THEN 2 WHEN 'PASS' THEN 1 ELSE 0 END")
    coa = (spark.read.table(C.silver_t("silver_coa")).groupBy("lot_id")
           .agg(F.max(sev).alias("_sev"), F.max("deviation_id").alias("deviation_id"),
                F.min("received_date").alias("received_date"))
           .select("lot_id", F.expr("CASE _sev WHEN 3 THEN 'FAIL' WHEN 2 THEN 'CONCESSION' WHEN 1 THEN 'PASS' END")
                   .alias("coa_status"), "deviation_id", "received_date"))
    return (lots.join(mat, "material_id", "left").join(po, "lot_id", "left").join(coa, "lot_id", "left")
            .withColumn("coa_status", F.coalesce("coa_status", F.lit("NA"))))


quarantine_flow(dp, spark, C, "silver_lot", "bronze_sap_mch1", prep_lot)


# ------------------------------------------------------------------------------------------------ genealogy
def prep_genealogy(df):
    return df.select(
        "consumption_id", "assembly_lot_id", "assembly_material_id", "component_lot_id", "component_material_id",
        F.col("qty_consumed").cast("double").alias("qty_consumed"),
        F.col("consumed_ts").cast("timestamp").alias("consumed_ts"), "plant_id", "_ingest_file", "_ingest_ts")


@dp.materialized_view(name=C.silver_t("silver_genealogy"), table_properties=CDF,
                      comment="Genealogy edges: component lot consumed into assembly lot (MES consumption). "
                              "Synthetic data.")
@expect(dp, "silver_genealogy")
def silver_genealogy():
    return latest(prep_genealogy(spark.read.table(C.bronze_t("bronze_mes_genealogy"))), ["consumption_id"],
                  ["_ingest_ts"])


quarantine_flow(dp, spark, C, "silver_genealogy", "bronze_mes_genealogy", prep_genealogy)


# ------------------------------------------------------------------------------------------------ serial / UDI
def prep_serial(df):
    pi = F.col("udi_pi")
    gtin = F.col("udi_di")
    check = F.coalesce(udi.spark_gtin_valid(gtin), F.lit(False))
    mfg = udi.spark_yymmdd(udi.spark_ai(pi, "11"))
    exp = udi.spark_yymmdd(udi.spark_ai(pi, "17"))
    lot = udi.spark_ai(pi, "10")
    ser = udi.spark_ai(pi, "21")
    return df.select(
        "serial_number", "lot_id", "material_id", F.col("udi_di").alias("udi_di"), "udi_pi",
        F.concat(F.lit("(01)"), gtin, pi).alias("udi_string"), check.alias("gtin_check_ok"),
        mfg.alias("pi_mfg_date"), exp.alias("pi_expiry_date"), lot.alias("pi_lot"), ser.alias("pi_serial"),
        (check & mfg.isNotNull() & exp.isNotNull() & (F.coalesce(lot, F.lit("")) == F.col("lot_id"))
         & (F.coalesce(ser, F.lit("")) == F.col("serial_number"))).alias("udi_valid"),
        F.col("mfg_ts").cast("timestamp").alias("mfg_ts"), "line_id", "final_test_result",
        F.col("final_test_score").cast("double").alias("final_test_score"), "firmware_version",
        "_ingest_file", "_ingest_ts")


@dp.materialized_view(name=C.silver_t("silver_serial"), table_properties=CDF,
                      comment="Serialized units with a validated UDI: GTIN-14 check digit + parsed GS1 production "
                              "identifier (11)(17)(10)(21); udi_valid = all consistent. Synthetic data.")
@expect(dp, "silver_serial")
def silver_serial():
    s = latest(prep_serial(spark.read.table(C.bronze_t("bronze_mes_serial_assignment"))), ["serial_number"],
               ["_ingest_ts"])
    mat = spark.read.table(C.silver_t("silver_material")).select("material_id", "product_code")
    return s.join(mat, "material_id", "left")


quarantine_flow(dp, spark, C, "silver_serial", "bronze_mes_serial_assignment", prep_serial)


# ------------------------------------------------------------------------------------------------ process data
def prep_pm(df):
    return df.select(
        "measurement_id", "lot_id", "material_id", "plant_id", "line_id", "step", "parameter",
        F.col("value").cast("double").alias("value"), "uom", F.col("target").cast("double").alias("target"),
        F.col("lsl").cast("double").alias("lsl"), F.col("usl").cast("double").alias("usl"),
        F.col("sample_ts").cast("timestamp").alias("sample_ts"), "_ingest_file", "_ingest_ts")


@dp.materialized_view(name=C.silver_t("silver_process_measurement"), table_properties=CDF,
                      comment="MES in-process measurements (SPC source). Synthetic data.")
@expect(dp, "silver_process_measurement")
def silver_process_measurement():
    return latest(prep_pm(spark.read.table(C.bronze_t("bronze_mes_process_measurement"))), ["measurement_id"],
                  ["_ingest_ts"])


quarantine_flow(dp, spark, C, "silver_process_measurement", "bronze_mes_process_measurement", prep_pm)
