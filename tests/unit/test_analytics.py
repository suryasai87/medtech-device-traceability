"""genealogy · spc · signals · features (pure PySpark, local)."""
from __future__ import annotations

import datetime as dt

import numpy as np
import pytest

from mdt import features, genealogy, signals, spc
from synthetic import calibration as cal
from synthetic import stories

D = dt.timedelta


def test_closure_depth_path_and_self_rows(spark):
    edges = spark.createDataFrame([("BP1", "CL1"), ("FL1", "BP1"), ("FL1", "PCB1"), ("PCB1", "MC1"), ("BP1", "BMS1"),
                                   ("BMS1", "MC1"), ("FL2", "BP1")], "assembly_lot_id string, component_lot_id string")
    lots = spark.createDataFrame([(x, f"M-{x}", t, s, p) for x, t, s, p in [
        ("CL1", "ROH", "SUP-A", None), ("MC1", "ROH", "SUP-B", None), ("BP1", "HALB", None, None),
        ("BMS1", "HALB", None, None), ("PCB1", "HALB", None, None), ("FL1", "FERT", None, "IP400"),
        ("FL2", "FERT", None, "VT3")]], "lot_id string, material_id string, material_type string, "
                                        "supplier_id string, product_code string")
    rows = {(r["upstream_lot_id"], r["downstream_lot_id"]): r for r in genealogy.closure(edges, lots).collect()}
    assert rows[("CL1", "FL1")]["depth"] == 2 and rows[("CL1", "FL1")]["path"] == "CL1>BP1>FL1"
    assert rows[("MC1", "FL1")]["depth"] == 2            # diamond: via PCB1 (2) beats via BMS1>BP1 (3)
    assert rows[("MC1", "FL2")]["depth"] == 3 and rows[("MC1", "FL2")]["path"] == "MC1>BMS1>BP1>FL2"
    assert all(rows[(x, x)]["depth"] == 0 for x in ("CL1", "BP1", "FL1", "FL2", "MC1", "BMS1", "PCB1"))
    assert rows[("CL1", "FL2")]["downstream_product_code"] == "VT3"
    assert rows[("CL1", "FL2")]["upstream_supplier_id"] == "SUP-A"
    assert len(rows) == len(set(rows))
    deep = spark.createDataFrame([(f"L{i + 1}", f"L{i}") for i in range(8)], "assembly_lot_id string, component_lot_id string")
    dl = spark.createDataFrame([(f"L{i}", "M", "HALB", None, None) for i in range(9)],
                               "lot_id string, material_id string, material_type string, supplier_id string, product_code string")
    got = genealogy.closure(deep, dl)
    assert got.agg({"depth": "max"}).first()[0] == genealogy.MAX_DEPTH


def _series(spark, means, start=dt.date(2025, 1, 6)):
    rows = []
    for k, m in enumerate(means):
        d = start + D(days=k)
        for j in range(4):
            rows.append(("P", "L", "PP20", "SEAL", "seal_temp_c", "C", float(m), 170.0, 190.0,
                         dt.datetime(d.year, d.month, d.day, 8 + j)))
    return spark.createDataFrame(rows, "plant_id string, line_id string, product_code string, step string, "
                                       "parameter string, uom string, value double, lsl double, usl double, "
                                       "sample_ts timestamp")


def test_spc_rules_agree_with_numpy_twin(spark):
    rng = np.random.default_rng(3)
    means = 182 + rng.normal(0, 0.4, 160)
    means[120:] += np.linspace(0, 3, 40)
    pts = sorted(spc.spc_points(_series(spark, means)).collect(), key=lambda r: r["sample_date"])
    base = means[:90]
    twin = stories.we_violations(means, float(np.mean(base)), float(np.std(base, ddof=1)))
    assert [bool(r["rule_any"]) for r in pts] == list(twin)
    first = next(r["sample_date"] for r in pts if r["rule_any"])
    assert all(r["first_violation_date"] == first for r in pts)
    assert abs(pts[0]["center_line"] - float(np.mean(base))) < 1e-9
    assert pts[0]["ucl"] > pts[0]["center_line"] > pts[0]["lcl"]


def test_spc_rule2_and_rule3_patterns(spark):
    flat = [182.0 + (-0.3 if k % 2 else 0.3) for k in range(90)]  # ends below the center line
    run9 = flat + [182.2] * 9                                  # 9 above the center line (inside 3 sigma)
    pts = sorted(spc.spc_points(_series(spark, run9)).collect(), key=lambda r: r["sample_date"])
    assert pts[-1]["rule_2"] and not pts[-2]["rule_2"] and not any(r["rule_1"] for r in pts)
    trend = flat + [181.7, 181.8, 181.9, 182.0, 182.1, 182.2]  # 6 steadily increasing points
    pts = sorted(spc.spc_points(_series(spark, trend)).collect(), key=lambda r: r["sample_date"])
    assert pts[-1]["rule_3"] and not pts[-2]["rule_3"]


def _complaints(spark, rows):
    return spark.createDataFrame(rows, "received_date date, product_code string, failure_mode_code string, "
                                       "lot_id string, firmware_version string")


def test_signals_lot_vs_firmware_classification(spark):
    devices = spark.createDataFrame([("A", dt.date(2024, 12, 1), None)] * 3000 + [("B", dt.date(2024, 12, 1), None)] * 3000,
                                    "product_code string, in_service_date date, out_of_service_date date")
    rows = []
    rng = np.random.default_rng(1)
    d0 = dt.date(2025, 1, 6)
    for w in range(80):                                        # quiet baseline: ~0.2 per week per series
        wk = d0 + D(weeks=w)
        if rng.random() < 0.2:
            rows.append((wk, "A", "M1", f"LA{w % 30}", "1.0"))
        if rng.random() < 0.2:
            rows.append((wk, "B", "M2", f"LQ{w}", "1.0"))
    burst = d0 + D(weeks=70)
    for w in range(6):
        for k in range(12):                                   # A: concentrated in 2 lots
            rows.append((burst + D(weeks=w, days=k % 5), "A", "M1", ["LX", "LY"][k % 2], "1.0"))
        for k in range(20):                                   # B: one complaint per lot, all on firmware 2.0
            rows.append((burst + D(weeks=w, days=k % 5), "B", "M2", f"LB{w}-{k}", "2.0"))
    out = signals.complaint_signals(spark, _complaints(spark, rows), devices, "2026-12-08")
    sig = {(r["product_code"], r["week_start"]): r for r in out.where("signal").collect()}
    a = [r for (p, _w), r in sig.items() if p == "A"]
    b = [r for (p, _w), r in sig.items() if p == "B"]
    assert a and b
    assert all(r["classification"] == "LOT_RELATED" for r in a)
    assert all(r["classification"] == "FIRMWARE_RELATED" and r["top_firmware"] == "2.0" for r in b)
    first_a = min(r["week_start"] for r in a)
    assert first_a >= burst and all(r["first_signal_week"] == first_a for r in a)
    quiet = out.where(f"week_start < '{burst.isoformat()}' AND signal").count()
    assert quiet == 0
    assert out.where("classification = 'NONE' AND signal").count() == 0


def test_features_columns_match_contract(contract):
    ds = next(d for d in contract["datasets"] if d["name"] == "device_features_weekly")
    names = [c["name"] for c in ds["columns"]]
    assert names == features.KEY_COLUMNS + features.FEATURE_COLUMNS


def _health(spark, serial, days, v=11.9):
    rows = []
    for d in days:
        rows.append((serial, d, "IP400", "4.2.1", 4, v, v, 80.0, 31.0, 180.0, 30.0, None, 240.0, None, 0, 0, 0, 0, "OK"))
    return spark.createDataFrame(rows, "serial_number string, day date, product_code string, firmware_version string, "
                                       "readings int, battery_v_min double, battery_v_avg double, battery_soc_min double, "
                                       "temp_c_max double, motor_current_ma_avg double, pressure_kpa_max double, "
                                       "lead_impedance_kohm_avg double, runtime_on_battery_min_avg double, "
                                       "cell_imbalance_mv_max double, alarm_count int, bat_alarm_count int, "
                                       "lead_off_alarm_count int, occlusion_alarm_count int, health_status string")


def test_weekly_features_no_leakage_and_label(spark):
    days = [dt.date(2026, 8, 10) + D(days=k) for k in range(60)]
    h1 = _health(spark, "S1", days)
    # same history, plus a dramatic change AFTER the 2026-08-30 week end: features of that week must not move
    late = [d for d in days if d > dt.date(2026, 8, 30)]
    h2 = _health(spark, "S1", [d for d in days if d <= dt.date(2026, 8, 30)]).unionByName(_health(spark, "S1", late, v=9.0))
    dev = spark.createDataFrame([("S1", "IP400", "FL1", "US", dt.date(2026, 3, 1), dt.date(2026, 6, 1))],
                                "serial_number string, product_code string, finished_lot_id string, country_code string, "
                                "mfg_date date, install_date date")
    ncr = spark.createDataFrame([("FL1", dt.date(2026, 8, 20), "FINAL_TEST"), ("FL1", dt.date(2026, 9, 20), "FINAL_TEST")],
                                "lot_id string, opened_date date, detected_step string")
    cmp = spark.createDataFrame([("S1", "FL1", dt.date(2026, 9, 25), dt.date(2026, 9, 24), "BATT-SHUTDOWN")],
                                "serial_number string, lot_id string, received_date date, event_date date, "
                                "failure_mode_code string")
    clo = spark.createDataFrame([("CL1", "FL1", "ROH", 2)], "upstream_lot_id string, downstream_lot_id string, "
                                                           "upstream_material_type string, depth int")
    lots = spark.createDataFrame([("CL1", "PASS")], "lot_id string, coa_status string")
    f1 = {r["week_end"]: r for r in features.weekly_features(h1, dev, ncr, cmp, clo, lots).collect()}
    f2 = {r["week_end"]: r for r in features.weekly_features(h2, dev, ncr, cmp, clo, lots).collect()}
    we = dt.date(2026, 8, 30)
    for c in features.FEATURE_COLUMNS:
        assert f1[we][c] == pytest.approx(f2[we][c], rel=1e-12, abs=1e-12), c
    assert f1[we]["lot_ncr_count"] == 1 and f1[we]["failed_next_30d"] == 1
    assert f1[dt.date(2026, 8, 16)]["failed_next_30d"] == 0           # failure 39 days later
    assert max(f1) < dt.date(2026, 9, 24)                             # no rows on or after the failure date
    assert abs(f1[we]["battery_v_slope_28d"]) < 1e-9 and f1[we]["readings_7d"] == 28


def test_health_status_rules(spark):
    from pyspark.sql import functions as F

    rows = [("IP400", 10.5, 0, 30.0, 0, 0, 0), ("IP400", 11.2, 0, 30.0, 0, 0, 0), ("IP400", 11.9, 0, 30.0, 0, 0, 0),
            ("CM7", 3.8, 0, 33.0, 0, 5, 5), ("PP20", 3.8, 0, 43.0, 0, 0, 1)]
    df = spark.createDataFrame(rows, "product_code string, battery_v_min double, bat_alarm_count int, temp_c_max double, "
                                     "occlusion_alarm_count int, lead_off_alarm_count int, alarm_count int")
    got = [r["s"] for r in df.select(features.health_status_col().alias("s")).collect()]
    assert got == ["ALERT", "WATCH", "OK", "ALERT", "ALERT"]
    assert F is not None and cal.HEALTH["battery_alert_v"]["IP400"] == 10.8
