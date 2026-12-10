"""Predictive Failure (CONTRACT §10): model card, metrics, feature importance, risk distribution, lead time.

Scores, metrics and importances are written by the ``train_failure_model`` / ``score_failure_risk`` jobs; the app
reads them. The champion is resolved from the Unity Catalog registry alias ``champion`` when the SDK can (as the app
service principal), else from the latest ``model_version`` in the scored rows.
"""
from __future__ import annotations

import statistics
import threading
import time
from typing import Any

from mdt.core import tiers
from mdt.core.config import settings
from mdt.core.envelope import unique_notes, worst_source
from mdt.core.errors import BadRequest
from mdt.core.trace import _drivers

BANDS = ("HIGH", "MEDIUM", "LOW")
_lock = threading.Lock()
_champion: dict[str, Any] = {}


def _version_key(v: Any) -> tuple:
    s = str(v or "")
    return (0, int(s)) if s.isdigit() else (1, s)


def registry_champion() -> tuple[dict[str, Any] | None, str | None]:
    """``w.registered_models``/``model_versions.get_by_alias(<catalog>.<gold>.device_failure_model, champion)``."""
    with _lock:
        hit = _champion.get("v")
        if hit and time.time() - hit[0] < settings.cache_ttl_s:
            return hit[1], hit[2]
    try:
        from mdt.core import workspace

        mv = workspace.client().model_versions.get_by_alias(settings.model_name, "champion")
        val = {"model_name": settings.model_name, "model_version": str(getattr(mv, "version", "") or ""),
               "run_id": getattr(mv, "run_id", None), "status": str(getattr(getattr(mv, "status", None), "value",
                                                                             getattr(mv, "status", "")) or "") or None,
               "source": "unity_catalog_registry"}
        note = None
    except Exception as e:  # noqa: BLE001 - the registry is optional; the scored rows name the version
        val, note = None, f"Model registry not read ({type(e).__name__}); champion taken from the scored rows"
    with _lock:
        _champion["v"] = (time.time(), val, note)
    return val, note


def summary() -> tuple[dict[str, Any], str, list[str]]:
    metrics, s1, n1 = tiers.read_dataset("model_metrics")
    importance, s2, n2 = tiers.read_dataset("feature_importance")
    lead, s3, n3 = tiers.read_dataset("lead_time")
    dist, s4, n4 = tiers.count_by("failure_risk", ("risk_band", "product_code"))
    risk_meta, s5, n5 = tiers.count_by("failure_risk", ("model_name", "model_version"))
    versions = sorted({m.get("model_version") for m in metrics if m.get("model_version")}, key=_version_key)
    scored = sorted(risk_meta, key=lambda r: _version_key(r.get("model_version")))
    reg, reg_note = registry_champion()
    if reg and reg.get("model_version"):
        champion = reg
    elif scored:
        champion = {"model_name": scored[-1].get("model_name") or settings.model_name,
                    "model_version": scored[-1].get("model_version"), "source": "scored_rows"}
    else:
        champion = {"model_name": settings.model_name, "model_version": versions[-1] if versions else None,
                    "source": "model_metrics"}
    ver = str(champion.get("model_version") or (versions[-1] if versions else ""))
    m_rows = [m for m in metrics if str(m.get("model_version")) == ver] or metrics
    metric_map: dict[str, dict[str, Any]] = {}
    for m in m_rows:
        metric_map.setdefault(str(m.get("split")), {})[str(m.get("metric"))] = m.get("value")
    imp = sorted([i for i in importance if str(i.get("model_version")) == ver] or importance,
                 key=lambda i: (i.get("rank") if i.get("rank") is not None else 10**6, -(i.get("importance") or 0)))
    days = [int(r["lead_days"]) for r in lead if isinstance(r.get("lead_days"), int)]
    s1_rows = [r for r in lead if r.get("s1_affected")]
    s1_days = [int(r["lead_days"]) for r in s1_rows if isinstance(r.get("lead_days"), int)]
    lead_summary = {
        "failed_devices": len(lead), "with_lead": len(days),
        "median_lead_days": statistics.median(days) if days else None,
        "pct_lead_ge_7d": round(100.0 * sum(d >= 7 for d in days) / len(lead), 1) if lead else None,
        "pct_lead_ge_14d": round(100.0 * sum(d >= 14 for d in days) / len(lead), 1) if lead else None,
        "s1_failed": len(s1_rows), "s1_median_lead_days": statistics.median(s1_days) if s1_days else None,
        "s1_pct_high_ge_7d": round(100.0 * sum(d >= 7 for d in s1_days) / len(s1_rows), 1) if s1_rows else None,
    }
    distribution = [{"risk_band": r.get("risk_band"), "product_code": r.get("product_code"), "devices": r.get("n")}
                    for r in sorted(dist, key=lambda r: (BANDS.index(r["risk_band"]) if r.get("risk_band") in BANDS
                                                         else 9, str(r.get("product_code"))))]
    payload = {"champion": champion, "metrics": m_rows, "metric_map": metric_map, "importance": imp,
               "lead_time": {"summary": lead_summary,
                             "rows": sorted(lead, key=lambda r: (r.get("lead_days") is None, -(r.get("lead_days") or 0),
                                                                 str(r.get("serial_number"))))},
               "distribution": distribution, "versions": versions}
    return payload, worst_source([s1, s2, s3, s4, s5]), unique_notes([*n1, *n2, *n3, *n4, *n5,
                                                                      *([reg_note] if reg_note else [])])


def devices(risk_band: Any = None, product_code: Any = None, limit: Any = None, include_failed: Any = None) -> tuple[
        list[dict[str, Any]], str, list[str]]:
    """Scored devices, highest risk first. At-risk = not failed yet, unless ``include_failed`` is truthy."""
    band = str(risk_band).strip().upper() if risk_band not in (None, "") else None
    if band and band not in BANDS:
        raise BadRequest(f"risk_band must be one of {', '.join(BANDS)}")
    pc = str(product_code).strip().upper() if product_code not in (None, "") else None
    try:
        n = int(limit) if limit not in (None, "") else 100
    except (TypeError, ValueError) as e:
        raise BadRequest("limit must be an integer") from e
    if n < 1 or n > 5000:
        raise BadRequest("limit must be between 1 and 5000")
    eq = {k: v for k, v in (("risk_band", band), ("product_code", pc)) if v}
    if str(include_failed or "").strip().lower() not in ("1", "true", "yes"):
        eq["has_failed"] = False
    rows, src, notes = tiers.select("failure_risk", eq)
    rows = sorted(rows, key=lambda r: (-(r.get("risk_score") or 0.0), str(r.get("serial_number"))))[:n]
    return [{**r, "drivers": _drivers(r.get("top_drivers"))} for r in rows], src, notes
