"""Device health and ML features (CONTRACT §6 ``gold_device_health_daily`` and ``gold_device_features_weekly``).

``daily_health`` aggregates valid telemetry per (serial, UTC day) and assigns the health status from
``calibration.HEALTH``:  ALERT = battery_v_min below the product's alert voltage, or >= 2 battery alarms, or
temp_c_max > 42 C, or >= 3 occlusion alarms, or >= 4 lead-off alarms;  WATCH = battery_v_min below the watch voltage
or >= 2 alarms of any kind;  OK otherwise.

``weekly_features`` builds one row per monitored device and week end (Sunday) with the trailing 7 / 28-day
aggregates and slopes of the daily health rows, alarm counts, device age / time in service and lot / supplier
quality signals known on or before ``week_end``. Label ``failed_next_30d`` = the device's first failure complaint
(failure mode in ``calibration.DEVICE_FAILURE_MODES``) has an event date in (week_end, week_end + 30]. Rows on or
after a device's failure date are excluded, and nothing dated after ``week_end`` enters a feature.

``FEATURE_COLUMNS`` is the numeric feature list the failure model trains on (DATA-ADV's train_failure_model).
"""
from __future__ import annotations

from synthetic import calibration as cal

FEATURE_COLUMNS = [
    "battery_v_min_7d", "battery_v_avg_7d", "battery_v_avg_28d", "battery_v_slope_28d", "battery_soc_min_7d",
    "runtime_on_battery_avg_7d", "runtime_on_battery_slope_28d", "temp_c_max_7d", "motor_current_ma_avg_7d",
    "pressure_kpa_max_7d", "lead_impedance_kohm_avg_7d", "cell_imbalance_mv_max_7d", "readings_7d", "alarm_count_7d",
    "alarm_count_28d", "bat_alarm_count_7d", "bat_alarm_count_28d", "lead_off_alarm_count_7d",
    "occlusion_alarm_count_7d", "device_age_days", "days_in_service", "lot_ncr_count", "lot_complaints_prior",
    "upstream_coa_flag", "upstream_supplier_ncr_count",
]
KEY_COLUMNS = ["serial_number", "week_end", "product_code", "finished_lot_id", "country_code", "firmware_version",
               "failed_next_30d", "failure_date"]
FIRST_WEEK_END = "2026-08-16"       # first Sunday with a full week of telemetry (window starts 2026-08-10)


def _map_sql(d: dict, col: str, default: str) -> str:
    whens = " ".join(f"WHEN '{k}' THEN {v}" for k, v in d.items())
    return f"CASE {col} {whens} ELSE {default} END"


def health_status_col():
    from pyspark.sql import functions as F

    h = cal.HEALTH
    alert_v = F.expr(_map_sql(h["battery_alert_v"], "product_code", "NULL"))
    watch_v = F.expr(_map_sql(h["battery_watch_v"], "product_code", "NULL"))
    alert = ((F.col("battery_v_min") < alert_v) | (F.col("bat_alarm_count") >= h["bat_alarm_alert"])
             | (F.col("temp_c_max") > h["temp_alert_c"]) | (F.col("occlusion_alarm_count") >= h["occlusion_alert"])
             | (F.col("lead_off_alarm_count") >= h["lead_off_alert"]))
    watch = (F.col("battery_v_min") < watch_v) | (F.col("alarm_count") >= h["alarm_watch"])
    return F.when(F.coalesce(alert, F.lit(False)), "ALERT").when(F.coalesce(watch, F.lit(False)), "WATCH") \
        .otherwise("OK")


def daily_health(telemetry, alarm_codes):
    """telemetry: silver_device_telemetry columns; alarm_codes: alarm_code, rule_family."""
    from pyspark.sql import functions as F

    fam = alarm_codes.select(F.col("alarm_code").alias("_code"), F.col("rule_family").alias("_fam"))
    t = telemetry.withColumn("day", F.to_date("event_ts"))
    alarms = (t.select("serial_number", "day", F.explode("alarm_codes").alias("_code"))
              .join(F.broadcast(fam), "_code", "left")
              .groupBy("serial_number", "day")
              .agg(F.count("*").cast("int").alias("alarm_count"),
                   F.count_if(F.col("_fam") == "BATTERY").cast("int").alias("bat_alarm_count"),
                   F.count_if(F.col("_code") == "E-LEAD-OFF").cast("int").alias("lead_off_alarm_count"),
                   F.count_if(F.col("_fam") == "OCCLUSION").cast("int").alias("occlusion_alarm_count")))
    agg = t.groupBy("serial_number", "day").agg(
        F.first("product_code", ignorenulls=True).alias("product_code"),
        F.max_by("firmware_version", "event_ts").alias("firmware_version"),
        F.count("*").cast("int").alias("readings"), F.min("battery_v").alias("battery_v_min"),
        F.avg("battery_v").alias("battery_v_avg"), F.min("battery_soc_pct").alias("battery_soc_min"),
        F.max("temp_c").alias("temp_c_max"), F.avg("motor_current_ma").alias("motor_current_ma_avg"),
        F.max("pressure_kpa").alias("pressure_kpa_max"), F.avg("lead_impedance_kohm").alias("lead_impedance_kohm_avg"),
        F.avg("runtime_on_battery_min").alias("runtime_on_battery_min_avg"),
        F.max("cell_imbalance_mv").alias("cell_imbalance_mv_max"))
    d = agg.join(alarms, ["serial_number", "day"], "left")
    for c in ("alarm_count", "bat_alarm_count", "lead_off_alarm_count", "occlusion_alarm_count"):
        d = d.withColumn(c, F.coalesce(F.col(c), F.lit(0)))
    return d.withColumn("health_status", health_status_col())


def _slope(x, y):
    """Least-squares slope aggregate of y on x (nulls in y ignored)."""
    from pyspark.sql import functions as F

    xv = F.when(y.isNotNull(), x)
    n = F.count(y)
    sx, sy = F.sum(xv), F.sum(y)
    sxy, sxx = F.sum(xv * y), F.sum(xv * xv)
    den = n * sxx - sx * sx
    return F.when(den != 0, (n * sxy - sx * sy) / den)


def weekly_features(health, devices, ncr, complaints, closure, lots):
    """health: daily_health rows (+ cell_imbalance_mv_max); devices: serial_number, product_code, finished_lot_id,
    country_code, mfg_date, install_date; ncr: lot_id, opened_date, detected_step; complaints: serial_number, lot_id,
    received_date, event_date, failure_mode_code; closure: upstream_lot_id, downstream_lot_id,
    upstream_material_type; lots: lot_id, coa_status."""
    from pyspark.sql import functions as F

    weeks = (health.agg(F.max("day").alias("_mx"))
             .select(F.explode(F.sequence(F.lit(FIRST_WEEK_END).cast("date"), F.col("_mx"),
                                          F.expr("INTERVAL 7 DAYS"))).alias("week_end")))
    h = health.alias("h").join(F.broadcast(weeks).alias("w"),
                               (F.col("h.day") <= F.col("w.week_end"))
                               & (F.col("h.day") > F.date_sub(F.col("w.week_end"), cal.FEATURE_WINDOWS_DAYS[1])))
    in7 = F.col("day") > F.date_sub(F.col("week_end"), cal.FEATURE_WINDOWS_DAYS[0])
    x = F.datediff(F.col("day"), F.col("week_end")).cast("double")
    w7 = lambda c: F.when(in7, F.col(c))  # noqa: E731
    f = h.groupBy("serial_number", "week_end").agg(
        F.max_by("firmware_version", "day").alias("firmware_version"),
        F.min(w7("battery_v_min")).alias("battery_v_min_7d"), F.avg(w7("battery_v_avg")).alias("battery_v_avg_7d"),
        F.avg("battery_v_avg").alias("battery_v_avg_28d"), _slope(x, F.col("battery_v_avg")).alias("battery_v_slope_28d"),
        F.min(w7("battery_soc_min")).alias("battery_soc_min_7d"),
        F.avg(w7("runtime_on_battery_min_avg")).alias("runtime_on_battery_avg_7d"),
        _slope(x, F.col("runtime_on_battery_min_avg")).alias("runtime_on_battery_slope_28d"),
        F.max(w7("temp_c_max")).alias("temp_c_max_7d"), F.avg(w7("motor_current_ma_avg")).alias("motor_current_ma_avg_7d"),
        F.max(w7("pressure_kpa_max")).alias("pressure_kpa_max_7d"),
        F.avg(w7("lead_impedance_kohm_avg")).alias("lead_impedance_kohm_avg_7d"),
        F.max(w7("cell_imbalance_mv_max")).alias("cell_imbalance_mv_max_7d"),
        F.coalesce(F.sum(w7("readings")), F.lit(0)).alias("readings_7d"),
        F.coalesce(F.sum(w7("alarm_count")), F.lit(0)).alias("alarm_count_7d"),
        F.sum("alarm_count").alias("alarm_count_28d"),
        F.coalesce(F.sum(w7("bat_alarm_count")), F.lit(0)).alias("bat_alarm_count_7d"),
        F.sum("bat_alarm_count").alias("bat_alarm_count_28d"),
        F.coalesce(F.sum(w7("lead_off_alarm_count")), F.lit(0)).alias("lead_off_alarm_count_7d"),
        F.coalesce(F.sum(w7("occlusion_alarm_count")), F.lit(0)).alias("occlusion_alarm_count_7d"))
    f = f.where(F.col("readings_7d") > 0)
    f = f.join(devices, "serial_number", "inner")
    f = (f.withColumn("device_age_days", F.datediff("week_end", "mfg_date"))
         .withColumn("days_in_service", F.datediff("week_end", "install_date")))
    lot_weeks = f.select("finished_lot_id", "week_end").distinct()
    lot_ncr = (lot_weeks.alias("l").join(ncr.alias("n"), (F.col("n.lot_id") == F.col("l.finished_lot_id"))
                                         & (F.col("n.opened_date") <= F.col("l.week_end")))
               .groupBy("l.finished_lot_id", "l.week_end").agg(F.count("*").alias("lot_ncr_count")))
    lot_cmp = (lot_weeks.alias("l").join(complaints.alias("c"), (F.col("c.lot_id") == F.col("l.finished_lot_id"))
                                         & (F.col("c.received_date") <= F.col("l.week_end")))
               .groupBy("l.finished_lot_id", "l.week_end").agg(F.count("*").alias("lot_complaints_prior")))
    up = closure.where((F.col("depth") > 0) & (F.col("upstream_material_type") == "ROH")).select(
        F.col("downstream_lot_id").alias("finished_lot_id"), F.col("upstream_lot_id").alias("_up"))
    coa = up.join(lots.select(F.col("lot_id").alias("_up"), "coa_status"), "_up", "left") \
        .groupBy("finished_lot_id").agg(F.max(F.when(F.col("coa_status").isin("FAIL", "CONCESSION"), 1).otherwise(0))
                                        .alias("upstream_coa_flag"))
    inc = ncr.where(F.col("detected_step") == "INCOMING").select(F.col("lot_id").alias("_up"), "opened_date")
    sup = (lot_weeks.alias("l").join(up.alias("u"), F.col("u.finished_lot_id") == F.col("l.finished_lot_id"))
           .join(inc.alias("i"), (F.col("i._up") == F.col("u._up")) & (F.col("i.opened_date") <= F.col("l.week_end")))
           .groupBy("l.finished_lot_id", "l.week_end").agg(F.count("*").alias("upstream_supplier_ncr_count")))
    keys = ["finished_lot_id", "week_end"]
    f = (f.join(lot_ncr, keys, "left").join(lot_cmp, keys, "left").join(sup, keys, "left")
         .join(coa, "finished_lot_id", "left"))
    for c in ("lot_ncr_count", "lot_complaints_prior", "upstream_supplier_ncr_count", "upstream_coa_flag"):
        f = f.withColumn(c, F.coalesce(F.col(c), F.lit(0)))
    fail = (complaints.where(F.col("failure_mode_code").isin(*cal.DEVICE_FAILURE_MODES) & F.col("serial_number").isNotNull())
            .groupBy("serial_number").agg(F.min("event_date").alias("failure_date")))
    f = f.join(fail, "serial_number", "left").where(F.col("failure_date").isNull() | (F.col("failure_date") > F.col("week_end")))
    label = (F.col("failure_date").isNotNull() & (F.col("failure_date") <= F.date_add("week_end", cal.LABEL_HORIZON_DAYS)))
    f = f.withColumn("failed_next_30d", F.when(label, 1).otherwise(0))
    return f.select(*KEY_COLUMNS, *FEATURE_COLUMNS)
