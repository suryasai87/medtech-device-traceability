"""Gold quality (CONTRACT §6 items 5–9, 16): complaints (region row filter), complaint signals, SPC points, NCR
Pareto, monthly quality KPIs and the supplier scorecard.

``complaints_enriched`` (pipeline-private view) is the one definition of a complaint's lot, plant, region, firmware
at the event date and recall; ``gold_complaints`` publishes it under the region row filter, and every downstream
aggregate reads the view, never the row-filtered table.
"""
from pyspark import pipelines as dp
from pyspark.sql import SparkSession
from pyspark.sql import functions as F

from mdt import medallion, signals, spc
from mdt.medallion import comment, conform, contract_ddl
from synthetic import calibration as cal

spark = SparkSession.getActiveSession()
C = medallion.conf(spark)
S = C.silver_t
G = C.gold_t
B = C.bronze_t
AS_OF = F.lit(cal.AS_OF_DATE.isoformat()).cast("date")


@dp.temporary_view(name="complaints_enriched")
def complaints_enriched():
    c = spark.read.table(S("silver_complaint"))
    prod = spark.read.table(B("ref_product")).select("product_code", F.col("family").alias("product_family"))
    ctry = spark.read.table(B("ref_country")).select("country_code", "region")
    fm = spark.read.table(B("ref_failure_mode")).select("failure_mode_code",
                                                         F.col("description").alias("failure_mode_desc"))
    lot = spark.read.table(S("silver_lot")).select("lot_id", "plant_id")
    rec = spark.read.table(S("silver_recall")).where("capa_id IS NOT NULL").groupBy("capa_id").agg(
        F.min("recall_id").alias("recall_id"))
    daily = spark.read.table("device_daily").select("serial_number", "day", "firmware_version")
    fw = (c.select("complaint_id", "serial_number", "event_date").alias("c")
          .join(daily.alias("d"), (F.col("c.serial_number") == F.col("d.serial_number"))
                & (F.col("d.day") <= F.coalesce(F.col("c.event_date"), F.col("d.day"))))
          .groupBy("c.complaint_id").agg(F.max_by("d.firmware_version", "d.day").alias("_tel_fw")))
    dev = spark.read.table("device_base").select("serial_number", F.col("current_firmware").alias("_dev_fw"),
                                                 F.col("shipped_firmware").alias("_ship_fw"))
    j = (c.join(prod, "product_code", "left").join(ctry, "country_code", "left").join(fm, "failure_mode_code", "left")
         .join(lot, "lot_id", "left").join(rec, "capa_id", "left").join(fw, "complaint_id", "left")
         .join(dev, "serial_number", "left"))
    on_time = (F.when(~F.col("reportable"), F.lit(None).cast("boolean"))
               .when(F.col("report_submitted_date").isNotNull(),
                     F.col("report_submitted_date") <= F.col("report_due_date"))
               .when(F.col("report_due_date") < AS_OF, F.lit(False)))
    return j.select(
        "complaint_id", "sf_case_id", "received_date", "event_date", "product_code", "product_family",
        "serial_number", "lot_id", "linked_by", "country_code", "region", "failure_mode_code", "failure_mode_desc",
        "patient_involvement", "reportable", "report_type", "report_due_date", "report_submitted_date",
        on_time.alias("report_on_time"),
        F.datediff("report_submitted_date", "received_date").cast("int").alias("days_to_report"),
        "investigation_status", "capa_id", "recall_id",
        F.coalesce("_tel_fw", "_dev_fw", "_ship_fw").alias("firmware_version"), "plant_id", "description_redacted")


@dp.materialized_view(name=G("gold_complaints"), comment=comment("complaints"), schema=contract_ddl("complaints"),
                      row_filter=f"ROW FILTER {C.gov_fn('fn_region_filter')} ON (region)")
def gold_complaints():
    return conform(spark.read.table("complaints_enriched"), "complaints")


# ------------------------------------------------------------------------------------------------ signals
@dp.materialized_view(name=G("gold_complaint_signals"), comment=comment("complaint_signals"),
                      schema=contract_ddl("complaint_signals"))
def gold_complaint_signals():
    c = spark.read.table("complaints_enriched").select("received_date", "product_code", "failure_mode_code",
                                                       "lot_id", "firmware_version")
    d = spark.read.table("device_base").select(
        "product_code", F.coalesce("install_date", "implant_date").alias("in_service_date"),
        F.col("returned_date").alias("out_of_service_date"))
    return conform(signals.complaint_signals(spark, c, d, cal.AS_OF_DATE.isoformat()), "complaint_signals")


# ------------------------------------------------------------------------------------------------ SPC / NCR
@dp.materialized_view(name=G("gold_spc_points"), comment=comment("spc_points"), schema=contract_ddl("spc_points"))
def gold_spc_points():
    m = spark.read.table(S("silver_process_measurement"))
    mat = spark.read.table(S("silver_material")).select("material_id", "product_code")
    return conform(spc.spc_points(m.join(mat, "material_id", "left")), "spc_points")


@dp.materialized_view(name=G("gold_ncr_pareto"), comment=comment("ncr_pareto"), schema=contract_ddl("ncr_pareto"))
def gold_ncr_pareto():
    n = spark.read.table(S("silver_ncr"))
    lot = spark.read.table(S("silver_lot")).select("lot_id", "material_type", F.col("product_code").alias("_pc"))
    j = n.join(lot, "lot_id", "left")
    pc = (F.when(F.col("material_type") == "ROH", "COMPONENT").when(F.col("_pc").isNotNull(), F.col("_pc"))
          .otherwise("SUBASSEMBLY"))
    return conform(j.groupBy(F.trunc("opened_date", "month").alias("month"), "plant_id", pc.alias("product_code"),
                             "defect_code")
                   .agg(F.count("*").cast("int").alias("ncr_count"), F.sum("qty_affected").alias("qty_affected")),
                   "ncr_pareto")


# ------------------------------------------------------------------------------------------------ KPIs
@dp.materialized_view(name=G("gold_quality_kpis_monthly"), comment=comment("quality_kpis_monthly"),
                      schema=contract_ddl("quality_kpis_monthly"))
def gold_quality_kpis_monthly():
    prod = spark.read.table(B("ref_product")).select("product_code", F.col("family").alias("product_family"),
                                                     "plant_id")
    months = spark.range(1).select(F.explode(F.sequence(F.lit(cal.WINDOW_START.isoformat()).cast("date"),
                                                        F.trunc(AS_OF, "month"), F.expr("INTERVAL 1 MONTH")))
                                   .alias("month"))
    grid = months.crossJoin(prod)
    dev = spark.read.table("device_base")
    built = dev.groupBy(F.trunc("mfg_date", "month").alias("month"), "product_code").agg(
        F.count("*").cast("int").alias("units_built"),
        F.count_if(F.col("final_test_result") == "FAIL").cast("int").alias("units_failed_final_test"))
    shipped = dev.where("ship_date IS NOT NULL").groupBy(F.trunc("ship_date", "month").alias("month"),
                                                          "product_code").agg(
        F.count("*").cast("int").alias("units_shipped"))
    inb = (grid.select("month", "product_code").join(dev.select("product_code", "ship_date", "returned_date"),
                                                     "product_code")
           .where((F.col("ship_date") <= F.last_day("month"))
                  & (F.col("returned_date").isNull() | (F.col("returned_date") > F.last_day("month"))))
           .groupBy("month", "product_code").agg(F.count("*").cast("int").alias("installed_base")))
    lot = spark.read.table(S("silver_lot")).select("lot_id", F.col("product_code").alias("_pc"))
    ncr = (spark.read.table(S("silver_ncr")).join(lot, "lot_id").where("_pc IS NOT NULL")
           .groupBy(F.trunc("opened_date", "month").alias("month"), F.col("_pc").alias("product_code"))
           .agg(F.count("*").cast("int").alias("ncr_count")))
    c = spark.read.table("complaints_enriched")
    cm = c.groupBy(F.trunc("received_date", "month").alias("month"), "product_code").agg(
        F.count("*").cast("int").alias("complaints"),
        F.count_if("reportable").cast("int").alias("reportable_complaints"),
        F.count_if(F.col("patient_involvement").isin("SERIOUS_INJURY", "DEATH")).cast("int")
        .alias("serious_injury_complaints"),
        (F.count_if(F.col("report_on_time") == True) * 100.0  # noqa: E712
         / F.nullif(F.count_if(F.col("report_on_time").isNotNull()), F.lit(0))).alias("reports_on_time_pct"))
    capa = spark.read.table(S("silver_capa"))
    co = capa.groupBy(F.trunc("opened_date", "month").alias("month"), "product_code").agg(
        F.count("*").cast("int").alias("capa_opened"))
    cc = capa.where("closed_date IS NOT NULL").groupBy(F.trunc("closed_date", "month").alias("month"),
                                                       "product_code").agg(
        F.count("*").cast("int").alias("capa_closed"),
        F.avg(F.datediff("closed_date", "opened_date")).alias("avg_capa_cycle_days"))
    rec = spark.read.table(S("silver_recall")).select("recall_id", "initiated_date", "status",
                                                       F.explode("product_codes").alias("product_code"))
    ofa = (grid.select("month", "product_code").join(rec, "product_code")
           .where((F.col("initiated_date") <= F.last_day("month")) & (F.col("status") != "CLOSED"))
           .groupBy("month", "product_code").agg(F.count("*").cast("int").alias("open_field_actions")))
    keys = ["month", "product_code"]
    j = (grid.join(built, keys, "left").join(shipped, keys, "left").join(inb, keys, "left").join(ncr, keys, "left")
         .join(cm, keys, "left").join(co, keys, "left").join(cc, keys, "left").join(ofa, keys, "left"))
    z = lambda col: F.coalesce(F.col(col), F.lit(0))  # noqa: E731
    out = j.select(
        "month", "product_code", "product_family", "plant_id", z("units_built").alias("units_built"),
        z("units_failed_final_test").alias("units_failed_final_test"),
        F.when(z("units_built") > 0, 1 - z("units_failed_final_test") / z("units_built")).alias("first_pass_yield"),
        z("ncr_count").alias("ncr_count"), z("units_shipped").alias("units_shipped"),
        z("installed_base").alias("installed_base"), z("complaints").alias("complaints"),
        F.when(z("installed_base") > 0, z("complaints") * 1000.0 / z("installed_base")).alias(
            "complaints_per_1k_installed"),
        z("reportable_complaints").alias("reportable_complaints"),
        z("serious_injury_complaints").alias("serious_injury_complaints"), "reports_on_time_pct",
        z("capa_opened").alias("capa_opened"), z("capa_closed").alias("capa_closed"), "avg_capa_cycle_days",
        z("open_field_actions").alias("open_field_actions"))
    return conform(out, "quality_kpis_monthly")


# ------------------------------------------------------------------------------------------------ suppliers
@dp.materialized_view(name=G("gold_supplier_quality"), comment=comment("supplier_quality"),
                      schema=contract_ddl("supplier_quality"))
def gold_supplier_quality():
    sup = spark.read.table(S("silver_supplier"))
    lots = spark.read.table(S("silver_lot")).where("material_type = 'ROH'").select(
        "lot_id", "supplier_id", "material_id", "coa_status")
    agg = lots.groupBy("supplier_id").agg(
        F.countDistinct("material_id").cast("int").alias("materials"), F.count("*").cast("int").alias("lots_received"),
        F.count_if(F.col("coa_status") == "FAIL").cast("int").alias("coa_fail"),
        F.count_if(F.col("coa_status") == "CONCESSION").cast("int").alias("coa_concession"))
    ncr = (spark.read.table(S("silver_ncr")).join(lots.select("lot_id", "supplier_id"), "lot_id")
           .groupBy("supplier_id").agg(F.count("*").cast("int").alias("ncr_count")))
    clo = spark.read.table(G("gold_lot_closure")).where("downstream_material_type = 'FERT' AND depth > 0")
    down = clo.join(lots.select(F.col("lot_id").alias("upstream_lot_id"), "supplier_id"), "upstream_lot_id") \
        .select("supplier_id", F.col("downstream_lot_id").alias("lot_id")).distinct()
    cmp = spark.read.table("complaints_enriched").select("complaint_id", "lot_id")
    dc = down.join(cmp, "lot_id").groupBy("supplier_id").agg(
        F.countDistinct("complaint_id").cast("int").alias("downstream_complaints"))
    dev = spark.read.table("device_base").where("under_recall").select(F.col("finished_lot_id").alias("lot_id"),
                                                                       "serial_number")
    du = down.join(dev, "lot_id").groupBy("supplier_id").agg(
        F.countDistinct("serial_number").cast("int").alias("downstream_units_under_recall"))
    j = (sup.join(agg, "supplier_id", "left").join(ncr, "supplier_id", "left").join(dc, "supplier_id", "left")
         .join(du, "supplier_id", "left"))
    z = lambda col: F.coalesce(F.col(col), F.lit(0))  # noqa: E731
    tier = (F.when((z("downstream_units_under_recall") > 0) | (z("coa_fail") >= 2), "HIGH")
            .when((z("coa_fail") >= 1) | (z("coa_concession") >= 1) | (z("ncr_count") >= 6), "MEDIUM")
            .otherwise("LOW"))
    return conform(j.select("supplier_id", "supplier_name", "country_code", z("materials").alias("materials"),
                            z("lots_received").alias("lots_received"), z("coa_fail").alias("coa_fail"),
                            z("coa_concession").alias("coa_concession"), z("ncr_count").alias("ncr_count"),
                            z("downstream_complaints").alias("downstream_complaints"),
                            z("downstream_units_under_recall").alias("downstream_units_under_recall"),
                            tier.alias("risk_tier")), "supplier_quality")
