"""Generator invariants: planted signals S1-S7 (exact S5 counts), sizes, determinism, the telemetry simulator API."""
from __future__ import annotations

import datetime as dt
import hashlib
import math

import numpy as np
import pandas as pd

from mdt import udi
from synthetic import calibration as cal
from synthetic import generate, stories
from synthetic import telemetry_sim as sim


def frame(world, folder):
    return pd.concat([df if isinstance(df, pd.DataFrame) else pd.DataFrame(df) for _n, df in world.tables[folder]],
                     ignore_index=True)


def test_scale(world):
    assert 0.9 * 52000 <= len(world.units) <= 1.1 * 52000
    lots = world.lots
    assert set(lots.material_type) == {"ROH", "HALB", "FERT"}
    assert len({s[0] for s in cal.SUPPLIERS}) >= 12 and len(cal.ROH) >= 28
    assert {f["product_code"] for f in world.fleet} == set(cal.FLEET_SIZE)
    assert len(world.fleet) == 6000
    for prod, n in cal.FLEET_SIZE.items():
        assert sum(1 for f in world.fleet if f["product_code"] == prod) == n


def test_s1_genealogy_and_units(world):
    e = world.edges
    assert sorted(e[e.component_lot_id == cal.S1["cell_lot"]].assembly_lot_id) == cal.S1["pack_lots"]
    fl = sorted(set(e[e.component_lot_id.isin(cal.S1["pack_lots"])].assembly_lot_id))
    assert fl == cal.S1["ip400_lots"] + [cal.S1["vt3_lot"]]
    other = e[(e.component_material_id == "SA-BP-3S") & ~e.component_lot_id.isin(cal.S1["pack_lots"])]
    assert not set(other.assembly_lot_id) & set(fl)            # the 10 lots use only the S1 packs
    n = int(world.units.finished_lot_id.isin(fl).sum())
    assert 1620 <= n <= 1980
    lots = world.lots.set_index("lot_id")
    assert lots.loc[cal.S1["cell_lot"], "start"] == cal.S1["received"]
    for b in cal.S1["pack_lots"]:
        assert lots.loc[b, "start"] >= cal.S1["received"]
    # every installed affected IP400 unit is monitored
    s1 = world.units[world.units.finished_lot_id.isin(cal.S1["ip400_lots"]) & world.units.install_date.notna()]
    fleet = {f["serial_number"] for f in world.fleet}
    failed_before = {i for i, d in world.facts["failed_at"].items() if d < cal.TELEMETRY_START + dt.timedelta(days=2)}
    s1 = s1[[i not in failed_before and d <= cal.TELEMETRY_END - dt.timedelta(days=3)
             for i, d in zip(s1.index, s1.install_date)]]
    assert set(s1.serial_number) <= fleet


def test_s1_failures_and_recall_scope(world):
    c = world.complaints
    s1 = c[c.source == "S1"]
    affected = world.facts["affected_units_s1"]
    assert 0.07 <= len(s1) / affected <= 0.11
    q = world.facts["qms_complaints"]
    bs = q[(q.failure_mode_code == "BATT-SHUTDOWN") & q.lot_id.isin(cal.S1["ip400_lots"] + [cal.S1["vt3_lot"]])]
    assert int(bs.reportable.sum()) >= 10 and not (bs.patient_involvement == "DEATH").any()
    rec = {r["recall_id"]: r for r in frame(world, "qms/recall").to_dict("records")}
    r = rec[cal.S1["recall"]]
    assert sorted(r["scope_lots"]) == cal.S1["ip400_lots"] and r["trigger_component_lots"] == [cal.S1["cell_lot"]]
    assert cal.S1["vt3_lot"] not in r["scope_lots"]
    assert rec[cal.S3["fsn"]]["scope_firmware"] == [cal.S3["firmware"]] and rec[cal.S3["fsn"]]["scope_lots"] == []


def test_s2_spc_and_complaints(world):
    pm = frame(world, "mes/process_measurement")
    s = pm[(pm.line_id == cal.S2["line"]) & (pm.parameter == cal.S2["parameter"])].copy()
    s["d"] = s.sample_ts.dt.date
    m = s.groupby("d").value.mean()
    base = m[[(x - m.index[0]).days < cal.SPC_BASELINE_DAYS for x in m.index]]
    v = stories.we_violations(m.values, float(base.mean()), float(base.std(ddof=1)))
    first = m.index[int(np.argmax(v))]
    lo, hi = cal.S2["spc_violation_window"]
    assert v.any() and lo <= first <= hi
    q = world.facts["qms_complaints"]
    leak = q[(q.product_code == "PP20") & (q.failure_mode_code == "LEAK-SEAL")].copy()
    leak["wk"] = pd.to_datetime(leak.received_date).dt.to_period("W-SUN").dt.start_time.dt.date
    per = leak.groupby("wk").size()
    assert all(n <= cal.S2["max_weekly_before_signal"] for w, n in per.items() if w < cal.S2["signal_window"][0])
    assert per.get(cal.S2["signal_window"][0], 0) >= cal.SIGNAL_MIN_OBSERVED
    ncr = frame(world, "qms/ncr")
    sl = ncr[ncr.defect_code == cal.S2["ncr_defect"]]
    assert (sl.opened_date >= "2026-09-01").sum() > (sl.opened_date < "2026-08-01").sum()


def test_s3_firmware_rollout(world):
    cm7 = [f for f in world.fleet if f["product_code"] == "CM7"]
    on = [f for f in cm7 if any(v == cal.S3["firmware"] for _t, v in f["fw"])]
    assert 0.6 <= len(on) / len(cm7) <= 0.8
    c = world.complaints
    s3 = c[c.source == "S3"]
    assert len(s3) >= 80
    serials = set(world.units.loc[s3.unit, "serial_number"])
    assert serials <= {f["serial_number"] for f in on}
    lots = world.units.loc[s3.unit, "finished_lot_id"].value_counts()
    assert lots.head(3).sum() / lots.sum() < cal.LOT_CONCENTRATION_MIN


def test_s4_implants(world):
    e = world.edges
    assert sorted(e[e.component_lot_id == cal.S4["bar_lot"]].assembly_lot_id) == cal.S4["tray_lots"]
    tk = sorted(set(e[e.component_lot_id.isin(cal.S4["tray_lots"])].assembly_lot_id))
    assert len(tk) == cal.S4["tk9_lots"]
    u = world.units[world.units.finished_lot_id.isin(tk)]
    imp = u[u.implant_date.notna()]
    assert 270 <= len(u) <= 330 and 190 <= len(imp) <= 250
    assert imp.install_account_id.nunique() >= cal.S4["min_hospitals"]
    assert sorted(imp.country_code.unique()) == sorted(cal.S4["countries"])
    coa = frame(world, "qms/supplier_coa").set_index("lot_id")
    assert coa.loc[cal.S4["bar_lot"], "result"] == "CONCESSION" and coa.loc[cal.S1["cell_lot"], "result"] == "PASS"
    assert coa.loc[cal.S1["cell_lot"], "value"] < coa.loc[cal.S1["cell_lot"], "usl"]


def test_s5_exact_counts(world):
    sr = frame(world, "sap/serials")
    assert len(sr) - len(sr.drop_duplicates()) == cal.S5["sap_duplicate_serial_rows"]
    sa = frame(world, "mes/serial_assignment")
    assert int((~sa.udi_di.map(udi.gtin_valid)).sum()) == cal.S5["mes_invalid_gtin"]
    a = frame(world, "salesforce/asset")
    assert int((~a.SerialNumber.isin(set(sa.serial_number))).sum()) == cal.S5["sf_orphan_assets"]
    acc = frame(world, "salesforce/account")
    assert (acc.BillingCountry == "UK").any() and (acc.BillingCountry.str.islower()).any()
    q = world.facts["qms_complaints"]
    assert int((q.serial_number.isna() & q.lot_id.notna()).sum()) == cal.S5["complaints_lot_only"]
    assert int((q.event_date > q.received_date).sum()) == cal.S5["complaints_event_after_received"]


def test_s6_s7_master_data(world):
    con = frame(world, "salesforce/contact")
    assert (con.Id == cal.S6["contact_id"]).sum() == 1
    k = frame(world, "sap/kna1")
    c = k[k.KUNNR == cal.S7["customer"]].sort_values("CHANGED_AT")
    assert list(c.LAND1) == [cal.S7["country_from"], cal.S7["country_to"]]
    assert c.CHANGED_AT.iloc[1].startswith(cal.S7["moved"].isoformat())
    multi = k[k.CHANGE_TYPE != "D"].groupby("KUNNR").size()
    assert int((multi > 1).sum()) >= 250
    dl = frame(world, "sap/deliveries")
    d = dl[dl.KUNNR == cal.S7["customer"]]
    assert set(d[d.WADAT_IST < "2026-06-15"].LAND1) == {"IE"}
    assert set(d[d.WADAT_IST >= "2026-06-15"].LAND1) == {"NL"} and len(d[d.WADAT_IST >= "2026-06-15"]) > 0


def test_determinism():
    def digest(w):
        h = hashlib.sha256()
        for folder in ("sap/serials", "mes/genealogy", "qms/complaint", "salesforce/asset"):
            h.update(pd.util.hash_pandas_object(frame(w, folder).astype(str), index=False).values.tobytes())
        return h.hexdigest()

    a = generate.build_world(include_telemetry=False)
    b = generate.build_world(include_telemetry=False)
    assert digest(a) == digest(b)


def test_telemetry_window_api_is_seamless(world):
    fleet = [f for f in world.fleet if f["sag"] and f["sag"]["kind"] == "FAIL"][:20] + world.fleet[:30]
    t0 = sim.epoch(dt.date(2026, 10, 5))
    day = sim.simulate_window(fleet, t0, t0 + 86400, 11)
    ticks = [e for k in range(4) for e in sim.simulate_window(fleet, t0 + k * 21600, t0 + (k + 1) * 21600, 100 + k)]
    key = lambda e: (e["messageId"], e["eventTime"], e["firmware"])  # noqa: E731
    assert sorted(map(key, day)) == sorted(map(key, ticks))
    for e in day:
        assert set(e) == {"messageId", "deviceSerial", "productCode", "eventTime", "firmware", "metrics", "alarms",
                          "connectivity", "geo"}
        assert sim.epoch(dt.datetime.strptime(e["eventTime"], "%Y-%m-%dT%H:%M:%SZ")) >= t0
    dev = next(f for f in world.fleet if f["sag"] and f["sag"]["kind"] == "FAIL" and f["end_ts"] < sim.epoch(cal.AS_OF))
    early = sim.simulate_window([dev], dev["sag"]["onset_ts"] - 7 * 86400, dev["sag"]["onset_ts"], 1)
    late = sim.simulate_window([dev], dev["end_ts"] - 3 * 86400, dev["end_ts"], 1)
    after = sim.simulate_window([dev], dev["end_ts"], dev["end_ts"] + 5 * 86400, 1)
    assert early and late and not after
    v = lambda evs: float(np.mean([e["metrics"]["battery_v"] for e in evs]))  # noqa: E731
    assert v(late) < v(early) - 0.8
    imb = [e for e in sim.simulate_window(world.fleet[:400], sim.epoch(dt.date(2026, 11, 20)),
                                          sim.epoch(dt.date(2026, 11, 21)), 3) if "cell_imbalance_mv" in e["metrics"]]
    assert imb and all(e["productCode"] == "IP400" and e["firmware"] == "4.3.0" for e in imb)
    assert not math.isnan(v(early))


def test_contract_relationships_reference_real_columns(contract):
    tables = {d["table"]: {c["name"] for c in d["columns"]} for d in contract["datasets"]}
    for r in contract["relationships"]:
        for side in (r["from"], r["to"]):
            t, c = side.split(".")
            assert c in tables[t], side
    names = [d["name"] for d in contract["datasets"]]
    assert len(names) == len(set(names)) == 35          # 34 + the SQL dataset gold_vigilance_timeliness
    for d in contract["datasets"]:
        assert all(c["type"] in ("STRING", "INT", "BIGINT", "DOUBLE", "DATE", "TIMESTAMP", "BOOLEAN") for c in d["columns"])
        assert set(d["primary_key"]) <= {c["name"] for c in d["columns"]}
