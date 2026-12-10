"""Gold traceability (CONTRACT §6 items 1–4, 17): genealogy edges + closure, device trace, lot summary, customers.

Shared building blocks are pipeline-private temporary views (never published):
  device_daily       per device-day telemetry aggregates + health status (also feeds health_daily and features)
  recall_lot_scope   per recall x finished lot: in QMS scope / in the genealogy blast radius of the trigger lots
  recall_membership  per recall x device: scope basis GENEALOGY | QMS | FIRMWARE
  device_base        one row per serialized unit with everything gold_device_trace publishes
"""
from pyspark import pipelines as dp
from pyspark.sql import SparkSession
from pyspark.sql import functions as F

from mdt import features, genealogy, medallion
from mdt.medallion import comment, conform, contract_ddl

spark = SparkSession.getActiveSession()
C = medallion.conf(spark)
S = C.silver_t
G = C.gold_t
B = C.bronze_t
IN_FIELD = ("SHIPPED", "INSTALLED", "IMPLANTED")
EMPTY = F.array().cast("array<string>")


def sorted_csv(col):
    return F.concat_ws(",", F.array_sort(F.collect_set(col)))


# ------------------------------------------------------------------------------------------------ genealogy
@dp.materialized_view(name=G("gold_genealogy_edges"), comment=comment("genealogy_edges"),
                      schema=contract_ddl("genealogy_edges"))
def gold_genealogy_edges():
    e = spark.read.table(S("silver_genealogy"))
    lots = spark.read.table(S("silver_lot")).select("lot_id", "material_type", "supplier_id")
    agg = e.groupBy("assembly_lot_id", "component_lot_id").agg(
        F.first("assembly_material_id").alias("assembly_material_id"),
        F.first("component_material_id").alias("component_material_id"),
        F.sum("qty_consumed").alias("qty_consumed"), F.to_date(F.min("consumed_ts")).alias("consumed_date"),
        F.first("plant_id").alias("plant_id"))
    a = lots.select(F.col("lot_id").alias("assembly_lot_id"), F.col("material_type").alias("assembly_material_type"))
    c = lots.select(F.col("lot_id").alias("component_lot_id"), F.col("material_type").alias("component_material_type"),
                    F.col("supplier_id").alias("component_supplier_id"))
    return conform(agg.join(a, "assembly_lot_id", "left").join(c, "component_lot_id", "left"), "genealogy_edges")


@dp.materialized_view(name=G("gold_lot_closure"), comment=comment("lot_closure"), schema=contract_ddl("lot_closure"))
def gold_lot_closure():
    edges = spark.read.table(S("silver_genealogy")).select("assembly_lot_id", "component_lot_id")
    lots = spark.read.table(S("silver_lot")).select("lot_id", "material_id", "material_type", "supplier_id",
                                                   "product_code")
    return conform(genealogy.closure(edges, lots), "lot_closure")


# ------------------------------------------------------------------------------------------------ shared views
@dp.temporary_view(name="device_daily")
def device_daily():
    t = spark.read.table(S("silver_device_telemetry"))
    return features.daily_health(t, spark.read.table(B("ref_alarm_code")))


@dp.temporary_view(name="recall_lot_scope")
def recall_lot_scope():
    r = spark.read.table(S("silver_recall"))
    qms = r.select("recall_id", F.explode("scope_lots").alias("lot_id")).withColumn("in_qms_scope", F.lit(True))
    trig = r.select("recall_id", F.explode("trigger_component_lots").alias("trigger_lot"))
    clo = spark.read.table(G("gold_lot_closure")).where("downstream_material_type = 'FERT'")
    gen = (trig.join(clo, trig.trigger_lot == clo.upstream_lot_id)
           .select("recall_id", F.col("downstream_lot_id").alias("lot_id")).distinct()
           .withColumn("in_genealogy_scope", F.lit(True)))
    j = qms.join(gen, ["recall_id", "lot_id"], "full")
    return (j.withColumn("in_qms_scope", F.coalesce("in_qms_scope", F.lit(False)))
            .withColumn("in_genealogy_scope", F.coalesce("in_genealogy_scope", F.lit(False))))


@dp.temporary_view(name="recall_membership")
def recall_membership():
    ser = spark.read.table(S("silver_serial")).where("final_test_result = 'PASS'").select(
        "serial_number", "lot_id", "product_code", F.col("firmware_version").alias("shipped_firmware"))
    lot_scope = spark.read.table("recall_lot_scope")
    by_lot = (lot_scope.join(ser, "lot_id").select(
        "recall_id", "serial_number", "in_qms_scope",
        F.when(F.col("in_qms_scope"), "QMS").otherwise("GENEALOGY").alias("scope_basis")))
    r = spark.read.table(S("silver_recall"))
    fw = r.select("recall_id", "product_codes", F.explode("scope_firmware").alias("fw"))
    seen = spark.read.table("device_daily").select("serial_number", F.col("firmware_version").alias("fw")).distinct()
    shipped = ser.select("serial_number", F.col("shipped_firmware").alias("fw"))
    ever = seen.unionByName(shipped).distinct().join(ser.select("serial_number", "product_code"), "serial_number")
    by_fw = (fw.join(ever, "fw").where(F.array_contains("product_codes", F.col("product_code")))
             .select("recall_id", "serial_number", F.lit(True).alias("in_qms_scope"),
                     F.lit("FIRMWARE").alias("scope_basis")).distinct())
    return by_lot.unionByName(by_fw)


@dp.temporary_view(name="device_base")
def device_base():
    ser = spark.read.table(S("silver_serial"))
    lot = spark.read.table(S("silver_lot")).select(F.col("lot_id"), "plant_id", F.col("expiry_date").alias("_lot_exp"))
    prod = spark.read.table(B("ref_product")).select(
        "product_code", F.col("family").alias("product_family"), "us_class", "eu_class",
        F.col("connected").cast("boolean").alias("connected"))
    ctry = spark.read.table(B("ref_country")).select(
        "country_code", "region", F.col("gdpr_scope").cast("boolean").alias("gdpr_scope"))
    dlv = medallion.latest(spark.read.table(S("silver_delivery_serial")), ["serial_number"], ["ship_date"]).select(
        "serial_number", "delivery_id", "ship_date", "ship_from_dc", "customer_id", "customer_name", "customer_type",
        F.col("country_code").alias("ship_country"))
    asset = medallion.latest(spark.read.table(S("silver_asset")).where("NOT orphan"), ["serial_number"],
                             ["last_modified_ts"]).select(
        "serial_number", F.col("account_id").alias("asset_account_id"), "install_date",
        F.col("status").alias("asset_status"), F.col("firmware_version").alias("asset_firmware"),
        F.col("last_modified_ts").alias("asset_modified_ts"))
    imp = medallion.latest(spark.read.table(S("silver_implant")), ["serial_number"], ["last_modified_ts"]).select(
        "serial_number", "implant_date", "patient_token", F.col("hospital_account_id"))
    acct = spark.read.table(S("silver_account")).select(F.col("account_id").alias("install_account_id"),
                                                        F.col("country_code").alias("install_country"))
    cmp = spark.read.table(S("silver_complaint")).where("serial_number IS NOT NULL").groupBy("serial_number").agg(
        F.count("*").cast("int").alias("complaint_count"), F.max("received_date").alias("last_complaint_date"))
    daily = spark.read.table("device_daily")
    tel = daily.groupBy("serial_number").agg(
        F.max_by("firmware_version", "day").alias("telemetry_firmware"),
        F.max_by("health_status", "day").alias("latest_health"))
    last_ts = spark.read.table(S("silver_device_telemetry")).groupBy("serial_number").agg(
        F.max("event_ts").alias("last_telemetry_ts"))
    clo = spark.read.table(G("gold_lot_closure")).where("depth > 0")
    comp = clo.groupBy(F.col("downstream_lot_id").alias("lot_id")).agg(
        sorted_csv("upstream_lot_id").alias("component_lots"),
        sorted_csv(F.when(F.col("upstream_material_type") == "ROH", F.col("upstream_supplier_id"))).alias("supplier_ids"))
    mem = spark.read.table("recall_membership")
    status = spark.read.table(S("silver_recall")).select("recall_id", "status")
    rec = mem.join(status, "recall_id").groupBy("serial_number").agg(
        sorted_csv("recall_id").alias("recall_ids"),
        F.max(F.col("status") != "CLOSED").alias("under_recall"))
    d = (ser.join(lot, "lot_id", "left").join(prod, "product_code", "left").join(dlv, "serial_number", "left")
         .join(asset, "serial_number", "left").join(imp, "serial_number", "left")
         .withColumn("install_account_id", F.coalesce("hospital_account_id", "asset_account_id"))
         .join(acct, "install_account_id", "left")
         .withColumn("country_code", F.coalesce("install_country", "ship_country"))
         .join(ctry, "country_code", "left").join(cmp, "serial_number", "left").join(tel, "serial_number", "left")
         .join(last_ts, "serial_number", "left").join(comp, "lot_id", "left").join(rec, "serial_number", "left"))
    lifecycle = (F.when(F.col("final_test_result") == "FAIL", "SCRAPPED")
                 .when(F.col("asset_status") == "Returned", "RETURNED")
                 .when(F.col("implant_date").isNotNull(), "IMPLANTED")
                 .when(F.col("install_date").isNotNull(), "INSTALLED")
                 .when(F.col("delivery_id").isNotNull(), "SHIPPED").otherwise("IN_DC"))
    return d.select(
        "serial_number", "udi_di", "udi_pi", "udi_valid", "product_code", "product_family", "us_class", "eu_class",
        "connected", "material_id", F.col("lot_id").alias("finished_lot_id"), "plant_id", "line_id",
        F.coalesce("pi_mfg_date", F.to_date("mfg_ts")).alias("mfg_date"),
        F.coalesce("pi_expiry_date", "_lot_exp").alias("expiry_date"), "final_test_result",
        F.col("firmware_version").alias("shipped_firmware"),
        F.coalesce("telemetry_firmware", "asset_firmware", "firmware_version").alias("current_firmware"),
        "component_lots", "supplier_ids", "delivery_id", "ship_date", "ship_from_dc", "customer_id", "customer_name",
        "customer_type", "country_code", "region", "gdpr_scope", "install_account_id", "install_date",
        "implant_date", "patient_token", lifecycle.alias("lifecycle_status"),
        F.coalesce("complaint_count", F.lit(0)).alias("complaint_count"), "last_complaint_date", "recall_ids",
        F.coalesce("under_recall", F.lit(False)).alias("under_recall"),
        F.col("last_telemetry_ts").isNotNull().alias("monitored"), "last_telemetry_ts",
        F.when(F.col("last_telemetry_ts").isNull(), "NO_DATA").otherwise(F.col("latest_health")).alias("health_status"),
        F.when(F.col("asset_status") == "Returned", F.to_date("asset_modified_ts")).alias("returned_date"))


# ------------------------------------------------------------------------------------------------ device trace
@dp.materialized_view(name=G("gold_device_trace"), comment=comment("device_trace"), schema=contract_ddl("device_trace"),
                      cluster_by=["serial_number"])
def gold_device_trace():
    return conform(spark.read.table("device_base"), "device_trace")


# ------------------------------------------------------------------------------------------------ lot summary
@dp.materialized_view(name=G("gold_lot_summary"), comment=comment("lot_summary"), schema=contract_ddl("lot_summary"))
def gold_lot_summary():
    lot = spark.read.table(S("silver_lot"))
    sup = spark.read.table(S("silver_supplier")).select("supplier_id", "supplier_name")
    dev = spark.read.table(G("gold_device_trace")).select("serial_number", "finished_lot_id", "lifecycle_status",
                                                          "delivery_id")
    units = dev.groupBy(F.col("finished_lot_id").alias("lot_id")).agg(
        F.count("*").cast("int").alias("units_serialized"),
        F.count("delivery_id").cast("int").alias("units_shipped"),
        F.count_if(F.col("lifecycle_status").isin(*IN_FIELD)).cast("int").alias("units_in_field"))
    consumed = spark.read.table(S("silver_genealogy")).groupBy(F.col("component_lot_id").alias("lot_id")).agg(
        F.sum("qty_consumed").alias("_consumed"))
    ncr = spark.read.table(S("silver_ncr"))
    ncr_n = ncr.groupBy("lot_id").agg(F.count("*").cast("int").alias("ncr_count"),
                                     F.collect_set("capa_id").alias("_ncr_capas"))
    clo = spark.read.table(G("gold_lot_closure"))
    fert_down = clo.where("downstream_material_type = 'FERT'")
    cmp = spark.read.table(S("silver_complaint")).where("lot_id IS NOT NULL").select("complaint_id", "lot_id", "capa_id")
    cmp_lot = (fert_down.join(cmp, fert_down.downstream_lot_id == cmp.lot_id)
               .groupBy(F.col("upstream_lot_id").alias("lot_id"))
               .agg(F.countDistinct("complaint_id").cast("int").alias("complaint_count"),
                    F.collect_set(F.when(F.col("depth") == 0, F.col("capa_id"))).alias("_cmp_capas")))
    down = (fert_down.where("depth > 0").join(units.select(F.col("lot_id").alias("downstream_lot_id"),
                                                           "units_serialized", "units_in_field"), "downstream_lot_id", "left")
            .groupBy(F.col("upstream_lot_id").alias("lot_id"))
            .agg(F.countDistinct("downstream_lot_id").cast("int").alias("downstream_finished_lots"),
                 F.coalesce(F.sum("units_serialized"), F.lit(0)).cast("int").alias("downstream_units"),
                 F.coalesce(F.sum("units_in_field"), F.lit(0)).cast("int").alias("_down_in_field")))
    spc = spark.read.table(G("gold_spc_points")).where("rule_any").select("line_id", "sample_date")
    lot_days = lot.where("line_id IS NOT NULL AND order_start_ts IS NOT NULL").select(
        "lot_id", "line_id", F.to_date("order_start_ts").alias("_s"), F.to_date("order_end_ts").alias("_e"))
    spc_n = (lot_days.join(spc, (lot_days.line_id == spc.line_id) & (spc.sample_date >= lot_days._s)
                           & (spc.sample_date <= lot_days._e))
             .groupBy("lot_id").agg(F.count("*").cast("int").alias("spc_violation_count")))
    scope = spark.read.table("recall_lot_scope").select("recall_id", "lot_id")
    trig = spark.read.table(S("silver_recall")).select("recall_id", F.explode("trigger_component_lots").alias("_t"))
    chain = trig.join(clo, trig._t == clo.upstream_lot_id).select("recall_id", F.col("downstream_lot_id").alias("lot_id"))
    rec = scope.unionByName(chain).groupBy("lot_id").agg(sorted_csv("recall_id").alias("recall_ids"))
    j = (lot.join(sup, "supplier_id", "left").join(units, "lot_id", "left").join(consumed, "lot_id", "left")
         .join(ncr_n, "lot_id", "left").join(cmp_lot, "lot_id", "left").join(down, "lot_id", "left")
         .join(spc_n, "lot_id", "left").join(rec, "lot_id", "left"))
    in_field = F.when(F.col("material_type") == "FERT", F.col("units_in_field")).otherwise(F.col("_down_in_field"))
    capas = F.concat_ws(",", F.array_sort(F.array_distinct(F.filter(
        F.concat(F.coalesce("_ncr_capas", EMPTY), F.coalesce("_cmp_capas", EMPTY)), lambda x: x.isNotNull()))))
    return conform(j.select(
        "lot_id", "material_id", "material_desc", "material_type", "product_code", "supplier_id", "supplier_name",
        "plant_id", "line_id", "mfg_date", "expiry_date", "batch_status",
        F.when(F.col("material_type") == "ROH", F.col("_consumed")).otherwise(F.col("qty_good")).alias("qty_produced"),
        F.coalesce("units_serialized", F.lit(0)).alias("units_serialized"),
        F.coalesce("units_shipped", F.lit(0)).alias("units_shipped"),
        F.coalesce(in_field, F.lit(0)).alias("units_in_field"), F.coalesce("ncr_count", F.lit(0)).alias("ncr_count"),
        F.coalesce("complaint_count", F.lit(0)).alias("complaint_count"),
        F.when(in_field > 0, F.coalesce("complaint_count", F.lit(0)) * 1000.0 / in_field).alias("complaints_per_1k"),
        F.coalesce("spc_violation_count", F.lit(0)).alias("spc_violation_count"), "coa_status",
        F.nullif(capas, F.lit("")).alias("capa_ids"), "recall_ids",
        F.coalesce("downstream_finished_lots", F.lit(0)).alias("downstream_finished_lots"),
        F.coalesce("downstream_units", F.lit(0)).alias("downstream_units")), "lot_summary")


# ------------------------------------------------------------------------------------------------ customers
@dp.materialized_view(name=G("gold_dim_customer"), comment=comment("dim_customer"), schema=contract_ddl("dim_customer"))
def gold_dim_customer():
    c = spark.read.table(S("silver_customer"))
    versions = c.groupBy("customer_id").agg(F.count("*").cast("int").alias("versions"))
    ctry = spark.read.table(B("ref_country")).select("country_code", "region",
                                                     F.col("gdpr_scope").cast("boolean").alias("gdpr_scope"))
    cur = c.where("__END_AT IS NULL").join(versions, "customer_id").join(ctry, "country_code", "left")
    return conform(cur.select("customer_id", "customer_name", "customer_type", "country_code", "region", "city",
                              "gdpr_scope", F.col("__START_AT").alias("valid_from"), "versions"), "dim_customer")
