"""Offline tests: src/mdt/lakebase.py helpers, src/sql/lakebase_schema.sql, load_lakebase / grant_app rendering."""
from __future__ import annotations

import datetime as dt
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
for p in (ROOT / "src", ROOT / "src" / "jobs"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from mdt import lakebase as lb  # noqa: E402
import grant_app  # noqa: E402
import load_lakebase as L  # noqa: E402

CONTRACT = json.loads((ROOT / "app" / "mdt" / "data" / "contract.json").read_text())
DDL = (ROOT / "src" / "sql" / "lakebase_schema.sql").read_text()


def test_pg_type_mapping_is_faithful():
    assert lb.pg_type("STRING") == "text"
    assert lb.pg_type("INT") == "integer"
    assert lb.pg_type("BIGINT") == "bigint"
    assert lb.pg_type("DOUBLE") == "double precision"
    assert lb.pg_type("DATE") == "date"
    assert lb.pg_type("TIMESTAMP") == "timestamptz"
    assert lb.pg_type("BOOLEAN") == "boolean"
    assert lb.pg_type("decimal(18, 2)") == "numeric(18,2)"
    assert lb.pg_type("ARRAY<STRING>") == "jsonb"
    with pytest.raises(ValueError):
        lb.pg_type("INTERVAL")


def test_every_contract_type_maps():
    for ds in CONTRACT["datasets"]:
        for c in ds["columns"]:
            lb.pg_type(c["type"])


def test_quoting_rejects_percent_and_quotes():
    assert lb.pq("serving_device_trace") == '"serving_device_trace"'
    for bad in ('a"b', "rate (%)", "", "x" * 64):
        with pytest.raises(ValueError):
            lb.pq(bad)
    assert lb.plit("it's") == "'it''s'"
    assert lb.schema_name("mdt_ops") == "mdt_ops"
    with pytest.raises(ValueError):
        lb.schema_name("mdt-ops; drop")


def test_endpoint_branch_and_role_id():
    ep = "projects/medtech-device-traceability/branches/production/endpoints/primary"
    assert lb.branch_of(ep) == "projects/medtech-device-traceability/branches/production"
    with pytest.raises(ValueError):
        lb.branch_of("projects/medtech-device-traceability/branches/production")
    assert lb.role_id_for("medtech-device-traceability") == "sp-medtech-device-traceability"
    assert re.match(r"^[a-z]([a-z0-9-]{0,61}[a-z0-9])?$", lb.role_id_for("X_" * 50))


def test_copy_value_conversion():
    assert lb.to_copy_value(float("nan")) is None
    naive = dt.datetime(2026, 12, 8, 6, 0)
    assert lb.to_copy_value(naive).tzinfo == dt.timezone.utc
    assert lb.to_copy_value(dt.date(2026, 1, 1)) == dt.date(2026, 1, 1)
    assert lb.to_copy_value(True) is True


def test_error_classification():
    assert lb.classify_error(Exception('password authentication failed for user "x"')) == "auth"
    assert lb.classify_error(Exception("connection refused")) == "transient"
    assert lb.classify_error(Exception("server closed the connection unexpectedly")) == "transient"
    assert lb.classify_error(Exception("syntax error")) == "other"


def test_render_and_split_sql():
    with pytest.raises(ValueError):
        lb.render_sql("SELECT ${missing}", {})
    stmts = lb.split_sql(lb.render_sql(DDL, {"schema": "mdt_ops"}))
    assert all("${" not in s for s in stmts)
    assert lb.split_sql("SELECT 'a;b'; -- c;\nSELECT 2;") == ["SELECT 'a;b'", "SELECT 2"]


def test_lakebase_schema_ddl_matches_contract_section_8():
    sql = lb.render_sql(DDL, {"schema": "mdt_ops"})
    for t in ("live_device_alerts", "alert_triage", "recall_investigation", "recall_investigation_device",
              "recall_signature", "gdpr_request", "app_admin", "audit_log"):
        assert f'CREATE TABLE IF NOT EXISTS "mdt_ops".{t} (' in sql, t
    stmts = " ".join(lb.split_sql(sql)).upper()
    assert "DROP " not in stmts and "TRUNCATE" not in stmts and "DELETE " not in stmts
    assert re.search(r"CREATE UNIQUE INDEX IF NOT EXISTS \w+\s+ON \"mdt_ops\".recall_signature \(investigation_id\) "
                     r"WHERE meaning = 'APPROVED'", sql)
    assert re.search(r"ON \"mdt_ops\".gdpr_request \(subject_id\) WHERE status IN \('REQUESTED', 'APPLYING'\)", sql)
    assert "decision  text CHECK (decision IN ('ACKNOWLEDGE', 'ESCALATE_COMPLAINT', 'DISMISS_FALSE_POSITIVE'))" in sql
    assert "alert_triage_alert_at_idx ON \"mdt_ops\".alert_triage (alert_id, at DESC)" in sql
    # live_device_alerts carries exactly the contract columns of device_health_alerts
    alerts = next(d for d in CONTRACT["datasets"] if d["name"] == "health_alerts")
    block = sql.split('CREATE TABLE IF NOT EXISTS "mdt_ops".live_device_alerts (')[1].split(");")[0]
    cols = [ln.strip().split()[0] for ln in block.strip().splitlines() if ln.strip()]
    assert cols == [c["name"] for c in alerts["columns"]]
    for c in alerts["columns"]:
        assert re.search(rf"\b{c['name']}\s+{re.escape(lb.pg_type(c['type']))}\b", block), c["name"]


def test_select_sql_types_and_serve_filter():
    ds = next(d for d in CONTRACT["datasets"] if d["name"] == "device_health_daily")
    sql = L.select_sql("`c`.`mdt_gold`.`gold_device_health_daily`", ds)
    assert "WHERE day >= date_sub(DATE'2026-12-08', 30)" in sql
    assert "CAST(CAST(`day` AS DATE) AS STRING) AS `day`" in sql
    trace = next(d for d in CONTRACT["datasets"] if d["name"] == "device_trace")
    sql = L.select_sql("t", trace)
    assert "date_format(CAST(`last_telemetry_ts` AS TIMESTAMP)" in sql and "ss.SSSSSSxxx" in sql
    assert "CAST(`udi_valid` AS BOOLEAN)" in sql
    assert "WHERE" not in sql


def test_staging_swap_names_fit_postgres_limits():
    for ds in [d for d in CONTRACT["datasets"] if d.get("serve_lakebase")]:
        stmts = L.staging_ddl("mdt_ops", ds) + L.index_ddl("mdt_ops", ds) + L.swap_sql("mdt_ops", ds, None)
        for name in re.findall(r'"([^"]+)"', " ".join(stmts)):
            assert len(name) <= 63, name
        assert any(f'RENAME TO "serving_{ds["name"]}"' in s for s in stmts)
        if ds.get("primary_key"):
            assert any("PRIMARY KEY" in s for s in stmts)
        pk0 = (ds.get("primary_key") or [None])[0]
        assert pk0 not in L.index_columns(ds)


def test_swap_regrants_app_role_and_stale_selection():
    ds = next(d for d in CONTRACT["datasets"] if d["name"] == "device_trace")
    sp = "11111111-2222-3333-4444-555555555555"
    assert f'GRANT SELECT ON "mdt_ops"."serving_device_trace" TO "{sp}"' in L.swap_sql("mdt_ops", ds, sp)
    stale = L.stale_tables(["serving_device_trace", "serving_old", "serving_device_trace__staging",
                            "live_device_alerts", "audit_log"], {"serving_device_trace"})
    assert stale == ["serving_device_trace__staging", "serving_old"]


def test_dataset_selection():
    assert len(L.select_datasets(CONTRACT, ())) == sum(1 for d in CONTRACT["datasets"] if d.get("serve_lakebase"))
    assert [d["name"] for d in L.select_datasets(CONTRACT, ("device_trace", "stream_progress"))] == [
        "device_trace", "stream_progress"]
    with pytest.raises(ValueError):
        L.select_datasets(CONTRACT, ("device_features_weekly",))   # serve_lakebase = false


def test_job_dataset_lists_are_servable():
    for names in (("device_trace", "device_health_daily", "health_alerts", "stream_progress"),
                  ("failure_risk", "model_metrics", "feature_importance", "lead_time")):
        L.select_datasets(CONTRACT, names)


def test_grant_app_statements_least_privilege():
    sp = "11111111-2222-3333-4444-555555555555"
    uc = grant_app.uc_statements("main", "mdt_", sp, True, True)
    assert f"GRANT USE SCHEMA ON SCHEMA `main`.`mdt_bronze` TO `{sp}`" in uc
    assert not any("SELECT" in s and "mdt_bronze" in s for s in uc)
    assert any("EXECUTE ON FUNCTION `main`.`mdt_gold`.`device_failure_model`" in s for s in uc)
    assert any("EXECUTE ON SCHEMA `main`.`mdt_gov`" in s for s in uc)
    with pytest.raises(ValueError):
        grant_app.uc_statements("c", "mdt_", "users", False, False)
    present = {"live_device_alerts", "alert_triage", "recall_investigation", "recall_investigation_device",
               "recall_signature", "gdpr_request", "app_admin", "audit_log", "serving_device_trace"}
    pg = grant_app.pg_statements("mdt_ops", sp, ["serving_device_trace"], present)
    assert f'GRANT SELECT ON "mdt_ops"."serving_device_trace" TO "{sp}"' in pg
    assert f'GRANT SELECT ON "mdt_ops"."live_device_alerts" TO "{sp}"' in pg
    assert f'GRANT SELECT, INSERT ON "mdt_ops"."audit_log" TO "{sp}"' in pg
    assert f'REVOKE UPDATE, DELETE, TRUNCATE ON "mdt_ops"."audit_log" FROM "{sp}"' in pg
    assert f'GRANT SELECT, INSERT, UPDATE ON "mdt_ops"."app_admin" TO "{sp}"' in pg
    assert f'GRANT SELECT, INSERT, UPDATE, DELETE ON "mdt_ops"."gdpr_request" TO "{sp}"' in pg
    assert any(s.startswith('ALTER DEFAULT PRIVILEGES IN SCHEMA "mdt_ops" GRANT SELECT ON TABLES') for s in pg)
    assert not any("live_device_alerts" in s and "INSERT" in s for s in pg)
