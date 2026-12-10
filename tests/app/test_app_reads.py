"""Every §10 read endpoint answers 200 + the envelope whatever fails (CONTRACT §0 rule 2), and reports the tier that
actually answered: Lakebase up → lakebase; Lakebase down → warehouse; both down → snapshot."""
from __future__ import annotations

import pytest

from app_fakes import ExplodingDb, FakeStore, FakeWorkspace, SqliteLakebase, SqliteWarehouse
from app_fixtures import GTIN
from conftest import ADMIN, hdr
from mdt.core import store, tiers, workspace

UDI = f"(01){GTIN['IP400']}(11)260210(17)310210(10)FL-IP400-26-0141(21)IP4-0003"
ENVELOPE_GETS = [
    "/api/platform/resources", "/api/data-model", "/api/ds", "/api/ds/device_trace?product_code=IP400&limit=5",
    "/api/ds/gdpr_log?limit=50", "/api/admins", "/api/audit", "/api/admin/jobs",
    "/api/directory/workspace-users?q=pl",
    "/api/overview", "/api/trace/search?q=IP4", "/api/trace/search?q=CL-24117", f"/api/trace/search?q={UDI}",
    "/api/trace/device/IP4-0001", f"/api/trace/device/{UDI}", "/api/genealogy/search?q=BP",
    "/api/genealogy/CL-24117", "/api/genealogy/FL-IP400-26-0141?direction=up", "/api/signals/spc/catalog",
    "/api/signals/spc", "/api/signals/spc?plant_id=PLT-IE1&line_id=IE1-L2&step=SEAL&parameter=seal_temp_c",
    "/api/signals/complaints", "/api/signals/complaints/series?product_code=IP400&failure_mode_code=BATT-SHUTDOWN",
    "/api/signals/ncr-pareto", "/api/signals/ncr-pareto?plant_id=PLT-IE1", "/api/signals/suppliers",
    "/api/predictive/summary", "/api/predictive/devices", "/api/predictive/devices?risk_band=HIGH",
    "/api/telemetry/alerts", "/api/telemetry/alerts?status=all&severity=HIGH", "/api/telemetry/stream",
    "/api/telemetry/device/IP4-0001", "/api/recall/list", "/api/recall/RCL-2026-007", "/api/recall/investigations",
    "/api/pipeline/overview", "/api/pipeline/quarantine?source_table=bronze_iot_telemetry",
    "/api/governance/overview", "/api/governance/lineage?table=gold_device_trace", "/api/governance/audit",
    "/api/governance/policy-check", "/api/governance/gdpr-requests"]
PLAIN_GETS = ["/api/health", "/api/health?probe=1", "/api/me"]


def _modes(contract_doc, rows):
    def boom(*_a, **_k):
        raise ValueError("unexpected runner bug")
    return {
        "lakebase-up": lambda: [tiers.LakebaseTier(SqliteLakebase(contract_doc, rows)),
                                tiers.WarehouseTier(runner=SqliteWarehouse(contract_doc, rows)), tiers.SnapshotTier()],
        "lakebase-down": lambda: [tiers.LakebaseTier(SqliteLakebase(contract_doc, rows, down=True)),
                                  tiers.WarehouseTier(runner=SqliteWarehouse(contract_doc, rows)), tiers.SnapshotTier()],
        "both-down": lambda: [tiers.LakebaseTier(SqliteLakebase(contract_doc, rows, down=True)),
                              tiers.WarehouseTier(runner=SqliteWarehouse(contract_doc, rows, down=True)),
                              tiers.SnapshotTier()],
        "tables-missing": lambda: [tiers.LakebaseTier(SqliteLakebase(contract_doc, rows, served=set(), live=False)),
                                   tiers.WarehouseTier(runner=SqliteWarehouse(
                                       contract_doc, rows, missing={"gold_device_trace", "gold_lot_closure",
                                                                    "device_health_alerts", "gold_recall_summary"})),
                                   tiers.SnapshotTier()],
        "unexpected-errors": lambda: [tiers.LakebaseTier(ExplodingDb(contract_doc, rows)),
                                      tiers.WarehouseTier(runner=boom), tiers.SnapshotTier()],
    }


MODES = ["lakebase-up", "lakebase-down", "both-down", "tables-missing", "unexpected-errors"]


@pytest.fixture(params=MODES)
def mode(request, contract_doc, story_rows):
    tiers.set_tiers(_modes(contract_doc, story_rows)[request.param]())
    s = FakeStore(live_alerts=story_rows["health_alerts"])
    if request.param == "lakebase-up":
        workspace.set_client(FakeWorkspace())
    else:
        s.down = True                                   # the store lives in Lakebase too
    store.set_store(s)
    return request.param


@pytest.mark.parametrize("path", ENVELOPE_GETS)
def test_envelope_reads_never_500(client, mode, path):
    r = client.get(path, headers=hdr(ADMIN))
    assert r.status_code == 200, (mode, path, r.text[:400])
    body = r.json()
    assert set(body) == {"data", "source", "as_of", "notes"}
    assert body["source"] in ("lakebase", "warehouse", "snapshot")
    assert isinstance(body["notes"], list)
    if mode in ("lakebase-up", "lakebase-down", "both-down"):
        assert not [n for n in body["notes"] if " degraded: " in n], (mode, path, body["notes"])


@pytest.mark.parametrize("path", PLAIN_GETS)
def test_status_reads_never_500(client, mode, path):
    r = client.get(path, headers=hdr(ADMIN))
    assert r.status_code == 200, (mode, path, r.text[:400])


def test_simulate_never_500(client, mode):
    r = client.post("/api/recall/simulate", json={"lot_ids": ["CL-24117"]})
    assert r.status_code == 200, r.text
    assert set(r.json()) == {"data", "source", "as_of", "notes"}


def test_investigation_detail_degrades_when_the_store_is_down(client, mode):
    r = client.get("/api/recall/investigations/00000000-0000-4000-8000-000000000000")
    if mode == "lakebase-up":
        assert r.status_code == 404
    else:
        assert r.status_code == 200 and r.json()["source"] == "snapshot" and r.json()["notes"]


HOT = ["/api/trace/device/IP4-0001", "/api/genealogy/CL-24117", "/api/telemetry/alerts", "/api/overview",
       "/api/recall/RCL-2026-007", "/api/trace/search?q=IP4", "/api/predictive/summary"]
EXPECTED = {"lakebase-up": "lakebase", "lakebase-down": "warehouse", "both-down": "snapshot"}


@pytest.mark.parametrize("path", HOT)
@pytest.mark.parametrize("m", list(EXPECTED))
def test_source_reports_the_answering_tier(client, contract_doc, story_rows, path, m):
    tiers.set_tiers(_modes(contract_doc, story_rows)[m]())
    if m != "lakebase-up":
        store.get().down = True
    body = client.get(path, headers=hdr(ADMIN)).json()
    assert body["source"] == EXPECTED[m], (path, body["notes"])
    if m != "lakebase-up":
        assert body["notes"], "a degraded answer says why"
    if m == "both-down":
        assert body["as_of"] == "2026-12-08T00:00:00Z"


def test_simulate_source_per_tier(client, contract_doc, story_rows):
    for m, want in EXPECTED.items():
        tiers.set_tiers(_modes(contract_doc, story_rows)[m]())
        body = client.post("/api/recall/simulate", json={"lot_ids": ["CL-24117"]}).json()
        assert body["source"] == want and body["data"]["units"] == 9, (m, body["notes"])


def test_health_reports_tiers(client, live):
    body = client.get("/api/health?probe=1").json()
    assert set(body["tiers"]) == {"lakebase", "warehouse", "snapshot"}
    assert body["tiers"]["snapshot"]["ok"] is True and body["tiers"]["snapshot"]["tables"] >= 30
    assert body["contract"]["datasets"] >= 30 and body["bindings"]["ok"] is True


def test_client_errors_pass_through(client):
    assert client.get("/api/ds/not_a_dataset").status_code == 404
    assert client.get("/api/ds/device_trace?patient_token=x").status_code == 400
    assert client.get("/api/trace/search?q=x").status_code == 400
    assert client.get("/api/trace/device/bad%20serial").status_code == 400
    assert client.get("/api/genealogy/CL-24117?direction=sideways").status_code == 400
    assert client.get("/api/telemetry/alerts?status=closed").status_code == 400
    assert client.post("/api/recall/simulate", json={"lot_ids": []}).status_code == 400
    assert client.get("/api/recall/NOPE-1").status_code == 404
    assert client.get("/api/trace/device/NOPE-0001").status_code == 404
    assert client.get("/api/governance/lineage?table=other_catalog.x.y").status_code == 400
    # the page's first load sends no table: answer for the traceability spine instead of a 400
    first = client.get("/api/governance/lineage")
    assert first.status_code == 200 and first.json()["data"]["table"].endswith("gold_device_trace")
    assert client.get("/api/unknown").status_code == 404


def test_admin_reads_need_an_admin(client):
    for path in ("/api/admins", "/api/audit", "/api/admin/jobs", "/api/directory/workspace-users?q=ab"):
        assert client.get(path, headers=hdr("someone@example.com")).status_code == 403, path
        assert client.get(path, headers=hdr(ADMIN)).status_code == 200, path


def test_ds_truncation_note(client):
    body = client.get("/api/ds/device_trace?limit=3").json()
    assert len(body["data"]) == 3 and any("Truncated" in n for n in body["notes"])
