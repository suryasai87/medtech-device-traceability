"""Job task ``telemetry_alerts_stream`` — Spark Structured Streaming device-health alert rules (CONTRACT §7).

``readStream.table(<prefix>silver.silver_device_telemetry)`` → ``withWatermark("event_ts", ALERT_WATERMARK)`` →
one stateful aggregation per serial and 1-day tumbling window that also evaluates the per-event predicates (reading
below the product's battery threshold, reading over temperature, alarm codes by family) → ``foreachBatch``:

1. explode the updated windows into the rules of ``calibration.ALERT_RULES`` that fire (deterministic
   ``alert_id = sha2(serial|rule|window_start)``), add the finished lot from ``gold_device_trace``;
2. Delta ``MERGE`` into ``<prefix>gold.device_health_alerts`` (a window that grows updates its metric / counts;
   the first ``detected_at`` / ``batch_id`` are kept);
3. upsert the same rows into Lakebase ``<lakebase_schema>.live_device_alerts`` (``ON CONFLICT (alert_id)``);
4. ``MERGE`` one row into ``<prefix>gold.stream_progress`` (``latency_sec = processed_at − max_event_ts``).

Output mode ``update``, ``trigger(availableNow=True)`` (the only trigger serverless supports), checkpoint
``/Volumes/<catalog>/<prefix>bronze/checkpoints/telemetry_alerts/``. Re-runs are idempotent (keys + MERGE). When the
checkpoint is new or belongs to an older incarnation of the source table (a full refresh rebuilds it), the
checkpoint is cleared and the three sinks are emptied first, so they are rebuilt from the current telemetry.
After the run, ``input_rows`` per micro-batch is filled from the query's progress reports.

The ``foreachBatch`` function runs in a Spark Connect server-side Python worker: it only uses pyspark, psycopg and
plain values captured in its closure (never this repo's modules, which the worker cannot import).
"""
from __future__ import annotations

import os
import shutil
import sys
import time
from pathlib import Path
from typing import Any

if "--root" in sys.argv:
    _ROOT = Path(sys.argv[sys.argv.index("--root") + 1]).resolve()
    for _p in (_ROOT / "src", _ROOT / "src" / "jobs"):
        if str(_p) not in sys.path:
            sys.path.insert(0, str(_p))

QUERY_NAME = "telemetry_alerts"
CHECKPOINT_DIR = "telemetry_alerts"
SOURCE_MARKER = "_mdt_source_table_id"
SOURCE_TABLE = "silver_device_telemetry"
ALERTS_DATASET, PROGRESS_DATASET = "health_alerts", "stream_progress"
ALERT_COLUMNS = ["alert_id", "serial_number", "product_code", "finished_lot_id", "country_code", "rule_code",
                 "severity", "window_start", "window_end", "metric_value", "threshold", "event_count",
                 "first_event_ts", "last_event_ts", "detected_at", "batch_id"]
TS_COLUMNS = {"window_start", "window_end", "first_event_ts", "last_event_ts", "detected_at"}


# ── rule specification (pure; unit-tested) ───────────────────────────────────────────────────────────────────
def rule_spec(alert_rules: dict[str, dict[str, Any]], alarm_codes: list[tuple]) -> dict[str, Any]:
    """Flatten ``calibration.ALERT_RULES`` + ``ALARM_CODES`` into plain values (picklable into foreachBatch).

    Returns ``{"battery_v": {product: threshold}, "temp_c": threshold, "families": {name: [codes]},
    "rules": {rule: {kind, threshold, severity, op, ...}}}``."""
    families: dict[str, list[str]] = {}
    for code, _desc, _sev, family, _products, _rate in alarm_codes:
        families.setdefault(family, []).append(code)
    rules: dict[str, dict[str, Any]] = {}
    battery: dict[str, float] = {}
    temp = None
    for name, r in alert_rules.items():
        if r.get("metric") == "battery_v_min":
            battery = {p: float(v) for p, v in r["products"].items()}
            rules[name] = {"kind": "battery_sag", "op": r["op"], "min_events": int(r.get("min_events", 1)),
                           "severity": r["severity"]}
        elif r.get("metric") == "temp_c_max":
            temp = float(r["threshold"])
            rules[name] = {"kind": "over_temp", "op": r["op"], "threshold": temp,
                           "min_events": int(r.get("min_events", 1)), "severity": r["severity"]}
        elif "alarm_family" in r or "alarm_code" in r:
            codes = families.get(r["alarm_family"], []) if "alarm_family" in r else [r["alarm_code"]]
            if not codes:
                raise ValueError(f"rule {name}: no alarm codes for {r}")
            rules[name] = {"kind": "alarm_burst", "codes": sorted(codes), "op": r["op"],
                           "threshold": float(r["threshold"]), "severity": r["severity"]}
        else:
            raise ValueError(f"rule {name}: unsupported definition {r}")
        if r.get("window", "1 day") != "1 day":
            raise ValueError(f"rule {name}: only 1-day windows are implemented (got {r.get('window')})")
    if not battery or temp is None:
        raise ValueError("ALERT_RULES must define the battery_v_min and temp_c_max rules")
    return {"battery_v": battery, "temp_c": temp, "families": families, "rules": rules}


def evaluate_window(w: dict[str, Any], spec: dict[str, Any]) -> list[dict[str, Any]]:
    """Pure reference of the rule logic for one aggregated window (used by the unit tests to pin the Spark
    expressions in :func:`alerts_from_windows`). ``w`` keys: the aggregate columns of :func:`window_aggregates`."""
    out = []
    for rule, r in spec["rules"].items():
        if r["kind"] == "battery_sag":
            n = w.get("sag_events") or 0
            thr = spec["battery_v"].get(w.get("product_code"))
            if thr is not None and n >= r["min_events"]:
                out.append({"rule_code": rule, "metric_value": w["battery_v_min"], "threshold": thr,
                            "event_count": n, "severity": r["severity"]})
        elif r["kind"] == "over_temp":
            n = w.get("over_temp_events") or 0
            if n >= r["min_events"]:
                out.append({"rule_code": rule, "metric_value": w["temp_c_max"], "threshold": r["threshold"],
                            "event_count": n, "severity": r["severity"]})
        else:
            n = w.get(f"alarms_{rule.lower()}") or 0
            if n >= r["threshold"]:
                out.append({"rule_code": rule, "metric_value": float(n), "threshold": r["threshold"],
                            "event_count": n, "severity": r["severity"]})
    return out


def window_aggregates(spec: dict[str, Any]) -> list[Any]:
    """Streaming aggregate expressions per (serial, 1-day window): metrics + per-event rule predicates."""
    from pyspark.sql import functions as F

    bat = F.lit(None).cast("double")
    for product, thr in sorted(spec["battery_v"].items()):
        bat = F.when(F.col("product_code") == product, F.lit(thr)).otherwise(bat)
    sag = F.col("battery_v") < bat
    hot = F.col("temp_c") > F.lit(spec["temp_c"])
    aggs = [
        F.max("product_code").alias("product_code"),
        F.max_by("country_code", "event_ts").alias("country_code"),
        F.count(F.lit(1)).alias("readings"),
        F.min("battery_v").alias("battery_v_min"),
        F.max("temp_c").alias("temp_c_max"),
        F.sum(F.when(sag, 1).otherwise(0)).alias("sag_events"),
        F.min(F.when(sag, F.col("event_ts"))).alias("sag_first_ts"),
        F.max(F.when(sag, F.col("event_ts"))).alias("sag_last_ts"),
        F.sum(F.when(hot, 1).otherwise(0)).alias("over_temp_events"),
        F.min(F.when(hot, F.col("event_ts"))).alias("over_temp_first_ts"),
        F.max(F.when(hot, F.col("event_ts"))).alias("over_temp_last_ts"),
        F.max("event_ts").alias("last_event_ts"),
    ]
    for rule, r in sorted(spec["rules"].items()):
        if r["kind"] != "alarm_burst":
            continue
        codes = F.array(*[F.lit(c) for c in r["codes"]])
        hits = F.size(F.array_intersect(F.coalesce(F.col("alarm_codes"), F.array().cast("array<string>")), codes))
        n_alarms = F.size(F.filter(F.coalesce(F.col("alarm_codes"), F.array().cast("array<string>")),
                                   lambda x: F.array_contains(codes, x)))
        key = rule.lower()
        aggs += [F.sum(n_alarms).alias(f"alarms_{key}"),
                 F.min(F.when(hits > 0, F.col("event_ts"))).alias(f"alarms_{key}_first_ts"),
                 F.max(F.when(hits > 0, F.col("event_ts"))).alias(f"alarms_{key}_last_ts")]
    return aggs


def alerts_from_windows(windows: Any, spec: dict[str, Any], batch_id: int) -> Any:
    """Updated windows → one row per fired rule, in contract order minus ``finished_lot_id`` (joined later)."""
    from pyspark.sql import functions as F

    bat = F.lit(None).cast("double")
    for product, thr in sorted(spec["battery_v"].items()):
        bat = F.when(F.col("product_code") == product, F.lit(thr)).otherwise(bat)
    parts = []
    for rule, r in sorted(spec["rules"].items()):
        if r["kind"] == "battery_sag":
            cond = (F.col("sag_events") >= r["min_events"]) & bat.isNotNull()
            cols = (F.col("battery_v_min"), bat, F.col("sag_events"), F.col("sag_first_ts"), F.col("sag_last_ts"))
        elif r["kind"] == "over_temp":
            cond = F.col("over_temp_events") >= r["min_events"]
            cols = (F.col("temp_c_max"), F.lit(r["threshold"]), F.col("over_temp_events"),
                    F.col("over_temp_first_ts"), F.col("over_temp_last_ts"))
        else:
            k = f"alarms_{rule.lower()}"
            cond = F.col(k) >= F.lit(r["threshold"])
            cols = (F.col(k).cast("double"), F.lit(r["threshold"]), F.col(k), F.col(f"{k}_first_ts"),
                    F.col(f"{k}_last_ts"))
        metric, thr, n, first, last = cols
        parts.append(windows.where(cond).select(
            F.col("serial_number"), F.col("product_code"), F.col("country_code"), F.lit(rule).alias("rule_code"),
            F.lit(r["severity"]).alias("severity"), F.col("window.start").alias("window_start"),
            F.col("window.end").alias("window_end"), metric.cast("double").alias("metric_value"),
            thr.cast("double").alias("threshold"), n.cast("int").alias("event_count"),
            first.alias("first_event_ts"), last.alias("last_event_ts")))
    out = parts[0]
    for p in parts[1:]:
        out = out.unionByName(p)
    alert_id = F.sha2(F.concat_ws("|", F.col("serial_number"), F.col("rule_code"),
                                  F.date_format(F.col("window_start"), "yyyy-MM-dd'T'HH:mm:ss'Z'")), 256)
    return out.select(alert_id.alias("alert_id"), "*", F.current_timestamp().alias("detected_at"),
                      F.lit(batch_id).cast("bigint").alias("batch_id"))


def merge_alerts_sql(target: str, source_view: str) -> str:
    upd = ", ".join(f"t.{c} = s.{c}" for c in ALERT_COLUMNS if c not in ("alert_id", "detected_at", "batch_id"))
    cols = ", ".join(ALERT_COLUMNS)
    vals = ", ".join(f"s.{c}" for c in ALERT_COLUMNS)
    return (f"MERGE INTO {target} AS t USING {source_view} AS s ON t.alert_id = s.alert_id "
            f"WHEN MATCHED THEN UPDATE SET {upd} WHEN NOT MATCHED THEN INSERT ({cols}) VALUES ({vals})")


def upsert_pg_sql(schema: str) -> str:
    cols = ", ".join(f'"{c}"' for c in ALERT_COLUMNS)
    ph = ", ".join("%s::timestamptz" if c in TS_COLUMNS else "%s" for c in ALERT_COLUMNS)
    upd = ", ".join(f'"{c}" = EXCLUDED."{c}"' for c in ALERT_COLUMNS if c != "alert_id")
    return (f'INSERT INTO "{schema}".live_device_alerts ({cols}) VALUES ({ph}) '
            f"ON CONFLICT (alert_id) DO UPDATE SET {upd}")


# ── runtime ──────────────────────────────────────────────────────────────────────────────────────────────────
def make_batch_writer(cfg: dict[str, Any]):
    """The foreachBatch function. ``cfg`` holds only plain values (table names, SQL text, rule spec, Lakebase
    connection parameters incl. a credential minted on the driver)."""

    def write_batch(windows: Any, batch_id: int) -> None:
        import psycopg
        from pyspark.sql import functions as F

        spark = windows.sparkSession
        spark.conf.set("spark.sql.session.timeZone", "UTC")
        if windows.isEmpty():       # no-data batch (watermark / state clean-up only): nothing to alert or report
            return
        alerts = alerts_from_windows(windows, cfg["spec"], batch_id)
        lots = spark.table(cfg["trace"]).select("serial_number", "finished_lot_id")
        alerts = (alerts.join(lots, "serial_number", "left")
                  .select(*[F.col(c) for c in cfg["columns"]]))
        view = f"mdt_alerts_batch_{batch_id}"
        alerts.createOrReplaceTempView(view)
        spark.sql(cfg["merge_sql"].replace("__SOURCE__", view))
        ids = spark.sql(f"SELECT alert_id FROM {view}")
        merged = (spark.table(cfg["alerts"]).join(ids, "alert_id", "left_semi")
                  .select(*[F.date_format(F.col(c), "yyyy-MM-dd'T'HH:mm:ss.SSSSSSxxx").alias(c)
                            if c in cfg["ts_columns"] else F.col(c) for c in cfg["columns"]]))
        rows = [tuple(r) for r in merged.collect()]
        if rows:
            with psycopg.connect(**cfg["pg"]) as conn:
                with conn.cursor() as cur:
                    cur.execute("SET TIME ZONE 'UTC'")
                    cur.executemany(cfg["upsert_sql"], rows)
                conn.commit()
        prog = (windows.agg(F.max("last_event_ts").alias("max_event_ts"))
                .select(F.lit(cfg["query_name"]).alias("query_name"), F.lit(int(batch_id)).cast("bigint").alias("batch_id"),
                        F.lit(None).cast("bigint").alias("input_rows"),
                        F.lit(len(rows)).cast("int").alias("alerts_upserted"), F.col("max_event_ts"),
                        F.current_timestamp().alias("processed_at"))
                .withColumn("latency_sec",
                            F.expr("(unix_micros(processed_at) - unix_micros(max_event_ts)) / 1000000.0")))
        prog.createOrReplaceTempView(f"mdt_progress_batch_{batch_id}")
        spark.sql(f"MERGE INTO {cfg['progress']} AS t USING mdt_progress_batch_{batch_id} AS s "
                  "ON t.query_name = s.query_name AND t.batch_id = s.batch_id "
                  "WHEN MATCHED THEN UPDATE SET t.alerts_upserted = s.alerts_upserted, "
                  "t.max_event_ts = s.max_event_ts, t.processed_at = s.processed_at, t.latency_sec = s.latency_sec "
                  "WHEN NOT MATCHED THEN INSERT *")

    return write_batch


def progress_inputs(progress: Any) -> dict[int, int]:
    """``{batch_id: numInputRows}`` from ``StreamingQuery.recentProgress`` (dicts or progress objects)."""
    out: dict[int, int] = {}
    for p in progress or []:
        # PySpark 4 StreamingQueryProgress is a dict subclass whose computed fields (numInputRows) are attributes
        bid = getattr(p, "batchId", None)
        n = getattr(p, "numInputRows", None)
        if isinstance(p, dict):
            bid = p.get("batchId") if bid is None else bid
            n = p.get("numInputRows") if n is None else n
        if bid is not None:
            out[int(bid)] = int(n or 0)
    return out


RESET_OPERATIONS = ("CREATE TABLE", "REPLACE TABLE", "CREATE OR REPLACE TABLE", "CREATE TABLE AS SELECT",
                    "REPLACE TABLE AS SELECT", "CREATE OR REPLACE TABLE AS SELECT", "TRUNCATE", "RESTORE")


def source_incarnation(spark: Any, fq: str) -> str:
    """``<table id>@<version of the last create / replace / truncate / restore>`` — changes when the source is
    rebuilt (e.g. a pipeline full refresh), which a resumed checkpoint must not mix with its old state."""
    table_id = str(spark.sql(f"DESCRIBE DETAIL {fq}").collect()[0]["id"])
    ops = ", ".join(f"'{o}'" for o in RESET_OPERATIONS)
    hist = spark.sql(f"DESCRIBE HISTORY {fq}").where(f"upper(operation) IN ({ops})")
    row = hist.agg({"version": "max"}).collect()[0][0]
    return f"{table_id}@{int(row) if row is not None else 0}"


def checkpoint_state(path: str, table_id: str) -> str:
    """``ok`` (resume), ``new`` (no checkpoint) or ``stale`` (checkpoint of an older source table incarnation)."""
    marker = os.path.join(path, SOURCE_MARKER)
    if not os.path.isdir(os.path.join(path, "offsets")):
        return "new"
    try:
        with open(marker) as fh:
            return "ok" if fh.read().strip() == table_id else "stale"
    except FileNotFoundError:
        return "stale"


def main(argv: list[str]) -> None:
    import adv_common as C
    from mdt import lakebase as lb
    from synthetic import calibration as K

    a = C.parse_args(argv, __doc__ or "")
    log = C.make_logger("telemetry_alerts_stream")
    spark = C.spark_session()
    w = C.workspace_client()
    contract = C.load_contract(a.root)
    schema = lb.schema_name(a.lakebase_schema)
    alerts_fq = C.ensure_table(spark, a, contract, ALERTS_DATASET)
    progress_fq = C.ensure_table(spark, a, contract, PROGRESS_DATASET)
    source_fq = a.fq("silver", SOURCE_TABLE)
    trace_fq = a.fq("gold", "gold_device_trace")
    spec = rule_spec(K.ALERT_RULES, K.ALARM_CODES)
    ckpt = f"{a.checkpoint_root}/{CHECKPOINT_DIR}"

    table_id = source_incarnation(spark, source_fq)
    state = checkpoint_state(ckpt, table_id)
    before = int(spark.sql(f"SELECT count(*) AS n FROM {alerts_fq}").collect()[0]["n"])
    if state != "ok":
        log(f"checkpoint {ckpt}: {state} → clearing it and rebuilding the alert sinks from the current telemetry")
        shutil.rmtree(ckpt, ignore_errors=True)
        spark.sql(f"DELETE FROM {alerts_fq}")
        spark.sql(f"DELETE FROM {progress_fq}")
        conn = lb.connect(a.lakebase_endpoint, a.lakebase_database, f"{a.app_name}-alerts-stream", w=w)
        try:
            with conn.cursor() as cur:
                cur.execute(f"TRUNCATE {lb.pq(schema)}.live_device_alerts")
            conn.commit()
        finally:
            conn.close()
        before = 0
    os.makedirs(ckpt, exist_ok=True)
    with open(os.path.join(ckpt, SOURCE_MARKER), "w") as fh:
        fh.write(table_id)

    pg = lb.connection_kwargs(a.lakebase_endpoint, a.lakebase_database, f"{a.app_name}-alerts-stream", w=w)
    cfg = {"spec": spec, "trace": trace_fq, "alerts": alerts_fq, "progress": progress_fq, "pg": pg,
           "columns": list(ALERT_COLUMNS), "ts_columns": sorted(TS_COLUMNS), "query_name": QUERY_NAME,
           "merge_sql": merge_alerts_sql(alerts_fq, "__SOURCE__"), "upsert_sql": upsert_pg_sql(schema)}

    from pyspark.sql import functions as F

    stream = (spark.readStream.option("skipChangeCommits", "true").option("maxFilesPerTrigger", 2000)
              .table(source_fq)
              .select("serial_number", "product_code", "event_ts", "battery_v", "temp_c", "alarm_codes",
                      "country_code")
              .withWatermark("event_ts", K.ALERT_WATERMARK)
              .groupBy(F.col("serial_number"), F.window("event_ts", "1 day"))
              .agg(*window_aggregates(spec)))
    t0 = time.time()
    query = (stream.writeStream.queryName(QUERY_NAME).outputMode("update")
             .option("checkpointLocation", ckpt)
             .foreachBatch(make_batch_writer(cfg))
             .trigger(availableNow=True).start())
    query.awaitTermination()
    if query.exception() is not None:
        raise C.TaskError(f"streaming query failed: {query.exception()}")
    inputs = progress_inputs(query.recentProgress)
    if inputs:
        vals = ", ".join(f"({b}, {n})" for b, n in sorted(inputs.items()))
        spark.sql(f"MERGE INTO {progress_fq} AS t USING (SELECT * FROM VALUES {vals} AS v(batch_id, input_rows)) AS s "
                  f"ON t.query_name = {C.lit(QUERY_NAME)} AND t.batch_id = s.batch_id "
                  f"WHEN MATCHED THEN UPDATE SET t.input_rows = s.input_rows")
    after = int(spark.sql(f"SELECT count(*) AS n FROM {alerts_fq}").collect()[0]["n"])
    by_rule = spark.sql(f"SELECT rule_code, severity, count(*) AS n FROM {alerts_fq} GROUP BY 1, 2 ORDER BY 1").collect()
    last = spark.sql(f"SELECT batch_id, input_rows, alerts_upserted, max_event_ts, latency_sec FROM {progress_fq} "
                     f"ORDER BY batch_id DESC LIMIT 3").collect()
    conn = lb.connect(a.lakebase_endpoint, a.lakebase_database, f"{a.app_name}-alerts-stream", w=w)
    try:
        live = lb.count_rows(conn, schema, "live_device_alerts")
    finally:
        conn.close()
    log(f"{len(inputs)} micro-batches, {sum(inputs.values()):,} telemetry rows in {time.time() - t0:.0f} s; "
        f"alerts {before:,} → {after:,} (Delta) · {live:,} in Lakebase {schema}.live_device_alerts")
    for r in by_rule:
        print(f"  {r['rule_code']:<22} {r['severity']:<7} {r['n']:>8,}", flush=True)
    for r in last:
        print(f"  batch {r['batch_id']}: {r['input_rows']} rows, {r['alerts_upserted']} alerts upserted, "
              f"max_event_ts {r['max_event_ts']}, latency {r['latency_sec']} s", flush=True)
    if live != after:
        raise C.TaskError(f"Lakebase live_device_alerts has {live} rows, Delta device_health_alerts {after}")


if __name__ == "__main__":
    main(sys.argv[1:])
