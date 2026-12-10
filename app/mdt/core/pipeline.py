"""Pipeline & Data Quality (CONTRACT §10).

* ``overview`` — gold DQ products written by ``verify`` (table inventory, expectation results from the published
  pipeline event log, DQ / truth / contract tests) + the quarantine summary, and the medallion pipeline's latest update
  from the Pipelines API when ``MDT_PIPELINE_ID`` is set.
* ``quarantine(source_table)`` — the newest ≤ 50 rejected records of ``<silver>.silver_quarantine`` read through the
  SQL warehouse ONLY (rejected raw records are never copied to Lakebase or the snapshot). ``record_json`` is masked
  here before it leaves the app: PII keys (names, email, phone, address, MRN, initials, surgeon, birth year) and any
  email- / phone-shaped value are replaced — quarantined rows predate tokenization.
"""
from __future__ import annotations

import json
import re
import threading
import time
from typing import Any

from mdt.core import tiers
from mdt.core.config import ident, settings
from mdt.core.envelope import unique_notes, worst_source
from mdt.core.errors import BadRequest

LAYER_ORDER = ("bronze", "silver", "gold", "gov")
QUARANTINE_LIMIT = 50
_TABLE = re.compile(r"^[A-Za-z0-9_.]{1,128}$")
PII_KEY = re.compile(r"(first_?name|last_?name|^name$|name1|email|smtp|phone|telf|mobile|street|stras|address|"
                     r"pstlz|postal|zip|mrn|initials|surgeon|birth|dob|patient_name|contact_name)", re.I)
EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
PHONE = re.compile(r"\+?\d[\d\s().\-]{7,}\d")
MASK = "***"
_pl_lock = threading.Lock()
_pl_cache: dict[str, tuple[float, Any, str | None]] = {}


def mask_value(v: Any) -> Any:
    if isinstance(v, str):
        return PHONE.sub(MASK, EMAIL.sub(MASK, v))
    return v


def mask_record(obj: Any) -> Any:
    """Recursively mask PII keys and email/phone-shaped values."""
    if isinstance(obj, dict):
        return {k: (MASK if PII_KEY.search(str(k)) and obj[k] not in (None, "") else mask_record(v))
                for k, v in obj.items()}
    if isinstance(obj, list):
        return [mask_record(x) for x in obj]
    return mask_value(obj)


def mask_json_text(text: Any) -> Any:
    if text is None:
        return None
    try:
        return mask_record(json.loads(text))
    except (TypeError, ValueError):
        return mask_value(str(text))


def _layer(r: dict[str, Any]) -> str:
    lay = str(r.get("layer") or "").lower()
    if lay:
        return lay
    name = str(r.get("full_name") or "")
    for layer in LAYER_ORDER:
        if f".{settings.layer_schema(layer)}." in f".{name}":
            return layer
    return "other"


def pipeline_state() -> tuple[dict[str, Any] | None, str | None]:
    """Latest update of the medallion pipeline (Pipelines API, cached 30 s). Never raises."""
    pid = settings.pipeline_id
    if not pid:
        return None, None
    with _pl_lock:
        hit = _pl_cache.get(pid)
        if hit and time.time() - hit[0] < 30:
            return hit[1], hit[2]
    try:
        from mdt.core import workspace

        p = workspace.client().pipelines.get(pipeline_id=pid)
        ups = list(getattr(p, "latest_updates", None) or [])
        u = ups[0] if ups else None
        val = {"pipeline_id": pid, "name": getattr(p, "name", None),
               "state": str(getattr(getattr(p, "state", None), "value", getattr(p, "state", "")) or "") or None,
               "latest_update": {"update_id": getattr(u, "update_id", None),
                                 "state": str(getattr(getattr(u, "state", None), "value", "") or "") or None,
                                 "creation_time": getattr(u, "creation_time", None)} if u else None}
        note = None
    except Exception as e:  # noqa: BLE001
        val, note = None, f"Pipeline state unavailable ({type(e).__name__})"
    with _pl_lock:
        _pl_cache[pid] = (time.time(), val, note)
    return val, note


def overview() -> tuple[dict[str, Any], str, list[str]]:
    inv, s1, n1 = tiers.read_dataset("table_inventory")
    exp, s2, n2 = tiers.read_dataset("dq_expectations")
    quar, s3, n3 = tiers.read_dataset("dq_quarantine_summary")
    tests, s4, n4 = tiers.read_dataset("dq_tests")
    layers: dict[str, dict[str, Any]] = {}
    for r in inv:
        lay = _layer(r)
        a = layers.setdefault(lay, {"layer": lay, "tables": 0, "rows": 0})
        a["tables"] += 1
        a["rows"] += int(r.get("rows") or 0)
    ordered = sorted(layers.values(), key=lambda a: (LAYER_ORDER.index(a["layer"]) if a["layer"] in LAYER_ORDER
                                                     else 9, a["layer"]))
    latest_exp: dict[tuple, dict[str, Any]] = {}
    for r in exp:
        k = (r.get("dataset"), r.get("expectation"))
        if k not in latest_exp or str(r.get("update_ts")) > str(latest_exp[k].get("update_ts")):
            latest_exp[k] = r
    expectations = sorted(latest_exp.values(), key=lambda r: (r.get("pass_rate") if r.get("pass_rate") is not None
                                                              else 1.0, str(r.get("dataset")), str(r.get("expectation"))))
    last_run = max((str(t.get("run_ts")) for t in tests if t.get("run_ts")), default=None)
    latest_tests = [t for t in tests if str(t.get("run_ts")) == last_run] if last_run else tests
    summary: dict[str, int] = {}
    for t in latest_tests:
        summary[str(t.get("status"))] = summary.get(str(t.get("status")), 0) + 1
    last_update = max((str(r.get("update_ts")) for r in exp if r.get("update_ts")), default=None)
    pl, pl_note = pipeline_state()
    payload = {"layers": ordered,
               "tables": sorted(inv, key=lambda r: (LAYER_ORDER.index(_layer(r)) if _layer(r) in LAYER_ORDER else 9,
                                                    str(r.get("full_name")))),
               "expectations": expectations,
               "quarantine": sorted(quar, key=lambda r: (-(r.get("rejected_records") or 0), str(r.get("source_table")),
                                                         str(r.get("rule_name")))),
               "tests": sorted(latest_tests, key=lambda t: ({"FAIL": 0, "WARN": 1}.get(str(t.get("status")), 2),
                                                            str(t.get("category")), str(t.get("test_id")))),
               "test_summary": summary, "last_test_run": last_run, "last_update": last_update, "pipeline": pl}
    return payload, worst_source([s1, s2, s3, s4]), unique_notes([*n1, *n2, *n3, *n4, *([pl_note] if pl_note else [])])


def quarantine(source_table: Any) -> tuple[dict[str, Any], str, list[str]]:
    """Warehouse only. Never raises for warehouse failures (empty + note)."""
    st = str(source_table or "").strip()
    if not _TABLE.match(st):
        raise BadRequest("source_table is required (a table name from the quarantine summary)")
    from mdt.core import warehouse

    sql = (f"SELECT source_table, rule_name, record_json, _ingest_file, CAST(quarantined_at AS STRING) AS quarantined_at "
           f"FROM `{ident(settings.catalog)}`.`{ident(settings.layer_schema('silver'))}`.`silver_quarantine` "
           f"WHERE source_table = :st ORDER BY quarantined_at DESC LIMIT {QUARANTINE_LIMIT}")
    try:
        cols, rows = warehouse.query(sql, [warehouse.param("st", st)], timeout_s=40)
    except warehouse.WarehouseError as e:
        return {"source_table": st, "rows": []}, "warehouse", [f"silver_quarantine: {e.detail}"]
    except Exception as e:  # noqa: BLE001 - warehouse-only read: degrade, never 500
        detail = getattr(e, "detail", None) or f"{type(e).__name__}"
        return {"source_table": st, "rows": []}, "snapshot", [f"Quarantine is read from the SQL warehouse only, which "
                                                              f"is unavailable: {detail}"]
    names = [c[0] for c in cols]
    out = []
    for r in rows:
        d = dict(zip(names, r))
        d["record"] = mask_json_text(d.pop("record_json", None))
        out.append(d)
    return {"source_table": st, "rows": out, "masked": True}, "warehouse", []
