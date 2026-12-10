"""The contract columns the app's services reference by name (CONTRACT §6) — checked against the loaded
``contract.json`` by ``/api/health`` (``bindings``) and by the test suite, so a contract change that would silently
empty a page is caught. ``FILTERS`` are the columns the services look rows up by; they should be declared ``filters``
(or primary-key columns) so Lakebase / warehouse reads stay index lookups.
"""
from __future__ import annotations

from typing import Any

from mdt.core import contract

NEEDS: dict[str, tuple[str, ...]] = {
    "device_trace": ("serial_number", "udi_di", "product_code", "finished_lot_id", "plant_id", "line_id", "mfg_date",
                     "final_test_result", "delivery_id", "ship_date", "ship_from_dc", "customer_id", "customer_name",
                     "country_code", "region", "install_account_id", "install_date", "implant_date", "patient_token",
                     "lifecycle_status", "complaint_count", "monitored", "last_telemetry_ts", "health_status",
                     "current_firmware"),
    "lot_closure": ("upstream_lot_id", "downstream_lot_id", "downstream_material_type", "downstream_product_code",
                    "depth"),
    "genealogy_edges": ("assembly_lot_id", "component_lot_id", "qty_consumed", "consumed_date"),
    "lot_summary": ("lot_id", "material_id", "material_desc", "material_type", "product_code", "supplier_name",
                    "batch_status", "coa_status", "ncr_count"),
    "quality_kpis_monthly": ("month", "product_code", "product_family", "units_built", "units_failed_final_test",
                             "ncr_count", "units_shipped", "installed_base", "complaints", "reportable_complaints",
                             "serious_injury_complaints", "reports_on_time_pct", "capa_opened", "capa_closed",
                             "avg_capa_cycle_days", "open_field_actions"),
    "complaints": ("complaint_id", "serial_number", "received_date", "failure_mode_code", "patient_involvement",
                   "reportable", "report_type", "region"),
    "complaint_signals": ("week_start", "product_code", "failure_mode_code", "signal", "first_signal_week", "z_score",
                          "classification"),
    "spc_points": ("plant_id", "line_id", "product_code", "step", "parameter", "uom", "sample_date", "mean_value",
                   "center_line", "sigma", "ucl", "lcl", "lsl", "usl", "rule_1", "rule_2", "rule_3", "rule_any",
                   "first_violation_date"),
    "ncr_pareto": ("month", "plant_id", "product_code", "defect_code", "ncr_count", "qty_affected"),
    "device_health_daily": ("serial_number", "day"),
    "recall_scope": ("recall_id", "lot_id", "scope_gap", "units", "units_in_field"),
    "recall_affected_devices": ("recall_id", "serial_number", "lifecycle_status", "customer_id", "customer_name",
                                "country_code", "region", "patient_token", "in_qms_scope", "scope_basis"),
    "recall_summary": ("recall_id", "title", "classification", "action_type", "status", "initiated_date"),
    "market_exposure": ("country_code", "country_name", "region", "gdpr_scope", "units_in_market",
                        "units_under_recall", "complaints_12m"),
    "supplier_quality": ("supplier_id", "risk_tier", "downstream_complaints", "downstream_units_under_recall"),
    "dim_customer": ("customer_id", "customer_name", "customer_type", "country_code", "region", "city"),
    "dq_quarantine_summary": ("source_table", "rule_name", "rejected_records"),
    "failure_risk": ("serial_number", "product_code", "risk_score", "risk_band", "top_drivers", "model_name",
                     "model_version", "first_high_risk_week"),
    "model_metrics": ("model_version", "split", "metric", "value"),
    "feature_importance": ("model_version", "feature", "importance", "rank"),
    "lead_time": ("serial_number", "lead_days", "s1_affected"),
    "health_alerts": ("alert_id", "serial_number", "product_code", "finished_lot_id", "country_code", "rule_code",
                      "severity", "window_start", "window_end", "metric_value", "threshold", "event_count",
                      "first_event_ts", "last_event_ts", "detected_at", "batch_id"),
    "stream_progress": ("batch_id", "max_event_ts", "processed_at", "latency_sec"),
    "dq_expectations": ("dataset", "expectation", "update_ts", "pass_rate"),
    "dq_tests": ("run_ts", "test_id", "category", "status"),
    "table_inventory": ("full_name", "layer", "rows"),
    "classification": (),
    "policies": (),
    "grant_plan": (),
    "uc_audit": ("event_time",),
}
FILTERS: dict[str, tuple[str, ...]] = {
    "device_trace": ("serial_number", "finished_lot_id"),
    "lot_closure": ("upstream_lot_id", "downstream_lot_id"),
    "lot_summary": ("lot_id",),
    "complaints": ("serial_number",),
    "complaint_signals": ("product_code",),
    "spc_points": ("plant_id", "line_id", "step", "parameter"),
    "device_health_daily": ("serial_number",),
    "recall_scope": ("recall_id",),
    "recall_affected_devices": ("recall_id", "serial_number"),
    "recall_summary": ("recall_id",),
    "failure_risk": ("serial_number",),
    "health_alerts": ("serial_number",),
}


def check(c: contract.Contract | None = None) -> list[dict[str, Any]]:
    """One row per needed dataset: ``{dataset, ok, missing_columns, unindexed_filters}``."""
    c = c or contract.load()
    out = []
    for name, cols in NEEDS.items():
        ds = c.get(name)
        if ds is None:
            out.append({"dataset": name, "ok": False, "missing_dataset": True, "missing_columns": list(cols),
                        "unindexed_filters": []})
            continue
        have = set(ds.column_names)
        indexed = set(ds.filters) | set(ds.primary_key[:1])     # a composite PK index serves its leading column
        missing = [x for x in cols if x not in have]
        out.append({"dataset": name, "ok": not missing, "missing_dataset": False, "missing_columns": missing,
                    "unindexed_filters": [f for f in FILTERS.get(name, ()) if f not in indexed]})
    return out
