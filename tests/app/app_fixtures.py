"""Offline fixture data for the app tests: the REAL ``app/mdt/data/contract.json`` (so tests break when a column the
app uses disappears) + a small, coherent synthetic story written as snapshot files.

Story (mirrors CONTRACT §3 S1 / S4 at toy scale): cell lot CL-24117 → battery packs BP-26-0031 / BP-26-0032 →
IP400 lots FL-IP400-26-0141 / -0142 and the VT3 lot FL-VT3-26-0018 (the QMS recall RCL-2026-007 misses the VT3 lot);
titanium bar TI-5531 → machined tray MT-26-0210 → implant lot FL-TK9-26-0050; an unrelated PP20 lot. Every story key
must be a contract column (the builder raises otherwise).
"""
from __future__ import annotations

import gzip
import json
import shutil
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
REAL_CONTRACT = ROOT / "app" / "mdt" / "data" / "contract.json"
DEFAULTS = {"STRING": None, "INT": 0, "BIGINT": 0, "DOUBLE": 0.0, "BOOLEAN": False, "DATE": None, "TIMESTAMP": None}


def gtin(body13: str) -> str:
    digits = [int(c) for c in body13]
    total = sum(d * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(digits)))
    return body13 + str((10 - total % 10) % 10)


GTIN = {"IP400": gtin("0081000000001"), "VT3": gtin("0081000000002"), "TK9": gtin("0081000000003"),
        "PP20": gtin("0081000000004")}
REGION = {"US": "NA", "DE": "EU", "GB": "UK", "JP": "APAC"}
CUSTOMERS = {"C100001": ("Northfield General Hospital", "HOSP", "US", "Minneapolis"),
             "C100002": ("Rheinau Klinikum", "HOSP", "DE", "Cologne"),
             "C100003": ("Thameside Health IDN", "IDN", "GB", "Reading"),
             "C100004": ("Sakura Medical Supply", "DIST", "JP", "Osaka")}
LOTS = [  # lot_id, material_id, type, product, supplier
    ("CL-24117", "MAT-CELL-18650", "ROH", None, "SUP-VOLT"), ("CL-24118", "MAT-CELL-18650", "ROH", None, "SUP-VOLT"),
    ("TI-5531", "MAT-TI64-BAR", "ROH", None, "SUP-ALTI"), ("BP-26-0031", "SA-BP-4S", "HALB", "IP400", None),
    ("BP-26-0032", "SA-BP-4S", "HALB", "IP400", None), ("MT-26-0210", "SA-MT-TK9", "HALB", "TK9", None),
    ("FL-IP400-26-0141", "FG-IP400-A", "FERT", "IP400", None), ("FL-IP400-26-0142", "FG-IP400-A", "FERT", "IP400", None),
    ("FL-VT3-26-0018", "FG-VT3-A", "FERT", "VT3", None), ("FL-TK9-26-0050", "FG-TK9-A", "FERT", "TK9", None),
    ("FL-PP20-26-0100", "FG-PP20-A", "FERT", "PP20", None)]
EDGES = [("BP-26-0031", "CL-24117"), ("BP-26-0032", "CL-24117"), ("BP-26-0032", "CL-24118"),
         ("FL-IP400-26-0141", "BP-26-0031"), ("FL-IP400-26-0142", "BP-26-0032"), ("FL-VT3-26-0018", "BP-26-0032"),
         ("MT-26-0210", "TI-5531"), ("FL-TK9-26-0050", "MT-26-0210")]
DEVICES = [  # serial, lot, status, customer, patient
    ("IP4-0001", "FL-IP400-26-0141", "INSTALLED", "C100001", None),
    ("IP4-0002", "FL-IP400-26-0141", "INSTALLED", "C100002", None),
    ("IP4-0003", "FL-IP400-26-0141", "SHIPPED", "C100002", None),
    ("IP4-0004", "FL-IP400-26-0141", "IN_DC", None, None),
    ("IP4-0005", "FL-IP400-26-0142", "INSTALLED", "C100001", None),
    ("IP4-0006", "FL-IP400-26-0142", "INSTALLED", "C100003", None),
    ("IP4-0007", "FL-IP400-26-0142", "RETURNED", "C100003", None),
    ("VT3-0001", "FL-VT3-26-0018", "INSTALLED", "C100002", None),
    ("VT3-0002", "FL-VT3-26-0018", "SHIPPED", "C100004", None),
    ("TK9-0001", "FL-TK9-26-0050", "IMPLANTED", "C100003", "PT-7f3a"),
    ("TK9-0002", "FL-TK9-26-0050", "IMPLANTED", "C100003", "PT-91bc"),
    ("TK9-0003", "FL-TK9-26-0050", "IMPLANTED", "C100004", "PT-0d42"),
    ("PP2-0001", "FL-PP20-26-0100", "INSTALLED", "C100001", None),
    ("PP2-0002", "FL-PP20-26-0100", "IN_DC", None, None)]
PRODUCT_OF = {lot: prod for lot, _, _, prod, _ in LOTS}
TYPE_OF = {lot: t for lot, _, t, _, _ in LOTS}
MATERIAL_OF = {lot: m for lot, m, _, _, _ in LOTS}
SUPPLIER_OF = {lot: s for lot, _, _, _, s in LOTS}
S1_SERIALS = [d[0] for d in DEVICES if d[1] in ("FL-IP400-26-0141", "FL-IP400-26-0142", "FL-VT3-26-0018")]


def closure() -> list[dict[str, Any]]:
    """Transitive closure of EDGES (component → assembly) incl. the depth-0 self row of every lot."""
    parents: dict[str, list[str]] = {}
    for assembly, component in EDGES:
        parents.setdefault(component, []).append(assembly)
    out: dict[tuple[str, str], tuple[int, str]] = {}
    for lot, *_ in LOTS:
        frontier = [(lot, 0, lot)]
        while frontier:
            cur, depth, path = frontier.pop()
            key = (lot, cur)
            if key not in out or depth < out[key][0]:
                out[key] = (depth, path)
            for p in parents.get(cur, []):
                frontier.append((p, depth + 1, f"{path}>{p}"))
    rows = []
    for (up, down), (depth, path) in sorted(out.items()):
        rows.append({"upstream_lot_id": up, "upstream_material_id": MATERIAL_OF[up],
                     "upstream_material_type": TYPE_OF[up], "upstream_supplier_id": SUPPLIER_OF[up],
                     "downstream_lot_id": down, "downstream_material_id": MATERIAL_OF[down],
                     "downstream_material_type": TYPE_OF[down], "downstream_product_code": PRODUCT_OF[down],
                     "depth": depth, "path": path})
    return rows


def story() -> dict[str, list[dict[str, Any]]]:
    s: dict[str, list[dict[str, Any]]] = {}
    s["lot_closure"] = closure()
    s["genealogy_edges"] = [{"assembly_lot_id": a, "assembly_material_id": MATERIAL_OF[a],
                             "assembly_material_type": TYPE_OF[a], "component_lot_id": c,
                             "component_material_id": MATERIAL_OF[c], "component_material_type": TYPE_OF[c],
                             "component_supplier_id": SUPPLIER_OF[c], "qty_consumed": 4.0, "consumed_date": "2026-02-02",
                             "plant_id": "PLT-US1"} for a, c in EDGES]
    sup_name = {"SUP-VOLT": "Voltacell Energy", "SUP-ALTI": "Alpine Titanium"}
    s["lot_summary"] = [{"lot_id": lot, "material_id": m, "material_desc": f"{m} description", "material_type": t,
                         "product_code": p, "supplier_id": sp, "supplier_name": sup_name.get(sp or ""),
                         "plant_id": "PLT-US1", "batch_status": "UNRESTRICTED",
                         "coa_status": "CONCESSION" if lot == "TI-5531" else ("PASS" if t == "ROH" else "NA"),
                         "ncr_count": 1 if lot == "FL-IP400-26-0141" else 0,
                         "recall_ids": "RCL-2026-007" if lot in ("FL-IP400-26-0141", "FL-IP400-26-0142") else None}
                        for lot, m, t, p, sp in LOTS]
    trace = []
    for i, (sn, lot, status, cust, patient) in enumerate(DEVICES):
        prod = PRODUCT_OF[lot]
        country = CUSTOMERS[cust][2] if cust else "US"
        monitored = prod in ("IP400", "VT3", "PP20") and status == "INSTALLED"
        trace.append({"serial_number": sn, "udi_di": GTIN[prod], "udi_pi": sn, "udi_valid": True, "product_code": prod,
                      "product_family": prod, "connected": prod != "TK9", "material_id": MATERIAL_OF[lot],
                      "finished_lot_id": lot, "plant_id": "PLT-US1", "line_id": "US1-L1", "mfg_date": "2026-02-10",
                      "expiry_date": "2031-02-10", "final_test_result": "PASS", "shipped_firmware": "4.2.0",
                      "current_firmware": "4.3.0", "delivery_id": f"80000{i:03d}" if cust else None,
                      "ship_date": "2026-03-01" if cust else None, "ship_from_dc": "DC-US-MEM" if cust else None,
                      "customer_id": cust, "customer_name": CUSTOMERS[cust][0] if cust else None,
                      "customer_type": CUSTOMERS[cust][1] if cust else None, "country_code": country,
                      "region": REGION[country], "gdpr_scope": country in ("DE", "GB"),
                      "install_account_id": f"001A{cust}" if status in ("INSTALLED", "IMPLANTED") else None,
                      "install_date": "2026-03-15" if status == "INSTALLED" else None,
                      "implant_date": "2026-04-02" if status == "IMPLANTED" else None, "patient_token": patient,
                      "lifecycle_status": status, "complaint_count": 1 if sn in ("IP4-0001", "IP4-0005", "PP2-0001") else 0,
                      "recall_ids": "RCL-2026-007" if sn in S1_SERIALS[:7] else None,
                      "under_recall": sn in S1_SERIALS[:7], "monitored": monitored,
                      "last_telemetry_ts": "2026-12-07T18:00:00" if monitored else None,
                      "health_status": "ALERT" if sn in ("IP4-0001", "VT3-0001") else ("OK" if monitored else "NO_DATA")})
    s["device_trace"] = trace
    s["complaints"] = [
        {"complaint_id": "CMP-0001", "received_date": "2026-10-20", "event_date": "2026-10-18", "product_code": "IP400",
         "serial_number": "IP4-0001", "lot_id": "FL-IP400-26-0141", "linked_by": "SERIAL", "country_code": "US",
         "region": "NA", "failure_mode_code": "BATT-SHUTDOWN", "patient_involvement": "NO_INJURY", "reportable": True,
         "report_type": "MDR", "report_due_date": "2026-11-19", "report_submitted_date": "2026-11-10",
         "report_on_time": True, "days_to_report": 21},
        {"complaint_id": "CMP-0002", "received_date": "2026-10-28", "event_date": "2026-10-27", "product_code": "IP400",
         "serial_number": "IP4-0005", "lot_id": "FL-IP400-26-0142", "linked_by": "SERIAL", "country_code": "US",
         "region": "NA", "failure_mode_code": "BATT-SHUTDOWN", "patient_involvement": "INJURY", "reportable": True,
         "report_type": "MDR"},
        {"complaint_id": "CMP-0003", "received_date": "2026-10-22", "product_code": "PP20", "serial_number": "PP2-0001",
         "linked_by": "SERIAL", "country_code": "US", "region": "NA", "failure_mode_code": "LEAK-SEAL",
         "patient_involvement": "NONE", "reportable": False, "report_type": "NONE"}]
    s["complaint_signals"] = [
        {"week_start": "2026-09-28", "product_code": "IP400", "failure_mode_code": "BATT-SHUTDOWN", "observed": 0,
         "signal": False, "classification": "NONE"},
        {"week_start": "2026-10-05", "product_code": "IP400", "failure_mode_code": "BATT-SHUTDOWN", "observed": 4,
         "z_score": 3.4, "signal": True, "first_signal_week": "2026-10-05", "lot_concentration": 0.9,
         "top_lots": "FL-IP400-26-0141", "classification": "LOT_RELATED"},
        {"week_start": "2026-10-12", "product_code": "IP400", "failure_mode_code": "BATT-SHUTDOWN", "observed": 6,
         "z_score": 4.1, "signal": True, "first_signal_week": "2026-10-05", "classification": "LOT_RELATED"},
        {"week_start": "2026-10-19", "product_code": "PP20", "failure_mode_code": "LEAK-SEAL", "observed": 5,
         "z_score": 3.1, "signal": True, "first_signal_week": "2026-10-19", "classification": "LOT_RELATED"},
        {"week_start": "2026-10-19", "product_code": "CM7", "failure_mode_code": "FW-FALSE-ALARM", "observed": 9,
         "z_score": 5.0, "signal": True, "first_signal_week": "2026-10-05", "top_firmware": "3.8.0",
         "lot_concentration": 0.12, "classification": "FIRMWARE_RELATED"}]
    spc = []
    for i, d in enumerate(("2026-08-20", "2026-08-23", "2026-08-25", "2026-08-27", "2026-08-29")):
        viol = d >= "2026-08-27"
        spc.append({"plant_id": "PLT-IE1", "line_id": "IE1-L2", "product_code": "PP20", "step": "SEAL",
                    "parameter": "seal_temp_c", "uom": "C", "sample_date": d, "n": 12, "mean_value": 182.0 + i * 0.9,
                    "center_line": 182.0, "sigma": 0.8, "ucl": 184.4, "lcl": 179.6, "lsl": 176.0, "usl": 188.0,
                    "rule_1": viol, "rule_any": viol, "first_violation_date": "2026-08-27"})
    spc.append({"plant_id": "PLT-US1", "line_id": "US1-L1", "product_code": "IP400", "step": "TEST",
                "parameter": "flow_accuracy_pct", "uom": "%", "sample_date": "2026-08-20", "n": 10, "mean_value": 99.5,
                "center_line": 99.5, "sigma": 0.2})
    s["spc_points"] = spc
    s["ncr_pareto"] = [{"month": "2026-09-01", "plant_id": "PLT-IE1", "product_code": "PP20", "defect_code": "SEAL-LEAK",
                        "ncr_count": 12, "qty_affected": 140.0},
                       {"month": "2026-10-01", "plant_id": "PLT-IE1", "product_code": "PP20", "defect_code": "SEAL-LEAK",
                        "ncr_count": 20, "qty_affected": 260.0},
                       {"month": "2026-09-01", "plant_id": "PLT-US1", "product_code": "IP400", "defect_code": "SOLDER",
                        "ncr_count": 3, "qty_affected": 3.0}]
    s["quality_kpis_monthly"] = [
        {"month": m, "product_code": p, "product_family": p, "plant_id": pl, "units_built": 200, "units_failed_final_test": 4,
         "ncr_count": 2, "units_shipped": 180, "installed_base": 2000, "complaints": c, "reportable_complaints": r,
         "reports_on_time_pct": 100.0, "capa_opened": o, "capa_closed": 0, "avg_capa_cycle_days": None,
         "open_field_actions": f}
        for m, p, pl, c, r, o, f in (("2025-11-01", "IP400", "PLT-US1", 1, 0, 0, 0), ("2026-10-01", "IP400", "PLT-US1", 6, 3, 1, 0),
                                     ("2026-11-01", "IP400", "PLT-US1", 9, 4, 0, 1), ("2026-11-01", "PP20", "PLT-IE1", 5, 0, 1, 0))]
    s["recall_summary"] = [
        {"recall_id": "RCL-2026-007", "title": "IP-400 battery pack replacement", "classification": "CLASS_II",
         "action_type": "CORRECTION", "status": "OPEN", "initiated_date": "2026-11-12", "product_codes": "IP400",
         "trigger_lots": "CL-24117", "qms_scope_lots": 2, "genealogy_scope_lots": 3, "missed_lots": 1,
         "affected_units": 9, "customers": 4, "countries": 4, "capa_id": "CAPA-2026-031"},
        {"recall_id": "FSN-2026-011", "title": "CM-7 firmware 3.8.1", "classification": "CLASS_III",
         "action_type": "FSN_SOFTWARE", "status": "OPEN", "initiated_date": "2026-11-20", "product_codes": "CM7"}]
    s["recall_scope"] = [
        {"recall_id": "RCL-2026-007", "classification": "CLASS_II", "lot_id": lot, "product_code": PRODUCT_OF[lot],
         "in_qms_scope": lot != "FL-VT3-26-0018", "in_genealogy_scope": True,
         "scope_gap": "MISSED_BY_QMS" if lot == "FL-VT3-26-0018" else "MATCH", "trigger_lots": "CL-24117",
         "units": sum(1 for d in DEVICES if d[1] == lot),
         "units_in_field": sum(1 for d in DEVICES if d[1] == lot and d[2] in ("INSTALLED", "SHIPPED"))}
        for lot in ("FL-IP400-26-0141", "FL-IP400-26-0142", "FL-VT3-26-0018")]
    by_sn = {d["serial_number"]: d for d in trace}
    s["recall_affected_devices"] = [
        {"recall_id": "RCL-2026-007", "serial_number": sn, "product_code": by_sn[sn]["product_code"],
         "finished_lot_id": by_sn[sn]["finished_lot_id"], "lifecycle_status": by_sn[sn]["lifecycle_status"],
         "customer_id": by_sn[sn]["customer_id"], "customer_name": by_sn[sn]["customer_name"],
         "country_code": by_sn[sn]["country_code"], "region": by_sn[sn]["region"],
         "complaint_count": by_sn[sn]["complaint_count"], "in_qms_scope": not sn.startswith("VT3"),
         "scope_basis": "GENEALOGY" if sn.startswith("VT3") else "QMS"} for sn in S1_SERIALS]
    s["market_exposure"] = [{"country_code": cc, "country_name": cc, "region": REGION[cc], "gdpr_scope": cc in ("DE", "GB"),
                             "product_code": p, "units_in_market": u, "units_under_recall": r, "complaints_12m": c}
                            for cc, p, u, r, c in (("US", "IP400", 3, 2, 2), ("US", "PP20", 1, 0, 1), ("DE", "IP400", 2, 2, 0),
                                                   ("DE", "VT3", 1, 0, 0), ("GB", "TK9", 2, 0, 0), ("JP", "VT3", 1, 0, 0))]
    s["supplier_quality"] = [{"supplier_id": "SUP-VOLT", "supplier_name": "Voltacell Energy", "risk_tier": "HIGH",
                              "downstream_complaints": 2, "downstream_units_under_recall": 7},
                             {"supplier_id": "SUP-ALTI", "supplier_name": "Alpine Titanium", "risk_tier": "MEDIUM",
                              "coa_concession": 1},
                             {"supplier_id": "SUP-PCBX", "supplier_name": "Circuitry Works", "risk_tier": "LOW"}]
    s["dim_customer"] = [{"customer_id": k, "customer_name": v[0], "customer_type": v[1], "country_code": v[2],
                          "region": REGION[v[2]], "city": v[3], "gdpr_scope": v[2] in ("DE", "GB"), "versions": 1}
                         for k, v in CUSTOMERS.items()]
    s["dq_quarantine_summary"] = [{"source_table": "bronze_mes_serial_assignment", "source_system": "MES",
                                   "rule_name": "serial_udi_check_digit", "rejected_records": 25},
                                  {"source_table": "bronze_iot_telemetry", "source_system": "IOT",
                                   "rule_name": "telemetry_known_serial", "rejected_records": 300}]
    s["ref_truth_manifest"] = [{"signal_id": "S1", "title": "Battery cell lot scope gap",
                                "expectation": "scope_gap MISSED_BY_QMS for exactly 1 lot", "entity_ids": "CL-24117"}]
    drivers = json.dumps([{"feature": "battery_v_slope_28d", "value": -0.04, "direction": "up"}])
    s["failure_risk"] = [
        {"serial_number": sn, "product_code": by_sn[sn]["product_code"], "finished_lot_id": by_sn[sn]["finished_lot_id"],
         "country_code": by_sn[sn]["country_code"], "risk_score": sc, "risk_band": band, "top_drivers": drivers,
         "week_end": "2026-12-06", "model_name": "main.mdt_gold.device_failure_model", "model_version": "3",
         "scored_at": "2026-12-07T06:00:00", "has_failed": sn == "IP4-0005",
         "first_high_risk_week": "2026-10-04" if band == "HIGH" else None}
        for sn, sc, band in (("IP4-0001", 0.91, "HIGH"), ("IP4-0002", 0.77, "HIGH"), ("IP4-0005", 0.88, "HIGH"),
                             ("VT3-0001", 0.41, "MEDIUM"), ("PP2-0001", 0.05, "LOW"))]
    s["model_metrics"] = [{"model_version": v, "split": sp, "metric": m, "value": val, "trained_at": "2026-12-07T05:00:00"}
                          for v, sp, m, val in (("3", "test", "roc_auc", 0.86), ("3", "train", "roc_auc", 0.91),
                                                ("3", "test", "pr_auc", 0.52), ("2", "test", "roc_auc", 0.80))]
    s["feature_importance"] = [{"model_version": "3", "feature": f, "importance": imp, "rank": r}
                               for f, imp, r in (("battery_v_slope_28d", 0.31, 1), ("bat_alarm_count_7d", 0.22, 2),
                                                 ("runtime_on_battery_slope_28d", 0.12, 3))]
    s["lead_time"] = [{"serial_number": "IP4-0005", "product_code": "IP400", "finished_lot_id": "FL-IP400-26-0142",
                       "first_high_risk_week": "2026-10-04", "failure_date": "2026-10-27", "lead_days": 23,
                       "s1_affected": True},
                      {"serial_number": "IP4-0001", "product_code": "IP400", "finished_lot_id": "FL-IP400-26-0141",
                       "first_high_risk_week": "2026-10-11", "failure_date": "2026-10-18", "lead_days": 7,
                       "s1_affected": True},
                      {"serial_number": "PP2-0001", "product_code": "PP20", "failure_date": "2026-10-22",
                       "lead_days": None, "s1_affected": False}]
    s["health_alerts"] = [
        {"alert_id": aid, "serial_number": sn, "product_code": by_sn[sn]["product_code"],
         "finished_lot_id": by_sn[sn]["finished_lot_id"], "country_code": by_sn[sn]["country_code"], "rule_code": rule,
         "severity": sev, "window_start": f"{day}T00:00:00", "window_end": f"{day}T23:59:59", "metric_value": mv,
         "threshold": th, "event_count": ec, "first_event_ts": f"{day}T06:00:00", "last_event_ts": f"{day}T{hh}:00:00",
         "detected_at": f"{day}T23:00:00", "batch_id": 7}
        for aid, sn, rule, sev, day, hh, mv, th, ec in (
            ("a1", "IP4-0001", "BATTERY_SAG", "HIGH", "2026-12-06", "18", 10.4, 10.8, 3),
            ("a2", "IP4-0002", "BATTERY_ALARM_BURST", "MEDIUM", "2026-12-05", "12", 4.0, 3.0, 4),
            ("a3", "VT3-0001", "BATTERY_SAG", "HIGH", "2026-12-04", "06", 10.6, 10.8, 2),
            ("a4", "PP2-0001", "OCCLUSION_BURST", "LOW", "2026-12-06", "12", 3.0, 3.0, 3),
            ("a5", "IP4-0005", "BATTERY_SAG", "HIGH", "2026-12-06", "12", 10.2, 10.8, 5))]
    s["device_health_daily"] = [{"serial_number": sn, "day": f"2026-12-0{d}", "product_code": by_sn[sn]["product_code"],
                                 "firmware_version": "4.3.0", "readings": 4, "battery_v_min": 11.2 - d * 0.1,
                                 "bat_alarm_count": d // 3, "health_status": "WATCH" if d > 4 else "OK"}
                                for sn in ("IP4-0001", "VT3-0001") for d in range(1, 7)]
    s["stream_progress"] = [{"query_name": "telemetry_alerts", "batch_id": b, "input_rows": 24000, "alerts_upserted": a,
                             "max_event_ts": f"2026-12-07T{h}:00:00", "processed_at": f"2026-12-07T{h}:05:00",
                             "latency_sec": lat} for b, a, h, lat in ((5, 2, "06", 41.0), (6, 1, "12", 38.5), (7, 3, "18", 36.0))]
    s["dq_expectations"] = [{"update_id": u, "update_ts": ts, "dataset": "silver_serial", "expectation": "serial_udi_check_digit",
                             "passed_records": 51975, "failed_records": 25, "pass_rate": 0.9995}
                            for u, ts in (("u1", "2026-12-07T01:00:00"), ("u2", "2026-12-07T19:00:00"))]
    s["dq_tests"] = [{"run_id": "r1", "run_ts": "2026-12-07T20:00:00", "test_id": t, "category": c, "description": t,
                      "status": st, "observed": "1", "expected": "1"}
                     for t, c, st in (("contract_columns", "CONTRACT", "PASS"), ("s1_scope_gap", "TRUTH", "PASS"),
                                      ("lakebase_parity_device_trace", "LAKEBASE", "PASS"))]
    s["table_inventory"] = [{"full_name": f"main.{schema}.{t}", "layer": layer, "rows": n, "table_type": tt}
                            for schema, t, layer, n, tt in (
                                ("mdt_bronze", "bronze_sap_mara", "bronze", 40, "STREAMING_TABLE"),
                                ("mdt_silver", "silver_serial", "silver", 14, "STREAMING_TABLE"),
                                ("mdt_gold", "gold_device_trace", "gold", 14, "MATERIALIZED_VIEW"),
                                ("mdt_gold", "gold_lot_closure", "gold", 30, "MATERIALIZED_VIEW"))]
    s["classification"] = [{"full_name": "main.mdt_silver.silver_contact", "column_name": "email",
                            "tag_key": "pii_type", "tag_value": "EMAIL"}]
    s["policies"] = [{"full_name": "main.mdt_gold.gold_complaints", "column_name": None,
                      "policy_type": "ROW_FILTER", "function_name": "mdt_gov.fn_region_filter",
                      "description": "region-based access"},
                     {"full_name": "main.mdt_silver.silver_contact", "column_name": "email",
                      "policy_type": "COLUMN_MASK", "function_name": "mdt_gov.fn_mask_email", "description": "mask"}]
    s["grant_plan"] = [{"principal": "mdt_quality_engineers", "securable": "SCHEMA main.mdt_gold",
                        "privilege": "SELECT", "status": "SKIPPED_NO_GROUP", "detail": "group does not exist"}]
    s["uc_audit"] = [{"event_time": "2026-12-07T10:00:00", "user_identity": "analyst@example.com",
                      "service_name": "unityCatalog", "action_name": "getTable",
                      "securable": "main.mdt_gold.gold_device_trace", "status_code": 200}]
    s["gdpr_log"] = []
    return s


def build(dest: Path) -> dict[str, list[dict[str, Any]]]:
    """Copy the real contract into ``dest`` and write the story as snapshot files. Returns the typed story rows."""
    dest.mkdir(parents=True, exist_ok=True)
    shutil.copy(REAL_CONTRACT, dest / "contract.json")
    contract = json.loads(REAL_CONTRACT.read_text(encoding="utf-8"))
    snap = dest / "snapshot"
    snap.mkdir(exist_ok=True)
    rows_by = story()
    out: dict[str, list[dict[str, Any]]] = {}
    manifest = []
    for ds in contract["datasets"]:
        if not ds.get("snapshot"):
            continue
        cols = [c["name"] for c in ds["columns"]]
        types = {c["name"]: c["type"].upper() for c in ds["columns"]}
        full = []
        for r in rows_by.get(ds["name"], []):
            extra = set(r) - set(cols)
            if extra:
                raise KeyError(f"fixture keys not in contract {ds['name']}: {sorted(extra)}")
            full.append({c: r.get(c, DEFAULTS.get(types[c], None)) for c in cols})
        out[ds["name"]] = full
        with gzip.open(snap / f"{ds['name']}.json.gz", "wt", encoding="utf-8") as fh:
            json.dump({"columns": cols, "rows": [[r[c] for c in cols] for r in full]}, fh)
        manifest.append({"name": ds["name"], "rows": len(full)})
    (snap / "_manifest.json").write_text(json.dumps({"datasets": manifest}), encoding="utf-8")
    return out
