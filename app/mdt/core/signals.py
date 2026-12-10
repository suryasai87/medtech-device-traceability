"""Quality Signals (CONTRACT §10): SPC control charts, complaint signal detection, NCR Pareto, supplier quality.

Everything is read from the gold data products through the choke point; the app only selects, groups and sorts.
Statistics (control limits, Western Electric rules, z / CUSUM, concentrations) are computed in the SDP pipeline —
one computation path per number. The "SPC flagged N weeks before complaints" lead is the difference between two gold
dates: the series' ``first_violation_date`` and the earliest later ``first_signal_week`` of a complaint signal for the
same product.
"""
from __future__ import annotations

import datetime as dt
import re
from typing import Any

from mdt.core import tiers
from mdt.core.envelope import unique_notes, worst_source
from mdt.core.errors import BadRequest

SERIES_KEYS = ("plant_id", "line_id", "product_code", "step", "parameter")
_ID = re.compile(r"^[A-Za-z0-9_\-.]{1,64}$")
RISK_RANK = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}


def _opt(name: str, v: Any) -> str | None:
    if v in (None, ""):
        return None
    s = str(v).strip()
    if not _ID.match(s):
        raise BadRequest(f"invalid {name}")
    return s


def _date(v: Any) -> dt.date | None:
    try:
        return dt.date.fromisoformat(str(v)[:10]) if v else None
    except ValueError:
        return None


def spc_catalog() -> tuple[list[dict[str, Any]], str, list[str]]:
    rows, src, notes = tiers.read_dataset("spc_points")
    acc: dict[tuple, dict[str, Any]] = {}
    for r in rows:
        k = tuple(r.get(c) for c in SERIES_KEYS)
        a = acc.setdefault(k, {**dict(zip(SERIES_KEYS, k)), "uom": r.get("uom"), "points": 0, "violations": 0,
                               "first_violation_date": None, "first_sample": None, "last_sample": None,
                               "lsl": r.get("lsl"), "usl": r.get("usl"), "center_line": r.get("center_line")})
        a["points"] += 1
        a["violations"] += bool(r.get("rule_any"))
        fv = r.get("first_violation_date")
        if fv and (a["first_violation_date"] is None or str(fv) < str(a["first_violation_date"])):
            a["first_violation_date"] = fv
        sd = r.get("sample_date")
        if sd and (a["first_sample"] is None or str(sd) < str(a["first_sample"])):
            a["first_sample"] = sd
        if sd and (a["last_sample"] is None or str(sd) > str(a["last_sample"])):
            a["last_sample"] = sd
    out = sorted(acc.values(), key=lambda a: (-a["violations"], *(str(a[c]) for c in SERIES_KEYS)))
    return out, src, notes


def _lead(product_code: Any, first_violation: Any) -> tuple[dict[str, Any] | None, str, list[str]]:
    fv = _date(first_violation)
    if not product_code or fv is None:
        return None, "snapshot", []
    rows, src, notes = tiers.select("complaint_signals", {"product_code": product_code})
    best: tuple[dt.date, dict[str, Any]] | None = None
    for r in sorted(rows, key=lambda x: (not x.get("signal"), str(x.get("week_start")))):   # signal rows first
        fs = _date(r.get("first_signal_week"))
        if fs and fs >= fv and (best is None or fs < best[0]):
            best = (fs, r)
    if best is None:
        return None, src, notes
    days = (best[0] - fv).days
    return {"first_violation_date": fv.isoformat(), "first_signal_week": best[0].isoformat(),
            "failure_mode_code": best[1].get("failure_mode_code"), "classification": best[1].get("classification"),
            "lead_days": days, "lead_weeks": round(days / 7, 1)}, src, notes


def spc(plant_id: Any = None, line_id: Any = None, step: Any = None,
        parameter: Any = None) -> tuple[dict[str, Any], str, list[str]]:
    want = {"plant_id": _opt("plant_id", plant_id), "line_id": _opt("line_id", line_id), "step": _opt("step", step),
            "parameter": _opt("parameter", parameter)}
    notes: list[str] = []
    sources: list[str] = []
    if not all(want.values()):
        catalog, csrc, cnotes = spc_catalog()
        sources.append(csrc)
        notes += cnotes
        match = [c for c in catalog if all(v is None or str(c.get(k)) == v for k, v in want.items())]
        if not match:
            return {"series": None, "points": [], "violations": [], "lead": None}, csrc, \
                unique_notes([*notes, "No SPC series matches the filters"])
        pick = match[0]
        if not all(want.values()):
            notes.append(f"Series chosen: {pick['plant_id']} {pick['line_id']} {pick['step']} {pick['parameter']} "
                         "(the one with the most violations matching the filters)")
        want = {k: str(pick[k]) for k in want}
    rows, src, n2 = tiers.select("spc_points", want)
    sources.append(src)
    rows = sorted(rows, key=lambda r: str(r.get("sample_date")))
    first = rows[0] if rows else {}
    fv = next((r.get("first_violation_date") for r in rows if r.get("first_violation_date")), None)
    lead, lsrc, lnotes = _lead(first.get("product_code"), fv)
    if lead:
        sources.append(lsrc)
    series = {**want, "product_code": first.get("product_code"), "uom": first.get("uom"),
              "center_line": first.get("center_line"), "sigma": first.get("sigma"), "ucl": first.get("ucl"),
              "lcl": first.get("lcl"), "lsl": first.get("lsl"), "usl": first.get("usl"),
              "first_violation_date": fv, "points": len(rows)}
    violations = [{"sample_date": r.get("sample_date"), "mean_value": r.get("mean_value"),
                   "rules": [k for k in ("rule_1", "rule_2", "rule_3") if r.get(k)]} for r in rows if r.get("rule_any")]
    return {"series": series, "points": rows, "violations": violations, "lead": lead}, worst_source(sources), \
        unique_notes([*notes, *n2, *lnotes])


def latest_signals(only_signals: bool = False) -> tuple[list[dict[str, Any]], str, list[str]]:
    """One row per (product_code, failure_mode_code) series: its latest SIGNALLING week when it ever signalled
    (so the classification / concentrations of the signal are shown), else its latest week (``only_signals`` drops
    series that never signalled). Each row adds ``signal_weeks``, ``last_week`` (latest week of the series) and
    ``active`` (the latest week is itself a signal)."""
    rows, src, notes = tiers.read_dataset("complaint_signals")
    series: dict[tuple, dict[str, Any]] = {}
    for r in rows:
        k = (r.get("product_code"), r.get("failure_mode_code"))
        a = series.setdefault(k, {"latest": None, "latest_signal": None, "signal_weeks": 0})
        wk = str(r.get("week_start"))
        if a["latest"] is None or wk > str(a["latest"].get("week_start")):
            a["latest"] = r
        if r.get("signal"):
            a["signal_weeks"] += 1
            if a["latest_signal"] is None or wk > str(a["latest_signal"].get("week_start")):
                a["latest_signal"] = r
    out = []
    for a in series.values():
        if only_signals and a["latest_signal"] is None:
            continue
        pick = a["latest_signal"] or a["latest"]
        out.append({**pick, "signal_weeks": a["signal_weeks"], "last_week": a["latest"].get("week_start"),
                    "active": bool(a["latest"].get("signal"))})
    # sustained signals first (most signalling weeks, then the CUSUM accumulator), so a one-week blip on a tiny
    # expected count never outranks a signal that has run for months
    out.sort(key=lambda r: (not r["active"], -int(r["signal_weeks"] or 0), -float(r.get("cusum") or 0.0),
                            str(r.get("product_code")), str(r.get("failure_mode_code"))))
    return out, src, notes


def complaint_series(product_code: Any, failure_mode_code: Any) -> tuple[list[dict[str, Any]], str, list[str]]:
    pc, fm = _opt("product_code", product_code), _opt("failure_mode_code", failure_mode_code)
    if not pc or not fm:
        raise BadRequest("product_code and failure_mode_code are required")
    rows, src, notes = tiers.select("complaint_signals", {"product_code": pc, "failure_mode_code": fm})
    return sorted(rows, key=lambda r: str(r.get("week_start"))), src, notes


def ncr_pareto(plant_id: Any = None, product_code: Any = None) -> tuple[dict[str, Any], str, list[str]]:
    eq = {k: v for k, v in (("plant_id", _opt("plant_id", plant_id)),
                            ("product_code", _opt("product_code", product_code))) if v}
    rows, src, notes = tiers.select("ncr_pareto", eq)
    acc: dict[Any, dict[str, Any]] = {}
    for r in rows:
        a = acc.setdefault(r.get("defect_code"), {"defect_code": r.get("defect_code"), "ncr_count": 0,
                                                  "qty_affected": 0.0})
        a["ncr_count"] += int(r.get("ncr_count") or 0)
        a["qty_affected"] += float(r.get("qty_affected") or 0.0)
    pareto = sorted(acc.values(), key=lambda a: (-a["ncr_count"], str(a["defect_code"])))
    total = sum(a["ncr_count"] for a in pareto) or 1
    cum = 0
    for a in pareto:
        cum += a["ncr_count"]
        a["share_pct"] = round(100.0 * a["ncr_count"] / total, 2)
        a["cum_pct"] = round(100.0 * cum / total, 2)
    monthly = sorted(rows, key=lambda r: (str(r.get("month")), str(r.get("defect_code"))))
    return {"pareto": pareto, "monthly": monthly, "filters": eq}, src, notes


def suppliers() -> tuple[list[dict[str, Any]], str, list[str]]:
    rows, src, notes = tiers.read_dataset("supplier_quality")
    return sorted(rows, key=lambda r: (RISK_RANK.get(str(r.get("risk_tier")), 3),
                                       -(r.get("downstream_units_under_recall") or 0),
                                       -(r.get("downstream_complaints") or 0), str(r.get("supplier_id")))), src, notes
