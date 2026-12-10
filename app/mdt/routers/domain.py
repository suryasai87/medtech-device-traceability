"""Page routers (CONTRACT §10): Command Center, Device Trace, Lot Genealogy, Quality Signals, Predictive Failure,
Pipeline & DQ. Every endpoint is a read: a thin call into ``mdt.core`` wrapped by :func:`read` (never 500)."""
from __future__ import annotations

from fastapi import APIRouter

from mdt.core import genealogy, overview, pipeline, predictive, signals, trace
from mdt.core.envelope import SafeJSONResponse
from mdt.routers._common import read

router = APIRouter()


# ── Command Center ───────────────────────────────────────────────────────────────────────────────────────────
@router.get("/api/overview")
def get_overview() -> SafeJSONResponse:
    return read(overview.build, {"kpis": {}, "monthly": [], "signals": [], "recalls": [], "market": [],
                                 "suppliers": []}, "overview")


# ── Device Trace ─────────────────────────────────────────────────────────────────────────────────────────────
@router.get("/api/trace/search")
def trace_search(q: str | None = None) -> SafeJSONResponse:
    trace.resolve_query(q)                                   # 400 before the read
    return read(lambda: trace.search(q), {"query": q, "results": []}, "trace search")


@router.get("/api/trace/device/{serial:path}")
def trace_device(serial: str) -> SafeJSONResponse:
    trace.resolve_serial(serial)
    return read(lambda: trace.device(serial), {}, "device trace")


# ── Lot Genealogy ────────────────────────────────────────────────────────────────────────────────────────────
@router.get("/api/genealogy/search")
def genealogy_search(q: str | None = None) -> SafeJSONResponse:
    return read(lambda: genealogy.search(q), [], "genealogy search")


@router.get("/api/genealogy/{lot_id}")
def genealogy_graph(lot_id: str, direction: str = "both") -> SafeJSONResponse:
    genealogy.check_lot(lot_id)
    if direction not in ("both", "up", "down"):
        from mdt.core.errors import BadRequest

        raise BadRequest("direction must be both, up or down")
    return read(lambda: genealogy.graph(lot_id, direction), {"lot": None, "nodes": [], "edges": []}, "genealogy")


# ── Quality Signals ──────────────────────────────────────────────────────────────────────────────────────────
@router.get("/api/signals/spc/catalog")
def spc_catalog() -> SafeJSONResponse:
    return read(signals.spc_catalog, [], "SPC catalog")


@router.get("/api/signals/spc")
def spc(plant_id: str | None = None, line_id: str | None = None, step: str | None = None,
        parameter: str | None = None) -> SafeJSONResponse:
    return read(lambda: signals.spc(plant_id, line_id, step, parameter),
                {"series": None, "points": [], "violations": [], "lead": None}, "SPC")


@router.get("/api/signals/complaints")
def complaint_signals(only_signals: bool = False) -> SafeJSONResponse:
    return read(lambda: signals.latest_signals(only_signals), [], "complaint signals")


@router.get("/api/signals/complaints/series")
def complaint_series(product_code: str | None = None, failure_mode_code: str | None = None) -> SafeJSONResponse:
    return read(lambda: signals.complaint_series(product_code, failure_mode_code), [], "complaint series")


@router.get("/api/signals/ncr-pareto")
def ncr_pareto(plant_id: str | None = None, product_code: str | None = None) -> SafeJSONResponse:
    return read(lambda: signals.ncr_pareto(plant_id, product_code), {"pareto": [], "monthly": []}, "NCR Pareto")


@router.get("/api/signals/suppliers")
def supplier_quality() -> SafeJSONResponse:
    return read(signals.suppliers, [], "supplier quality")


# ── Predictive Failure ───────────────────────────────────────────────────────────────────────────────────────
@router.get("/api/predictive/summary")
def predictive_summary() -> SafeJSONResponse:
    return read(predictive.summary, {"metrics": [], "importance": [], "lead_time": {"summary": {}, "rows": []},
                                     "distribution": [], "champion": {}}, "predictive summary")


@router.get("/api/predictive/devices")
def predictive_devices(risk_band: str | None = None, product_code: str | None = None,
                       limit: str | None = None, include_failed: str | None = None) -> SafeJSONResponse:
    return read(lambda: predictive.devices(risk_band, product_code, limit, include_failed), [], "at-risk devices")


# ── Pipeline & DQ ────────────────────────────────────────────────────────────────────────────────────────────
@router.get("/api/pipeline/overview")
def pipeline_overview() -> SafeJSONResponse:
    return read(pipeline.overview, {"layers": [], "tables": [], "expectations": [], "quarantine": [], "tests": [],
                                    "last_update": None}, "pipeline overview")


@router.get("/api/pipeline/quarantine")
def pipeline_quarantine(source_table: str | None = None) -> SafeJSONResponse:
    return read(lambda: pipeline.quarantine(source_table), {"source_table": source_table, "rows": []}, "quarantine")
