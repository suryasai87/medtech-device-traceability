"""Live checks against the DEPLOYED app (pytest -m live tests/live; scripts/test_all.sh --live).

The app URL comes from `databricks apps get <app>` and the bearer token from `databricks auth token`, both for the
profile in MDT_LIVE_PROFILE (default DEFAULT). Every check reads what the planted signals in CONTRACT §3 promise and
that the hot paths are served by Lakebase.
"""
from __future__ import annotations

import json
import os
import subprocess

import pytest
import requests

pytestmark = pytest.mark.live

PROFILE = os.environ.get("MDT_LIVE_PROFILE", "DEFAULT")
APP = os.environ.get("MDT_LIVE_APP", "medtech-device-traceability")


def _cli(*args: str) -> dict:
    out = subprocess.run(["databricks", *args, "-p", PROFILE, "-o", "json"], capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


@pytest.fixture(scope="session")
def app() -> requests.Session:
    url = _cli("apps", "get", APP)["url"].rstrip("/")
    token = _cli("auth", "token")["access_token"]
    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {token}"
    s.base_url = url  # type: ignore[attr-defined]
    return s


def get(app: requests.Session, path: str) -> dict:
    r = app.get(app.base_url + path, timeout=60)  # type: ignore[attr-defined]
    assert r.status_code == 200, f"{path} → {r.status_code} {r.text[:300]}"
    body = r.json()
    assert {"data", "source"} <= set(body), f"{path}: not an envelope"
    return body


def post(app: requests.Session, path: str, payload: dict) -> dict:
    r = app.post(app.base_url + path, json=payload, timeout=60)  # type: ignore[attr-defined]
    assert r.status_code == 200, f"{path} → {r.status_code} {r.text[:300]}"
    return r.json()


def test_health_all_tiers_up(app):
    r = app.get(app.base_url + "/api/health", timeout=60)  # type: ignore[attr-defined]
    assert r.status_code == 200, r.text[:300]
    tiers = r.json()["tiers"]                              # a health probe, not a data envelope
    assert tiers["lakebase"]["ok"] is True, tiers["lakebase"]
    assert tiers["warehouse"]["ok"] is True, tiers["warehouse"]
    assert tiers["snapshot"]["ok"] is True, tiers["snapshot"]


def test_spa_served(app):
    r = app.get(app.base_url + "/recall", timeout=60)  # type: ignore[attr-defined]
    assert r.status_code == 200 and "<div id=\"root\"" in r.text


def test_recall_scope_gap_from_lakebase(app):
    body = get(app, "/api/recall/RCL-2026-007")
    assert body["source"] == "lakebase"
    gap = [r["lot_id"] for r in body["data"]["scope"] if r.get("scope_gap") == "MISSED_BY_QMS"]
    assert gap == ["FL-VT3-26-0018"]


def test_recall_simulate_cell_lot(app):
    body = post(app, "/api/recall/simulate", {"lot_ids": ["CL-24117"]})
    d = body["data"]
    assert body["source"] == "lakebase"
    assert 1620 <= d["units"] <= 1980, d["units"]          # ≈ 1,800 ± 10 % (CONTRACT §3 S1)
    assert "FL-VT3-26-0018" in {f["lot_id"] if isinstance(f, dict) else f for f in d["finished_lots"]}


def test_device_trace_by_serial_and_udi(app):
    devs = get(app, "/api/ds/recall_affected_devices?recall_id=RCL-2026-007&limit=1")["data"]
    rows = devs["rows"] if isinstance(devs, dict) else devs
    serial = rows[0]["serial_number"]
    d = get(app, f"/api/trace/device/{serial}")
    assert d["source"] == "lakebase" and d["data"]["device"]["serial_number"] == serial
    assert any("CL-24117" in str(u.get("upstream_lot_id")) for u in d["data"]["upstream"])
    dev = d["data"]["device"]
    udi = f"(01){dev['udi_di']}{dev['udi_pi']}"            # what a scanner yields: (01) GTIN + production identifier
    by_udi = get(app, f"/api/trace/device/{requests.utils.quote(udi, safe='')}")
    assert by_udi["data"]["device"]["serial_number"] == serial


def test_signals_firmware_vs_lot(app):
    rows = get(app, "/api/signals/complaints")["data"]
    rows = rows["rows"] if isinstance(rows, dict) else rows
    cls = {(r["product_code"], r["failure_mode_code"]): r["classification"] for r in rows}
    assert cls.get(("CM7", "FW-FALSE-ALARM")) == "FIRMWARE_RELATED"
    assert cls.get(("IP400", "BATT-SHUTDOWN")) == "LOT_RELATED"


def test_predictive_model_card(app):
    d = get(app, "/api/predictive/summary")["data"]
    assert d["champion"]["model_version"]
    assert d["metric_map"]["test"]["roc_auc"] >= 0.80
    assert d["lead_time"]["summary"]["median_lead_days"] >= 14


def test_live_alerts_from_lakebase(app):
    body = get(app, "/api/telemetry/alerts?status=all&limit=5")
    assert body["source"] == "lakebase" and body["data"]["alerts"]


@pytest.mark.parametrize("path", ["/api/overview", "/api/pipeline/overview", "/api/governance/overview",
                                  "/api/governance/audit", "/api/platform/resources", "/api/genealogy/CL-24117",
                                  "/api/signals/spc/catalog", "/api/recall/list", "/api/recall/investigations"])
def test_page_reads_answer(app, path):
    get(app, path)


def test_data_model_covers_layers(app):
    d = get(app, "/api/data-model")["data"]
    layers = {t.get("layer") for t in d["tables"]}
    assert {"bronze", "silver", "gold"} <= layers and len(d["tables"]) >= 80
