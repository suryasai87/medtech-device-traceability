"""Quality Command Center (CONTRACT §10 ``GET /api/overview``).

KPIs come from gold data products (one computation path per number): ``market_exposure`` (units in market,
complaints 12 m), ``quality_kpis_monthly`` (reportable complaints, CAPAs, open field actions), ``device_trace`` /
``failure_risk`` counts pushed down as ``COUNT(*)`` (monitored fleet, HIGH-risk devices) and the live alert feed
(open alerts). Ratios are recomputed from the summed numerators and denominators, never averaged.
"""
from __future__ import annotations

import datetime as dt
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from mdt.core import contract, signals, telemetry, tiers
from mdt.core.envelope import unique_notes, worst_source

SUM_MONTHLY = ("units_built", "units_failed_final_test", "ncr_count", "units_shipped", "installed_base", "complaints",
               "reportable_complaints", "serious_injury_complaints", "capa_opened", "capa_closed",
               "open_field_actions")


def _as_of_date() -> dt.date:
    try:
        return dt.date.fromisoformat(str(contract.load().as_of)[:10])
    except (TypeError, ValueError):
        return dt.datetime.now(dt.timezone.utc).date()


def _ratio(num: float, den: float, scale: float = 1.0, digits: int = 2) -> float | None:
    return round(scale * num / den, digits) if den else None


def monthly_by_product(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    acc: dict[tuple, dict[str, Any]] = {}
    for r in rows:
        k = (r.get("month"), r.get("product_code"))
        a = acc.setdefault(k, {"month": k[0], "product_code": k[1], "product_family": r.get("product_family"),
                               **{c: 0 for c in SUM_MONTHLY}, "_ontime_w": 0.0, "_ontime_n": 0, "_cycle_w": 0.0,
                               "_cycle_n": 0})
        for c in SUM_MONTHLY:
            a[c] += r.get(c) or 0
        if r.get("reports_on_time_pct") is not None and r.get("reportable_complaints"):
            a["_ontime_w"] += float(r["reports_on_time_pct"]) * int(r["reportable_complaints"])
            a["_ontime_n"] += int(r["reportable_complaints"])
        if r.get("avg_capa_cycle_days") is not None and r.get("capa_closed"):
            a["_cycle_w"] += float(r["avg_capa_cycle_days"]) * int(r["capa_closed"])
            a["_cycle_n"] += int(r["capa_closed"])
    out = []
    for a in acc.values():
        a["first_pass_yield"] = _ratio(a["units_built"] - a["units_failed_final_test"], a["units_built"], 1.0, 4)
        a["complaints_per_1k_installed"] = _ratio(a["complaints"], a["installed_base"], 1000.0)
        a["reports_on_time_pct"] = round(a["_ontime_w"] / a["_ontime_n"], 2) if a["_ontime_n"] else None
        a["avg_capa_cycle_days"] = round(a["_cycle_w"] / a["_cycle_n"], 1) if a["_cycle_n"] else None
        out.append({k: v for k, v in a.items() if not k.startswith("_")})
    return sorted(out, key=lambda r: (str(r["month"]), str(r["product_code"])))


def market_by_country(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    acc: dict[Any, dict[str, Any]] = {}
    for r in rows:
        a = acc.setdefault(r.get("country_code"), {"country_code": r.get("country_code"),
                                                   "country_name": r.get("country_name"), "region": r.get("region"),
                                                   "gdpr_scope": r.get("gdpr_scope"), "units_in_market": 0,
                                                   "units_under_recall": 0, "complaints_12m": 0, "products": 0})
        a["units_in_market"] += r.get("units_in_market") or 0
        a["units_under_recall"] += r.get("units_under_recall") or 0
        a["complaints_12m"] += r.get("complaints_12m") or 0
        a["products"] += 1
    for a in acc.values():
        a["complaints_per_1k"] = _ratio(a["complaints_12m"], a["units_in_market"], 1000.0)
    return sorted(acc.values(), key=lambda a: (-a["units_in_market"], str(a["country_code"])))


def build() -> tuple[dict[str, Any], str, list[str]]:
    with ThreadPoolExecutor(max_workers=8, thread_name_prefix="mdt-overview") as pool:
        f_monthly = pool.submit(tiers.read_dataset, "quality_kpis_monthly")
        f_market = pool.submit(tiers.read_dataset, "market_exposure")
        f_recalls = pool.submit(tiers.read_dataset, "recall_summary")
        f_suppliers = pool.submit(signals.suppliers)
        f_signals = pool.submit(signals.latest_signals, True)
        f_monitored = pool.submit(tiers.count_by, "device_trace", ("monitored",))
        f_risk = pool.submit(tiers.count_by, "failure_risk", ("risk_band",), {"has_failed": False})  # at risk = not failed yet
        f_alerts = pool.submit(telemetry.open_alert_count)
        monthly_rows, s1, n1 = f_monthly.result()
        market_rows, s2, n2 = f_market.result()
        recalls, s3, n3 = f_recalls.result()
        suppliers, s4, n4 = f_suppliers.result()
        sig, s5, n5 = f_signals.result()
        mon, s6, n6 = f_monitored.result()
        risk, s7, n7 = f_risk.result()
        open_alerts, s8, n8 = f_alerts.result()
    as_of = _as_of_date()
    cutoff = (as_of.replace(day=1) - dt.timedelta(days=330)).replace(day=1)       # the last 12 calendar months
    last12 = [r for r in monthly_rows if str(r.get("month") or "") >= cutoff.isoformat()]
    months = sorted({str(r.get("month")) for r in monthly_rows if r.get("month")})
    latest_month = months[-1] if months else None
    units = sum(r.get("units_in_market") or 0 for r in market_rows)
    c12 = sum(r.get("complaints_12m") or 0 for r in market_rows)
    kpis = {
        "units_in_market": units,
        "monitored_devices": sum(r.get("n") or 0 for r in mon if r.get("monitored") is True),
        "complaints_12m": c12,
        "complaints_per_1k": _ratio(c12, units, 1000.0),
        "reportable_12m": sum(r.get("reportable_complaints") or 0 for r in last12),
        "open_capas": max(0, sum(r.get("capa_opened") or 0 for r in monthly_rows)
                          - sum(r.get("capa_closed") or 0 for r in monthly_rows)),
        "open_field_actions": sum(r.get("open_field_actions") or 0 for r in monthly_rows
                                  if str(r.get("month")) == latest_month),
        "high_risk_devices": sum(r.get("n") or 0 for r in risk if r.get("risk_band") == "HIGH"),
        "open_alerts": open_alerts,
    }
    payload = {"kpis": kpis, "monthly": monthly_by_product(monthly_rows), "signals": sig,
               "recalls": sorted(recalls, key=lambda r: str(r.get("initiated_date") or ""), reverse=True),
               "market": market_by_country(market_rows), "suppliers": suppliers[:5],
               "as_of": as_of.isoformat(), "window": {"from": cutoff.isoformat(), "to": as_of.isoformat()},
               "definitions": {"open_capas": "Σ capa_opened − Σ capa_closed over the data window "
                                             "(quality_kpis_monthly)",
                               "open_field_actions": f"quality_kpis_monthly.open_field_actions in {latest_month}",
                               "reportable_12m": "Σ reportable_complaints over the last 12 months",
                               "complaints_12m": "Σ market_exposure.complaints_12m",
                               "high_risk_devices": "device_failure_risk rows with risk_band HIGH and has_failed = false"}}
    notes = [*n1, *n2, *n3, *n4, *n5, *n6, *n7, *n8]
    return payload, worst_source([s1, s2, s3, s4, s5, s6, s7, s8]), unique_notes(notes)
