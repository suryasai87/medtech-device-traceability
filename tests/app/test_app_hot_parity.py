"""The hot paths answer identically on every tier: the Postgres statement (executed by the SQLite Lakebase fake), the
Databricks SQL statement (SQLite warehouse fake) and the Python equivalent over the snapshot, on the same fixture
rows. Also pins the S1 / S4 story numbers."""
from __future__ import annotations

import pytest

from app_fakes import FakeStore, SqliteLakebase, SqliteWarehouse
from app_fixtures import GTIN, S1_SERIALS
from mdt.core import genealogy, recall, store, telemetry, tiers, trace


@pytest.fixture
def tier_sets(contract_doc, story_rows):
    def make(name):
        lb = SqliteLakebase(contract_doc, story_rows)
        wh = SqliteWarehouse(contract_doc, story_rows)
        return {"lakebase": [tiers.LakebaseTier(lb), tiers.SnapshotTier()],
                "warehouse": [tiers.WarehouseTier(runner=wh), tiers.SnapshotTier()],
                "snapshot": [tiers.SnapshotTier()]}[name], lb
    return make


def across(tier_sets, fn):
    out = {}
    for name in ("lakebase", "warehouse", "snapshot"):
        ts, _ = tier_sets(name)
        tiers.set_tiers(ts)
        payload, src, notes = fn()
        assert src == name, (name, notes)
        out[name] = payload
    return out


def strip_timing(p):
    return {k: v for k, v in p.items() if k not in ("compute_ms", "sql_ms", "ms", "lookup_ms")}


@pytest.mark.parametrize("lots", [["CL-24117"], ["TI-5531"], ["FL-PP20-26-0100"], ["CL-24117", "TI-5531"],
                                  ["BP-26-0032"], ["NOT-A-LOT"]])
def test_recall_simulate_is_identical_on_every_tier(tier_sets, lots):
    res = across(tier_sets, lambda: recall.simulate({"lot_ids": lots}))
    assert strip_timing(res["lakebase"]) == strip_timing(res["warehouse"]) == strip_timing(res["snapshot"])
    assert all(isinstance(r["compute_ms"], float) for r in res.values())


def test_s1_blast_radius_finds_the_lot_qms_missed(tier_sets):
    res = across(tier_sets, lambda: recall.simulate({"lot_ids": ["cl-24117"]}))["lakebase"]
    assert res["trigger_lots"] == ["CL-24117"]
    assert [f["lot_id"] for f in res["finished_lots"]] == ["FL-IP400-26-0141", "FL-IP400-26-0142", "FL-VT3-26-0018"]
    assert res["units"] == len(S1_SERIALS) == 9 and [d["serial_number"] for d in res["devices"]] == sorted(S1_SERIALS)
    assert {r["lifecycle_status"]: r["units"] for r in res["by_status"]} == \
        {"IN_DC": 1, "SHIPPED": 2, "INSTALLED": 5, "RETURNED": 1}
    assert res["customers"] == 4 and res["countries"] == 4 and res["complaints"] == 2 and res["patients"] == 0
    assert res["scope_hash"] == recall.scope_hash(S1_SERIALS)


def test_s4_implant_what_if_counts_patient_tokens(tier_sets):
    res = across(tier_sets, lambda: recall.simulate({"lot_ids": ["TI-5531"]}))["snapshot"]
    assert res["units"] == 3 and res["patients"] == 3
    assert {r["lifecycle_status"] for r in res["by_status"]} == {"IMPLANTED"}


def test_unknown_lot_is_empty_with_a_note(tier_sets):
    ts, _ = tier_sets("lakebase")
    tiers.set_tiers(ts)
    payload, src, notes = recall.simulate({"lot_ids": ["NOT-A-LOT"]})
    assert payload["units"] == 0 and payload["finished_lots"] == [] and any("No finished lots" in n for n in notes)


@pytest.mark.parametrize("lot,direction", [("CL-24117", "both"), ("BP-26-0032", "both"), ("FL-VT3-26-0018", "up"),
                                           ("TI-5531", "down"), ("FL-TK9-26-0050", "both")])
def test_genealogy_graph_is_identical_on_every_tier(tier_sets, lot, direction):
    res = across(tier_sets, lambda: genealogy.graph(lot, direction))
    assert strip_timing(res["lakebase"]) == strip_timing(res["warehouse"]) == strip_timing(res["snapshot"])


def test_genealogy_graph_shape(tier_sets):
    g = across(tier_sets, lambda: genealogy.graph("BP-26-0032", "both"))["lakebase"]
    assert {n["lot_id"]: n["depth"] for n in g["nodes"]} == {"BP-26-0032": 0, "CL-24117": -1, "CL-24118": -1,
                                                             "FL-IP400-26-0142": 1, "FL-VT3-26-0018": 1}
    assert sorted((e["from"], e["to"]) for e in g["edges"]) == [
        ("BP-26-0032", "FL-IP400-26-0142"), ("BP-26-0032", "FL-VT3-26-0018"), ("CL-24117", "BP-26-0032"),
        ("CL-24118", "BP-26-0032")]
    assert g["lot"]["lot_id"] == "BP-26-0032" and g["counts"] == {"upstream": 2, "downstream": 2, "finished_lots": 2}


UDI3 = f"(01){GTIN['IP400']}(10)FL-IP400-26-0141(21)IP4-0003"


@pytest.mark.parametrize("q", ["IP4", "ip4-000", "CL-24117", "FL-TK9-26-0050", UDI3,
                               f"(01){GTIN['VT3']}(10)FL-VT3-26-0018"])
def test_trace_search_is_identical_on_every_tier(tier_sets, q):
    res = across(tier_sets, lambda: trace.search(q))
    assert strip_timing(res["lakebase"]) == strip_timing(res["warehouse"]) == strip_timing(res["snapshot"])


def test_trace_search_results(tier_sets):
    res = across(tier_sets, lambda: trace.search("CL-24117"))["warehouse"]
    assert [r["serial_number"] for r in res["results"]] == sorted(S1_SERIALS)
    udi = across(tier_sets, lambda: trace.search(UDI3))["snapshot"]
    assert udi["kind"] == "udi" and [r["serial_number"] for r in udi["results"]] == ["IP4-0003"]


def test_device_lookup_by_serial_and_by_udi(tier_sets):
    ts, _ = tier_sets("lakebase")
    tiers.set_tiers(ts)
    by_serial, src, _ = trace.device("IP4-0001")
    by_udi, src2, notes = trace.device(f"(01){GTIN['IP400']}(21)IP4-0001")
    assert src == src2 == "lakebase" and by_serial["device"] == by_udi["device"] and not notes
    d = by_serial
    assert d["device"]["finished_lot_id"] == "FL-IP400-26-0141" and d["lot"]["lot_id"] == "FL-IP400-26-0141"
    assert [u["upstream_lot_id"] for u in d["upstream"]] == ["FL-IP400-26-0141", "BP-26-0031", "CL-24117"]
    assert d["upstream"][-1]["supplier_name"] == "Voltacell Energy"
    assert d["risk"]["risk_band"] == "HIGH" and d["risk"]["drivers"][0]["feature"] == "battery_v_slope_28d"
    assert [c["complaint_id"] for c in d["complaints"]] == ["CMP-0001"]
    assert [a["alert_id"] for a in d["alerts"]] == ["a1"] and len(d["health"]) == 6
    assert d["recalls"][0]["recall_id"] == "RCL-2026-007" and d["recalls"][0]["classification"] == "CLASS_II"
    kinds = [e["kind"] for e in d["timeline"]]
    assert {"MANUFACTURED", "SHIPPED", "INSTALLED", "COMPLAINT", "RECALL", "ALERT", "RISK", "TELEMETRY"} <= set(kinds)
    assert [e["ts"] for e in d["timeline"]] == sorted(e["ts"] for e in d["timeline"])
    assert isinstance(d["lookup_ms"], float)


def test_device_lookup_flags_a_foreign_udi_di(tier_sets):
    ts, _ = tier_sets("snapshot")
    tiers.set_tiers(ts)
    _, _, notes = trace.device(f"(01){GTIN['VT3']}(21)IP4-0001")
    assert any("does not match" in n for n in notes)


def _triage(s: FakeStore, alert_id: str, decision: str) -> None:
    with s.transaction() as tx:
        tx.insert_triage(alert_id, decision, "n", "qa@example.com")


@pytest.mark.parametrize("status", ["open", "all"])
def test_alert_feed_with_triage_is_identical_on_every_tier(contract_doc, story_rows, status):
    lb = SqliteLakebase(contract_doc, story_rows)
    wh = SqliteWarehouse(contract_doc, story_rows)
    s = FakeStore(live_alerts=story_rows["health_alerts"], mirror=lb)
    store.set_store(s)
    _triage(s, "a1", "DISMISS_FALSE_POSITIVE")
    _triage(s, "a2", "ACKNOWLEDGE")
    _triage(s, "a3", "ACKNOWLEDGE")
    _triage(s, "a3", "ESCALATE_COMPLAINT")
    out = {}
    for name, ts in (("lakebase", [tiers.LakebaseTier(lb), tiers.SnapshotTier()]),
                     ("warehouse", [tiers.WarehouseTier(runner=wh), tiers.SnapshotTier()]),
                     ("snapshot", [tiers.SnapshotTier()])):
        tiers.set_tiers(ts)
        payload, src, notes = telemetry.alerts(status=status)
        assert src == name, notes
        out[name] = (payload["alerts"], payload["counts"])
    assert out["lakebase"] == out["warehouse"] == out["snapshot"]
    rows, counts = out["lakebase"]
    states = {r["alert_id"]: r["triage_state"] for r in rows}
    if status == "open":
        assert states == {"a5": "OPEN", "a2": "ACKNOWLEDGED", "a4": "OPEN"}
    else:
        assert states["a1"] == "DISMISSED" and states["a3"] == "ESCALATED"
    assert [r["severity"] for r in rows] == sorted((r["severity"] for r in rows), key=telemetry.SEV_RANK.get)
    assert counts["total"] == 5 and counts["open"] == 3 and counts["by_state"] == \
        {"ACKNOWLEDGED": 1, "DISMISSED": 1, "ESCALATED": 1, "OPEN": 2}


def test_alerts_without_the_store_show_untriaged_with_a_note(contract_doc, story_rows):
    tiers.set_tiers([tiers.WarehouseTier(runner=SqliteWarehouse(contract_doc, story_rows)), tiers.SnapshotTier()])
    store.get().down = True
    payload, src, notes = telemetry.alerts(status="open")
    assert src == "warehouse" and len(payload["alerts"]) == 5
    assert any("Triage state unavailable" in n for n in notes)


def test_count_by_is_identical_on_every_tier(tier_sets):
    def fn():
        rows, src, notes = tiers.count_by("failure_risk", ("risk_band", "product_code"))
        return rows, src, notes
    res = across(tier_sets, fn)
    assert res["lakebase"] == res["warehouse"] == res["snapshot"]
    assert {(r["risk_band"], r["product_code"]): r["n"] for r in res["snapshot"]}[("HIGH", "IP400")] == 3
