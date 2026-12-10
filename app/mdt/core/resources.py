"""'Where it runs' — deep links to every platform resource the app uses (``GET /api/platform/resources``).

Built at request time from env (``MDT_*`` from the bundle + ``DATABRICKS_HOST`` / the SDK config host) — never
hard-coded — so another workspace gets its own links. ``build_groups(cfg, host)`` is pure: with a host every item
carries a workspace URL, without one items carry names only. Items whose id is not configured are dropped, never shown
as a broken link. ``groups()`` never raises.
"""
from __future__ import annotations

import logging
from typing import Any
from urllib.parse import quote

from mdt.core.config import settings

log = logging.getLogger("mdt.resources")

LAYER_LABELS = {"bronze": "Bronze · landing (Auto Loader streaming tables)",
                "silver": "Silver · conformed (expectations, SCD2, tokenized PII)",
                "gold": "Gold · data products, ML scores, DQ results", "gov": "Governance · policies, mappings, audit"}
JOB_LABELS = {"setup": "Setup job (generate → pipeline → ML ∥ streaming ∥ governance → Lakebase → verify)",
              "stream_cycle": "Stream-cycle job (+6 h telemetry → pipeline → alerts → Lakebase)",
              "ml_retrain": "ML retrain job (train → score → Lakebase)",
              "gdpr_erasure": "GDPR erasure job (one request → pipeline → Lakebase)"}


def _item(label: str, kind: str, url: str | None, detail: str | None) -> dict[str, Any]:
    return {"label": label, "kind": kind, "url": url, "detail": detail}


def build_groups(cfg: dict[str, Any], host: str | None) -> list[dict[str, Any]]:
    base = host.rstrip("/") if host else None

    def url(path: str) -> str | None:
        return f"{base}{path}" if base else None

    q = lambda v: quote(str(v), safe="")  # noqa: E731
    groups: list[dict[str, Any]] = []
    app = cfg.get("app_name")
    if app:
        groups.append({"group": "Databricks App", "items": [_item("App (FastAPI + React)", "app",
                                                                  url(f"/apps/{q(app)}"), app)]})
    cat = cfg.get("catalog")
    schemas = cfg.get("schemas") or {}
    if cat:
        uc = [_item("Catalog", "catalog", url(f"/explore/data/{q(cat)}"), cat)]
        for layer, schema in schemas.items():
            uc.append(_item(LAYER_LABELS.get(layer, layer), "schema", url(f"/explore/data/{q(cat)}/{q(schema)}"),
                            f"{cat}.{schema}"))
        bronze = schemas.get("bronze")
        if bronze:
            uc.append(_item("Landing volume (SAP · Salesforce · MES · IoT · QMS files)", "volume",
                            url(f"/explore/data/volumes/{q(cat)}/{q(bronze)}/landing"), f"{cat}.{bronze}.landing"))
            uc.append(_item("Checkpoints volume (Structured Streaming state)", "volume",
                            url(f"/explore/data/volumes/{q(cat)}/{q(bronze)}/checkpoints"),
                            f"{cat}.{bronze}.checkpoints"))
        groups.append({"group": "Unity Catalog", "items": uc})
    lf: list[dict[str, Any]] = []
    if cfg.get("pipeline_id"):
        lf.append(_item("Medallion pipeline (Lakeflow Spark Declarative Pipelines, Auto Loader)", "pipeline",
                        url(f"/pipelines/{q(cfg['pipeline_id'])}"), f"{app}-medallion"))
    for key, jid in (cfg.get("jobs") or {}).items():
        if jid:
            lf.append(_item(JOB_LABELS.get(key, key), "job", url(f"/jobs/{q(jid)}"), f"{app}-{key.replace('_', '-')}"))
    if lf:
        groups.append({"group": "Lakeflow (pipeline + jobs)", "items": lf})
    ml: list[dict[str, Any]] = []
    if cfg.get("experiment_id"):
        ml.append(_item("MLflow experiment (failure model runs)", "experiment",
                        url(f"/ml/experiments/{q(cfg['experiment_id'])}"), cfg["experiment_id"]))
    if cat and schemas.get("gold") and cfg.get("model_name"):
        ml.append(_item("UC registered model (alias champion)", "model",
                        url(f"/explore/data/models/{q(cat)}/{q(schemas['gold'])}/device_failure_model"),
                        cfg["model_name"]))
    if ml:
        groups.append({"group": "Machine learning", "items": ml})
    proj = cfg.get("lakebase_project")
    if proj:
        purl = url(f"/lakebase/projects/{q(proj)}")
        lb = [_item("Project", "lakebase", purl, proj)]
        if cfg.get("lakebase_branch"):
            lb.append(_item("Branch · endpoint", "lakebase", purl,
                            f"{cfg['lakebase_branch']} · {cfg.get('lakebase_endpoint_id') or 'primary'}"))
        lb.append(_item("Database · schema (serving copies, live alerts, governed writes)", "lakebase", purl,
                        f"{cfg.get('lakebase_database')} · {cfg.get('lakebase_schema')}"))
        groups.append({"group": "Lakebase", "items": lb})
    wid = cfg.get("warehouse_id")
    if wid:
        groups.append({"group": "SQL warehouse", "items": [
            _item("SQL warehouse (gold fallback reads, UC metadata, policy check)", "warehouse",
                  url(f"/sql/warehouses/{q(wid)}"), wid)]})
    return groups


def current_config() -> dict[str, Any]:
    return {"app_name": settings.app_name, "catalog": settings.catalog,
            "schemas": {lay: settings.layer_schema(lay) for lay in ("bronze", "silver", "gold", "gov")},
            "pipeline_id": settings.pipeline_id, "jobs": settings.jobs(), "experiment_id": settings.experiment_id,
            "model_name": settings.model_name, "warehouse_id": settings.warehouse_id,
            "lakebase_project": settings.lakebase_project, "lakebase_branch": settings.lakebase_branch,
            "lakebase_endpoint_id": settings.lakebase_endpoint_id, "lakebase_database": settings.lakebase_database,
            "lakebase_schema": settings.lakebase_schema}


def groups() -> tuple[list[dict[str, Any]], list[str]]:
    """``(groups, notes)`` for the current request. Never raises."""
    notes: list[str] = []
    try:
        from mdt.core import workspace

        host = workspace.host()
        if not host:
            notes.append("No workspace host (DATABRICKS_HOST) — names without links")
        return build_groups(current_config(), host), notes
    except Exception as e:  # noqa: BLE001
        log.warning("resources failed: %s", e)
        try:
            return build_groups(current_config(), None), [f"Links unavailable ({type(e).__name__})"]
        except Exception as e2:  # noqa: BLE001
            return [], [f"Resources unavailable ({type(e2).__name__})"]
