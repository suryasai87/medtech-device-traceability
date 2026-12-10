"""Offline tests: telemetry alert rules (calibration-driven) on local PySpark — batch and Structured Streaming."""
from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
for p in (ROOT / "src", ROOT / "src" / "jobs"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from synthetic import calibration as K  # noqa: E402
import telemetry_alerts_stream as S  # noqa: E402

SPEC = S.rule_spec(K.ALERT_RULES, K.ALARM_CODES)
SCHEMA = ("serial_number STRING, product_code STRING, event_ts TIMESTAMP, battery_v DOUBLE, temp_c DOUBLE, "
          "alarm_codes ARRAY<STRING>, country_code STRING")
T0 = dt.datetime(2026, 12, 1, tzinfo=dt.timezone.utc)


@pytest.fixture(scope="module")
def spark():
    import os

    pytest.importorskip("pyspark")
    from pyspark.sql import SparkSession

    os.environ.setdefault("PYSPARK_PYTHON", sys.executable)
    s = (SparkSession.builder.master("local[2]").appName("test-adv-stream")
         .config("spark.sql.session.timeZone", "UTC").config("spark.sql.shuffle.partitions", "2")
         .config("spark.ui.enabled", "false").getOrCreate())
    yield s


def readings():
    h = dt.timedelta(hours=6)
    rows = []
    # IP400 sagging below 10.8 V twice on day 1, with two E-BAT-201 alarms (BATTERY family)
    rows += [("SN-IP-1", "IP400", T0 + i * h, v, 31.0, a, "DE") for i, (v, a) in
             enumerate([(11.9, []), (10.7, ["E-BAT-201"]), (10.6, ["E-BAT-201"]), (11.0, [])])]
    # PP20 at 3.8 V is healthy (product-specific threshold well below), one over-temperature reading
    rows += [("SN-PP-1", "PP20", T0 + i * h, 3.8, t, [], "IE") for i, t in enumerate([33.0, 43.5, 33.1, 33.0])]
    # CM7 lead-off burst (3 alarms) on day 1 only
    rows += [("SN-CM-1", "CM7", T0 + i * h, 3.8, 33.0, ["E-LEAD-OFF"] if i < 3 else [], "US") for i in range(4)]
    # IP400 occlusion alarms: 2 on day 1 (below the threshold of 3)
    rows += [("SN-IP-2", "IP400", T0 + i * h, 11.9, 31.0, ["E-OCC-110"] if i < 2 else [], "US") for i in range(4)]
    return rows


def test_rule_spec_from_calibration():
    assert set(SPEC["rules"]) == {"BATTERY_SAG", "BATTERY_ALARM_BURST", "LEAD_OFF_BURST", "OVER_TEMP",
                                  "OCCLUSION_BURST"}
    assert SPEC["battery_v"] == {p: float(v) for p, v in K.ALERT_RULES["BATTERY_SAG"]["products"].items()}
    assert SPEC["temp_c"] == float(K.ALERT_RULES["OVER_TEMP"]["threshold"])
    assert SPEC["rules"]["BATTERY_ALARM_BURST"]["codes"] == ["E-BAT-201", "E-BAT-205"]
    assert SPEC["rules"]["OCCLUSION_BURST"]["codes"] == ["E-AIR-120", "E-OCC-110"]
    with pytest.raises(ValueError):
        S.rule_spec({"X": {"metric": "battery_v_min", "products": {}, "op": "<", "window": "7 days",
                           "severity": "HIGH"}}, K.ALARM_CODES)


def test_window_rules_batch(spark):
    from pyspark.sql import functions as F

    df = spark.createDataFrame(readings(), SCHEMA)
    win = df.groupBy("serial_number", F.window("event_ts", "1 day")).agg(*S.window_aggregates(SPEC))
    alerts = S.alerts_from_windows(win, SPEC, 7).collect()
    got = {(r["serial_number"], r["rule_code"]): r for r in alerts}
    assert set(got) == {("SN-IP-1", "BATTERY_SAG"), ("SN-IP-1", "BATTERY_ALARM_BURST"),
                        ("SN-PP-1", "OVER_TEMP"), ("SN-CM-1", "LEAD_OFF_BURST")}
    sag = got[("SN-IP-1", "BATTERY_SAG")]
    assert sag["metric_value"] == pytest.approx(10.6) and sag["threshold"] == pytest.approx(SPEC["battery_v"]["IP400"])
    assert sag["event_count"] == 2 and sag["severity"] == "HIGH" and sag["batch_id"] == 7
    # collected naive timestamps are local wall-clock in classic PySpark: compare instants
    assert sag["first_event_ts"].timestamp() == (T0 + dt.timedelta(hours=6)).timestamp()
    assert got[("SN-PP-1", "OVER_TEMP")]["metric_value"] == pytest.approx(43.5)
    assert got[("SN-CM-1", "LEAD_OFF_BURST")]["event_count"] == 3
    assert len({r["alert_id"] for r in alerts}) == len(alerts)
    # the Spark expressions agree with the pure reference evaluator, window by window
    for w in win.collect():
        ref = {(w["serial_number"], a["rule_code"]) for a in S.evaluate_window(w.asDict(), SPEC)}
        spark_rules = {k for k in got if k[0] == w["serial_number"]}
        assert ref == spark_rules


def test_alert_id_is_deterministic(spark):
    from pyspark.sql import functions as F

    df = spark.createDataFrame(readings(), SCHEMA)
    win = df.groupBy("serial_number", F.window("event_ts", "1 day")).agg(*S.window_aggregates(SPEC))
    a1 = {r["alert_id"] for r in S.alerts_from_windows(win, SPEC, 1).collect()}
    a2 = {r["alert_id"] for r in S.alerts_from_windows(win, SPEC, 2).collect()}
    assert a1 == a2
    import hashlib

    expected = hashlib.sha256(b"SN-IP-1|BATTERY_SAG|2026-12-01T00:00:00Z").hexdigest()
    assert expected in a1


def test_streaming_available_now_updates_windows_idempotently(spark, tmp_path):
    from pyspark.sql import functions as F

    src, ckpt = tmp_path / "src", tmp_path / "ckpt"
    rows = readings()
    first = [r for r in rows if not (r[0] == "SN-IP-2" and r[2] >= T0 + dt.timedelta(hours=6))]
    spark.createDataFrame(first, SCHEMA).write.mode("append").parquet(str(src))
    got: dict[str, dict] = {}

    def sink(batch, batch_id):
        for r in S.alerts_from_windows(batch, SPEC, batch_id).collect():
            got[r["alert_id"]] = r.asDict()

    def run():
        q = (spark.readStream.schema(SCHEMA).parquet(str(src))
             .withWatermark("event_ts", K.ALERT_WATERMARK)
             .groupBy(F.col("serial_number"), F.window("event_ts", "1 day")).agg(*S.window_aggregates(SPEC))
             .writeStream.outputMode("update").option("checkpointLocation", str(ckpt))
             .foreachBatch(sink).trigger(availableNow=True).start())
        q.awaitTermination()
        return q

    q1 = run()
    assert {(a["serial_number"], a["rule_code"]) for a in got.values()} == {
        ("SN-IP-1", "BATTERY_SAG"), ("SN-IP-1", "BATTERY_ALARM_BURST"), ("SN-PP-1", "OVER_TEMP"),
        ("SN-CM-1", "LEAD_OFF_BURST")}
    assert S.progress_inputs(q1.recentProgress)
    # a later file adds a third occlusion alarm to SN-IP-2's open day-1 window → the window updates and fires
    late = [r for r in rows if r not in first] + [
        ("SN-IP-2", "IP400", T0 + dt.timedelta(hours=7), 11.9, 31.0, ["E-AIR-120"], "US")]
    spark.createDataFrame(late, SCHEMA).write.mode("append").parquet(str(src))
    before = set(got)
    run()
    new = set(got) - before
    assert [(got[i]["serial_number"], got[i]["rule_code"], got[i]["event_count"]) for i in new] == [
        ("SN-IP-2", "OCCLUSION_BURST", 3)]


def test_progress_inputs_shapes():
    class P(dict):
        batchId, numInputRows = 3, 42

    assert S.progress_inputs([{"batchId": 1, "numInputRows": 10}, P(batchId=3), None]) == {1: 10, 3: 42}


def test_sql_rendering():
    m = S.merge_alerts_sql("`c`.`g`.`device_health_alerts`", "src")
    assert "ON t.alert_id = s.alert_id" in m and "t.detected_at" not in m.split("WHEN NOT MATCHED")[0]
    u = S.upsert_pg_sql("mdt_ops")
    assert u.count("%s") == len(S.ALERT_COLUMNS) and "ON CONFLICT (alert_id) DO UPDATE" in u
    assert "%s::timestamptz" in u


def test_checkpoint_state(tmp_path):
    assert S.checkpoint_state(str(tmp_path / "none"), "abc") == "new"
    (tmp_path / "offsets").mkdir()
    assert S.checkpoint_state(str(tmp_path), "abc") == "stale"
    (tmp_path / S.SOURCE_MARKER).write_text("abc")
    assert S.checkpoint_state(str(tmp_path), "abc") == "ok"
    assert S.checkpoint_state(str(tmp_path), "other") == "stale"
