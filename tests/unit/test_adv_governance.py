"""Offline tests: classification rules, tag / grant rendering, the grants plan, the recall-impact TVF, the UC audit
snapshot query and the GDPR erasure helpers."""
from __future__ import annotations

import datetime as dt
import gzip
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
for p in (ROOT / "src", ROOT / "src" / "jobs"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import adv_common as C  # noqa: E402
import apply_gdpr_erasure as G  # noqa: E402
import audit_snapshot as A  # noqa: E402
import governance_apply as GA  # noqa: E402
from mdt.lakebase import render_sql, split_sql  # noqa: E402

VALUES = {"catalog": "main", "bronze": "mdt_bronze", "silver": "mdt_silver", "gold": "mdt_gold",
          "gov": "mdt_gov"}
CONTRACT = json.loads((ROOT / "app" / "mdt" / "data" / "contract.json").read_text())


@pytest.mark.parametrize("table,column,expected", [
    ("bronze_sf_implant", "Patient_MRN__c", ("phi", "medical_record_number")),
    ("bronze_sf_implant", "Surgeon_Name__c", ("pii", "hcp_name")),
    ("silver_implant", "patient_token", ("phi", "pseudonymous_patient_id")),
    ("silver_implant", "age_band", ("phi", "quasi_identifier")),
    ("gold_device_trace", "implant_date", ("phi", "date_of_service")),
    ("silver_contact", "email", ("pii", "email")),
    ("bronze_sf_contact", "Email", ("pii", "email")),
    ("bronze_sap_kna1", "SMTP_ADDR", ("pii", "email")),
    ("bronze_sap_kna1", "TELF1", ("pii", "phone")),
    ("bronze_sf_contact", "FirstName", ("pii", "first_name")),
    ("silver_contact", "contact_token", ("pii", "pseudonymous_contact_id")),
    ("silver_pii_vault", "value", ("phi", "vault_value")),
    ("bronze_sf_case", "ContactId", ("pii", "contact_id")),
    ("audit_events", "user_identity", ("pii", "user_identity")),
    ("gold_device_trace", "serial_number", None),
    ("gold_lot_summary", "supplier_name", None),
    ("silver_complaint", "description_redacted", None),
])
def test_classify_column(table, column, expected):
    assert GA.classify_column(table, column) == expected


def test_table_tags():
    assert GA.table_tags("silver", "silver_contact", ["pii", "pii"]) == {
        "classification": "pii", "data_layer": "silver", "source_system": "salesforce"}
    assert GA.table_tags("gold", "gold_device_trace", ["phi"])["classification"] == "phi"
    assert GA.table_tags("bronze", "ref_country", [])["classification"] == "public"
    assert GA.table_tags("gold", "gold_spc_points", [])["classification"] == "confidential"
    assert GA.table_tags("bronze", "bronze_mes_genealogy", [])["source_system"] == "mes"
    assert GA.table_tags("governance", "audit_events", ["pii"])["source_system"] == "unity_catalog"
    assert GA.layer_of("mdt_gov", "mdt_") == "governance"


def test_governed_tag_resolution():
    policies = {"classification": ["confidential", "restricted", "public", "internal"],
                "data_layer": ["Bronze", "Silver", "Gold"], "source_system": ["jira", "salesforce"],
                "pii_type": ["email", "phone", "name", "address"]}
    desired = [{"classification": "phi", "data_layer": "silver", "source_system": "salesforce"},
               {"classification": "confidential", "data_layer": "governance", "source_system": "sap_erp"},
               {"classification": "pii", "pii_type": "first_name"}, {"classification": "pii", "pii_type": "email"},
               {"classification": "phi", "pii_type": "medical_record_number"}]
    twins = GA.twin_keys(desired, policies)
    assert twins == {"classification", "data_layer", "source_system", "pii_type"}
    assert GA.resolve_tags(desired[0], policies, twins) == {
        "classification": "restricted", "mdt_classification": "phi", "data_layer": "Silver",
        "mdt_data_layer": "silver", "source_system": "salesforce", "mdt_source_system": "salesforce"}
    assert GA.resolve_tags(desired[1], policies, twins) == {
        "classification": "confidential", "mdt_classification": "confidential", "mdt_data_layer": "governance",
        "mdt_source_system": "sap_erp"}
    assert GA.resolve_tags(desired[2], policies, twins)["pii_type"] == "name"
    assert "pii_type" not in GA.resolve_tags(desired[4], policies, twins)
    # no tag policies at all → the contract keys and values unchanged, no twins
    free = {k: None for k in policies}
    assert GA.twin_keys(desired, free) == set()
    assert GA.resolve_tags(desired[0], free, set()) == desired[0]


def test_tag_and_comment_statements():
    st = GA.tag_statements("`c`.`s`.`t`", "MATERIALIZED_VIEW", {"classification": "pii"},
                           {"email": {"classification": "pii", "pii_type": "email"}})
    assert st[0] == "SET TAG ON TABLE `c`.`s`.`t` `classification` = `pii`"
    assert "SET TAG ON COLUMN `c`.`s`.`t`.`email` `pii_type` = `email`" in st
    cm = GA.comment_statements("`c`.`s`.`t`", "STREAMING_TABLE", "It's a table", {"a": "x"})
    assert cm[0] == "COMMENT ON TABLE `c`.`s`.`t` IS 'It\\'s a table'"
    assert cm[1].startswith("ALTER STREAMING TABLE `c`.`s`.`t` ALTER COLUMN `a` COMMENT")


def test_grants_plan_parses_and_never_targets_everyone():
    text = render_sql((ROOT / GA.GRANTS_SQL).read_text(), VALUES)
    grants = GA.parse_grants(text)
    personas = {"mdt_quality_engineers", "mdt_regulatory_affairs", "mdt_field_service", "mdt_data_scientists",
                "mdt_data_engineers", "mdt_privacy_officers", "mdt_global_quality"}
    assert {g.principal for g in grants} == personas
    assert all(g.principal not in GA.FORBIDDEN_PRINCIPALS for g in grants)
    keys = [(g.principal, g.securable_label, p) for g in grants for p in g.privileges]
    assert len(keys) == len(set(keys)), "grant_plan primary key (principal, securable, privilege) must be unique"
    assert not any(g.principal == "mdt_field_service" and "silver" in g.securable for g in grants)
    with pytest.raises(ValueError):
        GA.parse_grants("GRANT SELECT ON SCHEMA `c`.`s` TO `account users`")
    with pytest.raises(ValueError):
        GA.parse_grants("CREATE GROUP x")


def test_plan_rows_statuses():
    grants = GA.parse_grants("GRANT USE SCHEMA, SELECT ON SCHEMA `c`.`g` TO `a`;\n"
                             "GRANT SELECT ON TABLE `c`.`g`.`t` TO `b`;\nGRANT SELECT ON TABLE `c`.`g`.`u` TO `x`")
    now = dt.datetime(2026, 12, 9, tzinfo=dt.timezone.utc)
    rows = GA.plan_rows(grants, {"a", "b"}, {grants[0].statement: None, grants[1].statement: "PERMISSION_DENIED"},
                        now)
    assert [(r[0], r[2], r[3]) for r in rows] == [("a", "USE SCHEMA", "APPLIED"), ("a", "SELECT", "APPLIED"),
                                                  ("b", "SELECT", "FAILED"), ("x", "SELECT", "SKIPPED_NO_GROUP")]
    assert rows[0][1] == "SCHEMA c.g"


def test_recall_impact_tvf_renders():
    sql = render_sql((ROOT / GA.TVF_SQL).read_text(), VALUES)
    stmts = split_sql(sql)
    assert len(stmts) == 1 and "${" not in sql
    assert stmts[0].startswith("CREATE OR REPLACE FUNCTION `main`.`mdt_gold`.fn_recall_impact(")
    for col in ("upstream_lot_id", "downstream_lot_id", "downstream_material_type", "path", "depth"):
        lc = next(d for d in CONTRACT["datasets"] if d["name"] == "lot_closure")
        assert col in [c["name"] for c in lc["columns"]]
        assert col in sql
    trace = {c["name"] for c in next(d for d in CONTRACT["datasets"] if d["name"] == "device_trace")["columns"]}
    for col in ("serial_number", "finished_lot_id", "lifecycle_status", "customer_id", "customer_name",
                "country_code", "region", "install_account_id", "patient_token", "complaint_count", "under_recall"):
        assert col in trace


def test_audit_query():
    q = A.audit_query("main", "mdt_", 14)
    assert "date_sub(current_date(), 14)" in q and "service_name = 'unityCatalog'" in q
    assert "mdt_(bronze|silver|gold|gov)" in q and "row_number() OVER" in q
    with pytest.raises(ValueError):
        A.audit_query("x; drop", "mdt_", 14)
    with pytest.raises(ValueError):
        A.audit_query("c", "mdt_", 400)
    import re

    rx = A.securable_regex("main", "mdt_")
    assert re.match(rx.replace("(?i)", ""), "main.mdt_gold.gold_device_trace")
    assert re.match(rx.replace("(?i)", ""), "main.mdt_gov")
    assert not re.match(rx.replace("(?i)", ""), "main.mdt_goldx.t")
    assert not re.match(rx.replace("(?i)", ""), "main.dthread_gold.t")


def test_contract_ddl_for_job_tables():
    for name in ("classification", "policies", "grant_plan", "uc_audit", "gdpr_log", "health_alerts",
                 "stream_progress", "failure_risk", "failure_risk_history", "model_metrics", "feature_importance",
                 "lead_time"):
        ds = C.dataset(CONTRACT, name)
        sql = C.create_table_sql("`c`.`s`.`t`", ds)
        assert sql.startswith("CREATE TABLE IF NOT EXISTS `c`.`s`.`t` (")
        for pk in ds["primary_key"]:
            assert f"`{pk}` " in sql and "NOT NULL" in sql
    assert C.lit("it's") == "'it\\'s'"


def test_gdpr_request_validation():
    ok = {"subject_type": "CONTACT", "request_type": "ERASURE", "status": "REQUESTED",
          "subject_id": "003DEMOERASE0001"}
    G.validate_request(ok, "r1")
    for bad in ({**ok, "status": "APPLIED"}, {**ok, "subject_type": "PATIENT"}, {**ok, "subject_id": "x'; --"}, None):
        with pytest.raises(ValueError):
            G.validate_request(bad, "r1")


def test_gdpr_delete_sql():
    s = G.delete_sql("`c`.`s`.`silver_pii_vault`", "subject_id", "'003DEMOERASE0001'", ["'tok1'"], True)
    assert s == ("DELETE FROM `c`.`s`.`silver_pii_vault` WHERE pii_class = 'CONTACT' AND "
                 "(`subject_id` = '003DEMOERASE0001' OR token IN ('tok1'))")
    assert G.delete_sql("t", "Id", "'x'", [], False) == "DELETE FROM t WHERE `Id` = 'x'"


def test_gdpr_landing_purge(tmp_path):
    d = tmp_path / "salesforce" / "contact"
    d.mkdir(parents=True)
    keep = {"Id": "003000000000001", "LastName": "Other"}
    gone = {"Id": "003DEMOERASE0001", "LastName": "Mustermann"}
    (d / "contacts_1.json").write_text("\n".join(json.dumps(r) for r in (keep, gone, keep)) + "\n")
    with gzip.open(d / "contacts_2.json.gz", "wt") as fh:
        fh.write(json.dumps(gone) + "\n")
    (d / "contacts_3.json").write_text(json.dumps(keep) + "\n")
    res = G.purge_landing(str(d), "003DEMOERASE0001")
    assert res == {"files_scanned": 3, "files_rewritten": 2, "records_removed": 2}
    assert "003DEMOERASE0001" not in (d / "contacts_1.json").read_text()
    assert len((d / "contacts_1.json").read_text().splitlines()) == 2
    with gzip.open(d / "contacts_2.json.gz", "rt") as fh:
        assert fh.read() == ""
    assert G.purge_landing(str(tmp_path / "missing"), "x")["files_scanned"] == 0
