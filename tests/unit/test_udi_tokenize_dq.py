"""udi · tokenize · dq · jobargs."""
from __future__ import annotations

import datetime as dt
import re

import pytest

from mdt import dq, jobargs, tokenize, udi


def test_gtin_check_digit_known_examples():
    assert udi.gtin_check_digit("0001234560001") == 2          # GS1 example GTIN-14 00012345600012
    assert udi.gtin_valid("00012345600012")
    assert not udi.gtin_valid("00012345600013")
    assert not udi.gtin_valid("0001234560001")                  # 13 digits
    assert udi.gtin14("0290101000000")[-1] == str(udi.gtin_check_digit("0290101000000"))


def test_spark_gtin_matches_python(spark):
    import random

    random.seed(7)
    vals = [udi.gtin14("".join(random.choice("0123456789") for _ in range(13))) for _ in range(150)]
    vals += [v[:13] + str((int(v[13]) + 3) % 10) for v in vals[:50]] + ["ABC", "", None, "1234567890123"]
    df = spark.createDataFrame([(v,) for v in vals], "g string")
    got = {r["g"]: r["ok"] for r in df.select("g", udi.spark_gtin_valid(df.g).alias("ok")).collect()}
    for v in vals:
        if v is None:
            continue
        assert bool(got[v]) == udi.gtin_valid(v), v


def test_parse_udi_round_trip(spark):
    pi = udi.production_identifier(dt.date(2026, 2, 4), dt.date(2036, 2, 4), "FL-IP400-26-0141", "IP426004321")
    full = "(01)02901010000005" + pi
    p = udi.parse_udi(full)
    assert p == {"01": "02901010000005", "11": "260204", "17": "360204", "10": "FL-IP400-26-0141", "21": "IP426004321"}
    assert udi.yymmdd(p["11"]) == dt.date(2026, 2, 4)
    df = spark.createDataFrame([(pi,)], "pi string")
    r = df.select(udi.spark_ai(df.pi, "10").alias("lot"), udi.spark_ai(df.pi, "21").alias("ser"),
                  udi.spark_yymmdd(udi.spark_ai(df.pi, "17")).alias("exp")).first()
    assert (r["lot"], r["ser"], r["exp"]) == ("FL-IP400-26-0141", "IP426004321", dt.date(2036, 2, 4))


def test_keyed_token_matches_spark_sha2(spark):
    key = "unit-test-key"
    df = spark.createDataFrame([("MRN12345678",), (None,)], "mrn string")
    rows = df.select(tokenize.token_col("mrn", f"'{key}'").alias("t")).collect()
    assert rows[0]["t"] == tokenize.keyed_sha256("MRN12345678", key)
    assert rows[1]["t"] is None
    assert tokenize.keyed_sha256("MRN12345678", key) != tokenize.keyed_sha256("MRN12345678", "other-key")
    assert tokenize.key_sql("medtech-device-traceability") == "secret('medtech-device-traceability', 'pii-token-key')"


def test_redaction_and_age_band(spark):
    from pyspark.sql import functions as F

    texts = ["Device shut down. Reported by Maria Garcia, phone +1 612 555 0142.",
             "Contact anna.smith@hospital.example for the returned device.",
             "Patient MRN 12345678 was monitored, no further impact.", "Display went blank during set-up."]
    df = spark.createDataFrame([(t,) for t in texts], "d string")
    out = [r["r"] for r in df.select(tokenize.redact_col(F.col("d")).alias("r")).collect()]
    assert "Maria Garcia" not in out[0] and "[NAME]" in out[0] and "555" not in out[0]
    assert "@" not in out[1] and "[EMAIL]" in out[1]
    assert "12345678" not in out[2] and "MRN [REDACTED]" in out[2]
    assert out[3] == texts[3]
    b = spark.createDataFrame([(1990,), (1970,), (1940,), (None,)], "y int")
    bands = [r["b"] for r in b.select(F.expr(tokenize.age_band_sql("y", 2026)).alias("b")).collect()]
    assert bands == ["<50", "50-59", "80+", None]


def test_quarantine_rows_one_row_per_failed_rule(spark):
    rules = dq.quarantine_rules("silver_device_telemetry")
    assert set(rules) == {"telemetry_serial_registered", "telemetry_event_time_parsed",
                          "telemetry_event_time_not_future", "telemetry_battery_v_range"}
    df = spark.createDataFrame(
        [("a", True, dt.datetime(2026, 9, 1), 11.9, "f1"), ("b", False, dt.datetime(2026, 9, 1), 11.9, "f1"),
         ("c", True, dt.datetime(2036, 2, 7), 11.9, "f2"), ("d", True, dt.datetime(2026, 9, 1), -1.0, "f2"),
         ("e", False, None, 65.5, "f3")],
        "message_id string, registered boolean, event_ts timestamp, battery_v double, _ingest_file string")
    q = dq.quarantine_rows(df, rules, "bronze_iot_telemetry").collect()
    got = sorted((r["rule_name"], r["_ingest_file"]) for r in q)
    assert got == sorted([("telemetry_serial_registered", "f1"), ("telemetry_event_time_not_future", "f2"),
                          ("telemetry_battery_v_range", "f2"), ("telemetry_serial_registered", "f3"),
                          ("telemetry_event_time_parsed", "f3"), ("telemetry_battery_v_range", "f3")])
    assert all(r["source_table"] == "bronze_iot_telemetry" and r["record_json"].startswith("{") for r in q)


def test_rules_are_null_safe_and_named():
    for entity, rules in dq.RULES.items():
        for name, (_sql, action) in rules.items():
            assert action in ("drop", "flag", "warn")
            assert name.split("_")[0] in entity, (entity, name)
    assert dq.null_safe("x > 1") == "coalesce((x > 1), false)"
    assert dq.source_system("bronze_sf_contact") == "SALESFORCE"
    assert dq.source_system("bronze_iot_telemetry") == "IOT"


def test_split_sql_respects_quotes_and_comments():
    text = "-- c1; not a split\nSELECT 'a;b' AS x;\nCREATE FUNCTION f() RETURNS STRING RETURN 'it''s; ok';\n\n"
    parts = dq.split_sql(text)
    assert parts == ["SELECT 'a;b' AS x", "CREATE FUNCTION f() RETURNS STRING RETURN 'it''s; ok'"]


def test_bootstrap_sql_parses_into_statements():
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    stmts = dq.split_sql((root / "src/sql/governance/bootstrap.sql").read_text())
    assert len(stmts) == 7
    names = " ".join(stmts)
    for fn in ("fn_region_filter", "fn_mask_email", "fn_mask_phone", "fn_mask_name", "fn_pii_vault_filter"):
        assert fn in names
    assert not re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+\.[A-Za-z]{2,}", names)   # never a hard-coded e-mail


def test_jobargs_parse_adds_src_to_path(tmp_path):
    import sys

    a = jobargs.parse(["--root", str(tmp_path), "--catalog", "c", "--schema-prefix", "mdt_", "--datasets",
                       "a, b", "--unknown", "x"])
    assert a.schema("gold") == "mdt_gold" and a.fq("gold", "t") == "`c`.`mdt_gold`.`t`"
    assert a.datasets == ("a", "b") and a.landing == "/Volumes/c/mdt_bronze/landing"
    assert a.physical_schema("mdt_silver") == "mdt_silver"
    assert str(tmp_path / "src") in sys.path
    with pytest.raises(SystemExit):
        jobargs.parse(["--catalog", "c"])
