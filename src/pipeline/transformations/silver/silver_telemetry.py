"""Silver device telemetry (CONTRACT §5): flatten + type the nested IoT messages, drop invalid readings BEFORE the
event-time watermark (unregistered serials, unparseable / future event times, battery_v outside 0-20 V — all
copied to silver_quarantine), then ``dropDuplicatesWithinWatermark(message_id)`` removes gateway re-sends.

Order matters: a far-future event time (clock reset) must never reach the watermark, or it would advance the
watermark years ahead and every later reading would be dropped as late.
``cell_imbalance_mv`` is read through the JSON of ``metrics`` so the query is valid whether or not the field has
been added to the bronze schema yet (it appears with IP400 firmware 4.3.0 from 2026-10-01).
"""
from pyspark import pipelines as dp
from pyspark.sql import SparkSession
from pyspark.sql import functions as F

from mdt import medallion
from mdt.medallion import CDF, expect, quarantine_flow

spark = SparkSession.getActiveSession()
C = medallion.conf(spark)
WATERMARK = "2 days"
COLUMNS = ["message_id", "serial_number", "product_code", "event_ts", "firmware_version", "battery_v",
           "battery_soc_pct", "temp_c", "motor_current_ma", "pressure_kpa", "flow_rate_ml_h", "lead_impedance_kohm",
           "runtime_on_battery_min", "cell_imbalance_mv", "alarm_codes", "alarm_count", "rssi_dbm", "country_code",
           "_ingest_ts"]
METRICS = ["battery_v", "battery_soc_pct", "temp_c", "motor_current_ma", "pressure_kpa", "flow_rate_ml_h",
           "lead_impedance_kohm", "runtime_on_battery_min"]


def flatten(df):
    m = [F.col(f"metrics.{k}").cast("double").alias(k) for k in METRICS]
    return df.select(
        F.col("messageId").alias("message_id"), F.col("deviceSerial").alias("serial_number"),
        F.col("productCode").alias("product_code"), F.to_timestamp("eventTime").alias("event_ts"),
        F.col("firmware").alias("firmware_version"), *m,
        F.get_json_object(F.to_json("metrics"), "$.cell_imbalance_mv").cast("double").alias("cell_imbalance_mv"),
        F.coalesce(F.transform("alarms", lambda a: a["code"]), F.array().cast("array<string>")).alias("alarm_codes"),
        F.coalesce(F.size("alarms"), F.lit(0)).cast("int").alias("alarm_count"),
        F.col("connectivity.rssi_dbm").cast("int").alias("rssi_dbm"), F.upper("geo.country").alias("country_code"),
        "_ingest_file", "_ingest_ts")


def prep_telemetry(df):
    reg = spark.read.table(C.silver_t("silver_serial")).select("serial_number").withColumn("_reg", F.lit(True))
    return (flatten(df).join(reg, "serial_number", "left")
            .withColumn("registered", F.coalesce("_reg", F.lit(False))).drop("_reg"))


@dp.temporary_view(name="telemetry_validated")
@expect(dp, "silver_device_telemetry")
def telemetry_validated():
    return prep_telemetry(spark.readStream.table(C.bronze_t("bronze_iot_telemetry")))


@dp.table(name=C.silver_t("silver_device_telemetry"), table_properties=CDF,
          comment="Valid device telemetry, flattened and typed (one row per reading); invalid readings quarantined, "
                  "gateway re-sends removed with dropDuplicatesWithinWatermark(message_id). Synthetic data.")
def silver_device_telemetry():
    return (spark.readStream.table("telemetry_validated")
            .withWatermark("event_ts", WATERMARK)
            .dropDuplicatesWithinWatermark(["message_id"])
            .select(*COLUMNS))


quarantine_flow(dp, spark, C, "silver_device_telemetry", "bronze_iot_telemetry", prep_telemetry)
