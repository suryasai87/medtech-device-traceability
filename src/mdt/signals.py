"""Complaint signal detection (CONTRACT §6 ``gold_complaint_signals``) — statistical signals, not root causes.

Per series (product_code, failure_mode_code) and complaint-receipt week (Monday):

    observed   complaints received in the week
    expected   trailing baseline rate x installed base; rate = complaints / installed unit-weeks over the weeks
               [w - 30, w - 5] (calibration.SIGNAL_BASELINE_WEEKS), floored at SIGNAL_MIN_EXPECTED
    z_score    (observed - expected) / sqrt(expected)               (Poisson)
    cusum      max(0, sum over the last 8 weeks of (z - k)), k = CUSUM_K   (windowed upper CUSUM)
    signal     observed >= SIGNAL_MIN_OBSERVED and z >= SIGNAL_Z and cusum >= SIGNAL_CUSUM_H
    lot concentration       complaints of the top 3 lots / (complaints + 15) over the trailing 8 weeks — the
                            pseudo-count (LOT_CONCENTRATION_PSEUDO_COUNT) keeps a handful of complaints from
                            looking lot-concentrated
    firmware concentration  share of the trailing 8 weeks' complaints on the top firmware
    classification  NONE (no signal) | FIRMWARE_RELATED (firmware share >= 0.80 and lot share < 0.25) |
                    LOT_RELATED (lot share >= 0.25) | DIFFUSE

Inputs (batch DataFrames):
  complaints  received_date, product_code, failure_mode_code, lot_id, firmware_version
  devices     product_code, in_service_date, out_of_service_date (null = still in the field)
"""
from __future__ import annotations

from synthetic import calibration as cal


def weekly_installed(devices, weeks):
    """(product_code, week_start, installed) for every product x week of ``weeks`` (column week_start)."""
    from pyspark.sql import Window
    from pyspark.sql import functions as F

    ev = devices.where(F.col("in_service_date").isNotNull()).select(
        "product_code", F.date_trunc("week", "in_service_date").cast("date").alias("w"), F.lit(1).alias("d"))
    out = devices.where(F.col("out_of_service_date").isNotNull() & F.col("in_service_date").isNotNull()).select(
        "product_code", F.date_trunc("week", "out_of_service_date").cast("date").alias("w"), F.lit(-1).alias("d"))
    deltas = ev.unionByName(out).groupBy("product_code", "w").agg(F.sum("d").alias("delta"))
    grid = devices.select("product_code").distinct().crossJoin(weeks.select("week_start"))
    g = grid.join(deltas, (grid.product_code == deltas.product_code) & (grid.week_start == deltas.w), "left") \
        .select(grid.product_code, grid.week_start, F.coalesce(deltas.delta, F.lit(0)).alias("delta"))
    o = Window.partitionBy("product_code").orderBy("week_start").rowsBetween(Window.unboundedPreceding, 0)
    return g.withColumn("installed", F.sum("delta").over(o).cast("long")).drop("delta")


def week_grid(spark, first, last):
    from pyspark.sql import functions as F

    return spark.range(1).select(F.explode(F.sequence(F.date_trunc("week", F.lit(first)).cast("date"),
                                                      F.date_trunc("week", F.lit(last)).cast("date"),
                                                      F.expr("INTERVAL 7 DAYS"))).alias("week_start"))


def _top(c, grid, key: str, n: int, pseudo: float = 0.0):
    """Top-n share and list of ``key`` over the trailing concentration window of every grid row."""
    from pyspark.sql import Window
    from pyspark.sql import functions as F

    win = cal.CONCENTRATION_WINDOW_WEEKS
    j = grid.alias("g").join(
        c.alias("c"),
        (F.col("g.product_code") == F.col("c.product_code")) & (F.col("g.failure_mode_code") == F.col("c.failure_mode_code"))
        & (F.col("c.week") <= F.col("g.week_start")) & (F.col("c.week") > F.date_sub(F.col("g.week_start"), 7 * win)))
    j = j.select("g.product_code", "g.failure_mode_code", "g.week_start", F.col(f"c.{key}").alias("k"))
    tot = j.groupBy("product_code", "failure_mode_code", "week_start").agg(F.count("*").alias("_tot"))
    per = j.where(F.col("k").isNotNull()).groupBy("product_code", "failure_mode_code", "week_start", "k") \
        .agg(F.count("*").alias("_n"))
    r = Window.partitionBy("product_code", "failure_mode_code", "week_start").orderBy(F.desc("_n"), F.asc("k"))
    top = per.withColumn("_r", F.row_number().over(r)).where(F.col("_r") <= n)
    agg = top.groupBy("product_code", "failure_mode_code", "week_start").agg(
        F.sum("_n").alias("_top_n"),
        F.concat_ws(",", F.transform(F.array_sort(F.collect_list(F.struct("_r", "k"))), lambda x: x["k"])).alias("_list"))
    return tot.join(agg, ["product_code", "failure_mode_code", "week_start"], "left").select(
        "product_code", "failure_mode_code", "week_start",
        (F.coalesce(F.col("_top_n"), F.lit(0)) / (F.col("_tot") + F.lit(pseudo))).alias("_share"), F.col("_list"))


def complaint_signals(spark, complaints, devices, as_of_date):
    from pyspark.sql import Window
    from pyspark.sql import functions as F

    c = complaints.where(F.col("received_date").isNotNull() & F.col("product_code").isNotNull()
                         & F.col("failure_mode_code").isNotNull()) \
        .withColumn("week", F.date_trunc("week", "received_date").cast("date"))
    weeks = week_grid(spark, cal.WINDOW_START, as_of_date)
    series = c.select("product_code", "failure_mode_code").distinct()
    grid = series.crossJoin(weeks)
    obs = c.groupBy("product_code", "failure_mode_code", F.col("week").alias("week_start")).agg(
        F.count("*").cast("int").alias("observed"))
    inst = weekly_installed(devices, weeks)
    g = (grid.join(obs, ["product_code", "failure_mode_code", "week_start"], "left")
         .join(inst, ["product_code", "week_start"], "left")
         .withColumn("observed", F.coalesce("observed", F.lit(0)))
         .withColumn("installed", F.coalesce("installed", F.lit(0))))
    lo, hi = cal.SIGNAL_BASELINE_WEEKS
    o = Window.partitionBy("product_code", "failure_mode_code").orderBy("week_start")
    base = o.rowsBetween(-lo, -hi)
    g = (g.withColumn("_bc", F.sum("observed").over(base)).withColumn("_be", F.sum("installed").over(base))
         .withColumn("_rate", F.when(F.col("_be") > 0, F.col("_bc") / F.col("_be")).otherwise(F.lit(0.0)))
         .withColumn("expected", F.greatest(F.col("_rate") * F.col("installed"), F.lit(cal.SIGNAL_MIN_EXPECTED)))
         .withColumn("z_score", (F.col("observed") - F.col("expected")) / F.sqrt("expected")))
    cw = o.rowsBetween(-(cal.CUSUM_WINDOW_WEEKS - 1), 0)
    g = g.withColumn("cusum", F.greatest(F.lit(0.0), F.sum(F.col("z_score") - cal.CUSUM_K).over(cw)))
    g = g.withColumn("signal", (F.col("observed") >= cal.SIGNAL_MIN_OBSERVED) & (F.col("z_score") >= cal.SIGNAL_Z)
                     & (F.col("cusum") >= cal.SIGNAL_CUSUM_H))
    s = Window.partitionBy("product_code", "failure_mode_code")
    g = g.withColumn("first_signal_week", F.min(F.when(F.col("signal"), F.col("week_start"))).over(s))
    keys = ["product_code", "failure_mode_code", "week_start"]
    lots = _top(c, grid, "lot_id", cal.LOT_TOP_N, cal.LOT_CONCENTRATION_PSEUDO_COUNT).withColumnRenamed("_share", "lot_concentration") \
        .withColumnRenamed("_list", "top_lots")
    fw = _top(c, grid, "firmware_version", 1).withColumnRenamed("_share", "firmware_concentration") \
        .withColumnRenamed("_list", "top_firmware")
    g = g.join(lots, keys, "left").join(fw, keys, "left")
    cls = (F.when(~F.col("signal"), "NONE")
           .when((F.coalesce("firmware_concentration", F.lit(0.0)) >= cal.FIRMWARE_CONCENTRATION_MIN)
                 & (F.coalesce("lot_concentration", F.lit(0.0)) < cal.LOT_CONCENTRATION_MIN), "FIRMWARE_RELATED")
           .when(F.coalesce("lot_concentration", F.lit(0.0)) >= cal.LOT_CONCENTRATION_MIN, "LOT_RELATED")
           .otherwise("DIFFUSE"))
    g = g.withColumn("classification", cls)
    return g.select("week_start", "product_code", "failure_mode_code", "observed", "expected", "z_score", "cusum",
                    "signal", "first_signal_week", "lot_concentration",
                    F.nullif(F.col("top_lots"), F.lit("")).alias("top_lots"), "firmware_concentration",
                    F.nullif(F.col("top_firmware"), F.lit("")).alias("top_firmware"), "classification")
