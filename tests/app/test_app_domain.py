"""Domain payloads: UDI parsing, recall detail scope gap, overview KPIs, signals, predictive, governance (policy check,
lineage, quarantine masking), Where it runs, identity."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from app_fixtures import GTIN
from conftest import ADMIN, DEV, hdr
from mdt.core import pipeline, udi, workspace


# ── UDI ──────────────────────────────────────────────────────────────────────────────────────────────────────
def test_udi_hri_with_all_ais():
    p = udi.parse(f"(01){GTIN['IP400']}(11)260210(17)310200(10)FL-IP400-26-0141(21)IP4-0003")
    assert p["di"] == GTIN["IP400"] and p["di_valid"] is True and p["serial"] == "IP4-0003"
    assert p["lot"] == "FL-IP400-26-0141" and p["mfg_date"] == "2026-02-10"
    assert p["expiry_date"] == "2031-02-28"                              # DD = 00 → last day of the month


@pytest.mark.parametrize("raw", [f"01{GTIN['IP400']}10FL-IP400-26-0141\x1d21IP4-0003",
                                 f"]d201{GTIN['IP400']}10FL-IP400-26-0141<GS>21IP4-0003",
                                 f"01{GTIN['IP400']}21IP4-0003"])
def test_udi_element_strings(raw):
    p = udi.parse(raw)
    assert p and p["serial"] == "IP4-0003" and p["di"] == GTIN["IP400"]


@pytest.mark.parametrize("raw", ["IP4-0003", "CL-24117", "(01)123", "(99)abc", "", "(01)00810000000014(21)",
                                 "0112345"])
def test_not_a_udi(raw):
    assert udi.parse(raw) is None


def test_gtin_check_digit():
    assert udi.gtin_check_digit_ok("00012345678905") and not udi.gtin_check_digit_ok("00012345678906")
    assert udi.parse(f"(01){GTIN['IP400'][:-1]}9(21)X")["di_valid"] is False
    assert udi.parse(udi.format_hri(GTIN["TK9"], "TK9-0001", "FL-TK9-26-0050", "2026-04-02", "2036-04-02")) == {
        "di": GTIN["TK9"], "di_valid": True, "mfg_date": "2026-04-02", "expiry_date": "2036-04-02",
        "lot": "FL-TK9-26-0050", "serial": "TK9-0001",
        "raw": udi.format_hri(GTIN["TK9"], "TK9-0001", "FL-TK9-26-0050", "2026-04-02", "2036-04-02")}


def test_udi_without_serial_is_a_400_for_device_lookup(client):
    assert client.get(f"/api/trace/device/(01){GTIN['IP400']}(10)FL-IP400-26-0141").status_code == 400


# ── pages ────────────────────────────────────────────────────────────────────────────────────────────────────
def test_recall_detail_shows_the_lot_qms_missed(client, live):
    d = client.get("/api/recall/RCL-2026-007").json()
    assert d["source"] == "lakebase"
    data = d["data"]
    assert data["scope_gap"]["missed_lots"] == ["FL-VT3-26-0018"] and data["scope_gap"]["units_missed"] == 2
    assert data["scope"][0]["scope_gap"] == "MISSED_BY_QMS" and data["devices_total"] == 9
    assert data["devices"][0]["in_qms_scope"] is False                  # the devices QMS missed come first
    assert {c["customer_id"] for c in data["by_customer"]} == {"C100001", "C100002", "C100003", "C100004"}
    assert client.get("/api/recall/list").json()["data"][0]["recall_id"] == "FSN-2026-011"


def test_overview_kpis(client, live):
    body = client.get("/api/overview").json()
    k = body["data"]["kpis"]
    assert body["source"] == "lakebase"
    assert k == {"units_in_market": 10, "monitored_devices": 6, "complaints_12m": 3, "complaints_per_1k": 300.0,
                 "reportable_12m": 7, "open_capas": 2, "open_field_actions": 1, "high_risk_devices": 2,
                 "open_alerts": 5}
    assert sorted(s["product_code"] for s in body["data"]["signals"]) == ["CM7", "IP400", "PP20"]
    assert body["data"]["suppliers"][0]["supplier_id"] == "SUP-VOLT" and body["data"]["market"][0]["country_code"] == "US"
    m = next(r for r in body["data"]["monthly"] if r["month"] == "2026-11-01" and r["product_code"] == "IP400")
    assert m["first_pass_yield"] == 0.98 and m["complaints_per_1k_installed"] == 4.5


def test_spc_lead_over_complaint_signal(client):
    d = client.get("/api/signals/spc?plant_id=PLT-IE1&line_id=IE1-L2&step=SEAL&parameter=seal_temp_c").json()["data"]
    assert d["series"]["first_violation_date"] == "2026-08-27" and len(d["points"]) == 5 and len(d["violations"]) == 2
    assert d["lead"] == {"first_violation_date": "2026-08-27", "first_signal_week": "2026-10-19",
                         "failure_mode_code": "LEAK-SEAL", "classification": "LOT_RELATED", "lead_days": 53,
                         "lead_weeks": 7.6}
    cat = client.get("/api/signals/spc/catalog").json()["data"]
    assert cat[0]["violations"] == 2 and cat[0]["parameter"] == "seal_temp_c"


def test_ncr_pareto_and_signals(client):
    p = client.get("/api/signals/ncr-pareto?plant_id=PLT-IE1").json()["data"]
    assert p["pareto"] == [{"defect_code": "SEAL-LEAK", "ncr_count": 32, "qty_affected": 400.0, "share_pct": 100.0,
                            "cum_pct": 100.0}]
    sig = client.get("/api/signals/complaints").json()["data"]
    ip = next(s for s in sig if s["product_code"] == "IP400")
    assert ip["week_start"] == "2026-10-12" and ip["signal_weeks"] == 2 and ip["active"] is True
    assert ip["last_week"] == "2026-10-12" and ip["classification"] == "LOT_RELATED"
    # active first, then sustained (most signalling weeks, then CUSUM): a one-week blip never outranks months
    assert [s["product_code"] for s in sig][:3] == ["IP400", "CM7", "PP20"]
    series = client.get("/api/signals/complaints/series?product_code=IP400&failure_mode_code=BATT-SHUTDOWN").json()
    assert [r["week_start"] for r in series["data"]] == ["2026-09-28", "2026-10-05", "2026-10-12"]
    assert client.get("/api/signals/complaints/series?product_code=IP400").status_code == 400


def test_predictive_summary(client, ws):
    d = client.get("/api/predictive/summary").json()["data"]
    assert d["champion"]["model_version"] == "3" and d["champion"]["source"] == "unity_catalog_registry"
    assert d["metric_map"]["test"]["roc_auc"] == 0.86 and d["importance"][0]["feature"] == "battery_v_slope_28d"
    assert d["lead_time"]["summary"]["median_lead_days"] == 15 and d["lead_time"]["summary"]["s1_failed"] == 2
    assert {(r["risk_band"], r["product_code"]): r["devices"] for r in d["distribution"]}[("HIGH", "IP400")] == 3
    # at risk = not failed yet (IP4-0005 is HIGH but has_failed); include_failed=true brings failed devices back
    devs = client.get("/api/predictive/devices?risk_band=HIGH&limit=2").json()["data"]
    assert [x["serial_number"] for x in devs] == ["IP4-0001", "IP4-0002"] and devs[0]["drivers"]
    assert all(x["has_failed"] is False for x in devs)
    every = client.get("/api/predictive/devices?risk_band=HIGH&limit=2&include_failed=true").json()["data"]
    assert [x["serial_number"] for x in every] == ["IP4-0001", "IP4-0005"]


def test_pipeline_overview(client, ws, monkeypatch):
    monkeypatch.setenv("MDT_PIPELINE_ID", "abc-123")
    d = client.get("/api/pipeline/overview").json()["data"]
    assert [x["layer"] for x in d["layers"]] == ["bronze", "silver", "gold"]
    assert len(d["expectations"]) == 1 and d["expectations"][0]["update_id"] == "u2"
    assert d["test_summary"] == {"PASS": 3} and d["pipeline"]["latest_update"]["state"] == "COMPLETED"


def test_quarantine_masks_pii():
    rec = pipeline.mask_json_text('{"FirstName": "Ana", "Email": "ana@example.org", "Phone": "+49 30 1234567", '
                                  '"Patient_MRN__c": "MRN-1", "SerialNumber": "IP4-1", "Description": '
                                  '"call me on +1 (612) 555-0100 or ana@example.org", "nested": {"smtp_addr": "x@y.de"}}')
    assert rec == {"FirstName": "***", "Email": "***", "Phone": "***", "Patient_MRN__c": "***", "SerialNumber": "IP4-1",
                   "Description": "call me on *** or ***", "nested": {"smtp_addr": "***"}}


def test_quarantine_reads_the_warehouse_only(client, monkeypatch):
    from mdt.core import warehouse

    seen = {}

    def fake_query(sql, params=None, **_):
        seen["sql"], seen["params"] = sql, params
        return [("source_table", "STRING"), ("rule_name", "STRING"), ("record_json", "STRING"),
                ("_ingest_file", "STRING"), ("quarantined_at", "STRING")], \
            [["bronze_sf_contact", "contact_email_valid", '{"Email": "a@b.co", "Id": "003X"}', "/f", "2026-12-07"]]
    monkeypatch.setattr(warehouse, "query", fake_query)
    d = client.get("/api/pipeline/quarantine?source_table=bronze_sf_contact").json()
    assert d["source"] == "warehouse" and d["data"]["rows"][0]["record"] == {"Email": "***", "Id": "003X"}
    assert "`mdt_silver`.`silver_quarantine`" in seen["sql"] and seen["params"][0].value == "bronze_sf_contact"
    assert client.get("/api/pipeline/quarantine").status_code == 400


# ── governance ───────────────────────────────────────────────────────────────────────────────────────────────
def _policy_runner(region_rows_by_identity):
    def run(sql, params=None, client=None, **_):
        who = "user" if client is not None else "app"
        if "GROUP BY region" in sql:
            return [("region", "STRING"), ("complaints", "BIGINT")], region_rows_by_identity[who]
        return [("contact_token", "STRING"), ("email", "STRING"), ("account_id", "STRING")], [["tok1", "****", "001"]]
    return run


def test_policy_check_runs_as_user_and_as_app(client, monkeypatch):
    from mdt.core import warehouse

    monkeypatch.setenv("MDT_WAREHOUSE_ID", "wh1")
    monkeypatch.delenv("MDT_OFFLINE")
    monkeypatch.setattr(warehouse, "query", _policy_runner({"app": [["EU", "4"], ["NA", "9"]], "user": [["NA", "9"]]}))
    workspace.set_user_client_factory(lambda token: SimpleNamespace(token=token))
    body = client.get("/api/governance/policy-check", headers={**hdr(DEV), "X-Forwarded-Access-Token": "t0k"}).json()
    d = body["data"]
    assert body["source"] == "warehouse" and "GROUP BY region" in d["query"]
    assert d["app"]["ok"] and d["app"]["rows_by_region"] == [{"region": "EU", "rows": 4}, {"region": "NA", "rows": 9}]
    assert d["user"]["principal"] == DEV and d["user"]["rows_by_region"] == [{"region": "NA", "rows": 9}]
    assert d["app"]["contact_sample"] == [{"contact_token": "tok1", "email": "****"}]          # projected
    assert d["comparison"]["regions_only_app"] == ["EU"]


def test_policy_check_without_a_user_token_is_one_sided(client, monkeypatch):
    from mdt.core import warehouse

    monkeypatch.setenv("MDT_WAREHOUSE_ID", "wh1")
    monkeypatch.delenv("MDT_OFFLINE")
    monkeypatch.setattr(warehouse, "query", _policy_runner({"app": [["NA", "9"]], "user": []}))
    d = client.get("/api/governance/policy-check").json()
    assert d["data"]["user"]["ok"] is False and "No user token" in d["data"]["user"]["reason"]
    assert d["data"]["app"]["ok"] is True and d["notes"]


def test_lineage_from_unity_catalog(client, ws):
    ws.lineage = {"upstreams": [{"tableInfo": {"name": "gold_lot_closure", "catalog_name": "main",
                                               "schema_name": "mdt_gold", "table_type": "MATERIALIZED_VIEW"}},
                                {"notebookInfos": [{"notebook_id": 1}]}],
                  "downstreams": [{"tableInfo": {"name": "gold_recall_summary", "catalog_name": "main",
                                                 "schema_name": "mdt_gold"}}]}
    d = client.get("/api/governance/lineage?table=recall_scope").json()["data"]
    assert d["source"] == "uc" and d["table"] == "main.mdt_gold.gold_recall_scope"
    assert d["upstream"] == [{"name": "main.mdt_gold.gold_lot_closure", "type": "MATERIALIZED_VIEW",
                              "lineage_timestamp": None, "kind": "table", "depth": 1}]
    assert d["entity_kinds"] == ["notebookInfos"] and "main.mdt_gold.gold_device_trace" in d["tables"]
    assert ws.api_calls[0][2] == {"table_name": "main.mdt_gold.gold_recall_scope",
                                  "include_entity_lineage": "true"}


def test_lineage_falls_back_to_the_declared_design(client):
    body = client.get("/api/governance/lineage?table=main.mdt_gold.gold_recall_scope").json()
    d = body["data"]
    assert d["source"] == "declared" and body["notes"] and d["note"]
    names = {(u["name"], u["depth"]) for u in d["upstream"]}
    assert ("main.mdt_silver.silver_recall", 1) in names
    assert ("main.mdt_bronze.bronze_qms_recall", 2) in names
    two = next(u for u in d["upstream"] if u["name"].endswith("bronze_qms_recall"))
    assert two["to"] == "main.mdt_silver.silver_recall"
    assert {x["name"] for x in d["downstream"]} >= {"main.mdt_gold.gold_recall_summary"}


def test_governance_overview_and_audit(client, fake_store):
    d = client.get("/api/governance/overview").json()["data"]
    assert len(d["personas"]) == 7 and {"classification", "policies", "grant_plan", "controls", "areas"} <= set(d)
    client.post("/api/telemetry/alerts/a1/triage", json={"decision": "ACKNOWLEDGE"})
    a = client.get("/api/governance/audit", headers=hdr("viewer@example.com")).json()
    assert a["data"]["app"][0]["action"] == "alert.triage.acknowledge" and len(a["data"]["uc"]) == 1


# ── platform ─────────────────────────────────────────────────────────────────────────────────────────────────
def test_resources_are_built_from_env(client, ws, monkeypatch):
    for k, v in {"MDT_PIPELINE_ID": "p-1", "MDT_SETUP_JOB_ID": "11", "MDT_STREAM_JOB_ID": "12",
                 "MDT_EXPERIMENT_ID": "77", "MDT_WAREHOUSE_ID": "wh9",
                 "MDT_LAKEBASE_ENDPOINT": "projects/proj1/branches/production/endpoints/primary"}.items():
        monkeypatch.setenv(k, v)
    groups = {g["group"]: g["items"] for g in client.get("/api/platform/resources").json()["data"]}
    urls = [i["url"] for items in groups.values() for i in items]
    assert all(u.startswith("https://workspace.example/") for u in urls)
    assert "https://workspace.example/pipelines/p-1" in urls and "https://workspace.example/jobs/12" in urls
    assert "https://workspace.example/lakebase/projects/proj1" in urls and "https://workspace.example/sql/warehouses/wh9" in urls
    assert "https://workspace.example/ml/experiments/77" in urls
    assert not any("jobs/None" in u for u in urls)


def test_resources_without_a_host_have_names_only(client):
    body = client.get("/api/platform/resources").json()
    assert all(i["url"] is None for g in body["data"] for i in g["items"]) and body["notes"]


def test_identity_headers(client, monkeypatch):
    me = client.get("/api/me", headers={"X-Forwarded-Email": "Jane.Doe@Example.com", "X-Forwarded-User": "123@456"})
    assert me.json()["email"] == "jane.doe@example.com" and me.json()["display_name"] == "Jane Doe"
    assert client.get("/api/me").json()["email"] == DEV and client.get("/api/me").json()["origin"] == "local"
    monkeypatch.setenv("DATABRICKS_APP_PORT", "8000")
    assert client.get("/api/me").json()["signed_in"] is False
    assert client.get("/api/me", headers=hdr(ADMIN)).json()["is_admin"] is True


def test_local_identity_defaults_to_the_profile_user(client, ws, monkeypatch):
    monkeypatch.delenv("MDT_LOCAL_USER")
    assert client.get("/api/me").json()["email"] == "dev.user@example.com"


def test_spa_fallback_and_api_404(tmp_path):
    from fastapi.testclient import TestClient

    from app import create_app

    static = tmp_path / "static"
    (static / "assets").mkdir(parents=True)
    (static / "index.html").write_text("<html>spa</html>")
    (static / "assets" / "a.js").write_text("x")
    c = TestClient(create_app(static_dir=static))
    assert c.get("/recall").text == "<html>spa</html>" and c.get("/assets/a.js").text == "x"
    assert c.get("/api/nope").status_code == 404 and c.get("/../../etc/passwd").text == "<html>spa</html>"
