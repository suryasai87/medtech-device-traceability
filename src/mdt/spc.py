"""Statistical process control (CONTRACT §6 ``gold_spc_points``): daily X-bar points with Western Electric rules.

Series = (plant_id, line_id, step, parameter). One point per sample day (subgroup = that day's samples).
Center line and sigma come from the first ``baseline_days`` (90) days of each series: center = mean of the daily
means, sigma = sample standard deviation of the daily means; limits = center +/- 3 sigma.

    rule 1  a point beyond 3 sigma
    rule 2  9 consecutive points on the same side of the center line
    rule 3  6 consecutive points steadily increasing or decreasing
``first_violation_date`` = first sample day with any rule, per series. ``synthetic.stories.we_violations`` is the
numpy twin the generator uses to plant the S2 drift; both must agree (unit-tested).
"""
from __future__ import annotations

from synthetic import calibration as cal

SERIES = ["plant_id", "line_id", "step", "parameter"]


def daily_points(measurements):
    """measurements: plant_id, line_id, product_code, step, parameter, uom, value, lsl, usl, sample_ts."""
    from pyspark.sql import functions as F

    return (measurements.withColumn("sample_date", F.to_date("sample_ts"))
            .groupBy(*SERIES, "sample_date")
            .agg(F.first("product_code", ignorenulls=True).alias("product_code"),
                 F.first("uom", ignorenulls=True).alias("uom"), F.count("*").cast("int").alias("n"),
                 F.avg("value").alias("mean_value"), F.max("lsl").alias("lsl"), F.max("usl").alias("usl")))


def spc_points(measurements, baseline_days: int = cal.SPC_BASELINE_DAYS):
    from pyspark.sql import Window
    from pyspark.sql import functions as F

    pts = daily_points(measurements)
    s = Window.partitionBy(*SERIES)
    pts = pts.withColumn("_first", F.min("sample_date").over(s))
    base = (pts.where(F.datediff("sample_date", "_first") < baseline_days).groupBy(*SERIES)
            .agg(F.avg("mean_value").alias("center_line"), F.stddev_samp("mean_value").alias("sigma")))
    pts = pts.join(base, SERIES, "left")
    o = Window.partitionBy(*SERIES).orderBy("sample_date")
    r2 = o.rowsBetween(-(cal.SPC_RULE2_RUN - 1), 0)
    r3 = o.rowsBetween(-(cal.SPC_RULE3_RUN - 2), 0)
    side = F.signum(F.col("mean_value") - F.col("center_line"))
    pts = (pts.withColumn("_side", side)
           .withColumn("_diff", F.signum(F.col("mean_value") - F.lag("mean_value").over(o))))
    rule1 = F.abs(F.col("mean_value") - F.col("center_line")) > 3 * F.col("sigma")
    rule2 = (F.count("_side").over(r2) == cal.SPC_RULE2_RUN) & \
        (F.abs(F.sum("_side").over(r2)) == cal.SPC_RULE2_RUN)
    rule3 = (F.count("_diff").over(r3) == cal.SPC_RULE3_RUN - 1) & \
        (F.abs(F.sum("_diff").over(r3)) == cal.SPC_RULE3_RUN - 1)
    pts = (pts.withColumn("rule_1", F.coalesce(rule1, F.lit(False)))
           .withColumn("rule_2", F.coalesce(rule2, F.lit(False)))
           .withColumn("rule_3", F.coalesce(rule3, F.lit(False))))
    pts = pts.withColumn("rule_any", F.col("rule_1") | F.col("rule_2") | F.col("rule_3"))
    pts = pts.withColumn("first_violation_date", F.min(F.when(F.col("rule_any"), F.col("sample_date"))).over(s))
    return pts.select(*SERIES[:2], "product_code", *SERIES[2:], "uom", "sample_date", "n", "mean_value",
                      "center_line", "sigma", (F.col("center_line") + 3 * F.col("sigma")).alias("ucl"),
                      (F.col("center_line") - 3 * F.col("sigma")).alias("lcl"), "lsl", "usl", "rule_1", "rule_2",
                      "rule_3", "rule_any", "first_violation_date")
