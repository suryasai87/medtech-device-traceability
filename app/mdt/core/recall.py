"""Recall Impact (CONTRACT §10): recall list / detail and the genealogy blast-radius simulator.

``simulate(lot_ids)`` is ONE hot statement — the finished lots downstream of the trigger lots
(``lot_closure.upstream_lot_id IN (…) AND downstream_material_type = 'FERT'``; the depth-0 self row makes a finished
trigger lot count too) ``LEFT JOIN device_trace`` — on Lakebase (``serving_*``), else on the warehouse (gold), else in
Python over the bundled snapshot. The same Python aggregation (:func:`aggregate`) turns the device rows into the
payload on every tier, so the numbers cannot differ by tier. ``compute_ms`` = statement + aggregation, ``sql_ms`` =
the statement alone. Investigations snapshot exactly this result (``recall_investigation_device`` + ``scope``).
"""
from __future__ import annotations

import hashlib
import re
import time
from typing import Any

from mdt.core import tiers
from mdt.core.envelope import unique_notes, worst_source
from mdt.core.errors import BadRequest, NotFound

MAX_LOTS = 50
DEVICE_LIMIT = 500
TOP_CUSTOMERS = 50
_LOT = re.compile(r"^[A-Z0-9][A-Z0-9._\-]{0,63}$")
_RECALL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._\-]{0,63}$")
DEVICE_COLS = ("serial_number", "product_code", "finished_lot_id", "lifecycle_status", "customer_id", "customer_name",
               "country_code", "region", "install_account_id", "patient_token", "complaint_count")
STATUS_ORDER = ("IN_DC", "SHIPPED", "INSTALLED", "IMPLANTED", "RETURNED", "SCRAPPED")


def check_lots(value: Any) -> list[str]:
    if isinstance(value, str):
        value = [p for p in re.split(r"[\s,;]+", value) if p]
    if not isinstance(value, list) or not value:
        raise BadRequest("lot_ids must be a non-empty list of lot ids")
    if len(value) > MAX_LOTS:
        raise BadRequest(f"at most {MAX_LOTS} lot ids")
    out: list[str] = []
    for v in value:
        s = str(v or "").strip().upper()
        if not _LOT.match(s):
            raise BadRequest(f"invalid lot id {str(v)[:40]!r}")
        if s not in out:
            out.append(s)
    return out


def scope_hash(serials: list[str]) -> str:
    """sha256 of the sorted, newline-joined serial list (CONTRACT §8) — what an e-signature binds to."""
    return hashlib.sha256("\n".join(sorted(set(serials))).encode("utf-8")).hexdigest()


def _hot(lots: list[str]) -> tiers.HotQuery:
    cols = ", ".join(f"d.{c}" for c in DEVICE_COLS)

    def sql(q: tiers.Sql) -> str:
        return (f"WITH fl AS (SELECT DISTINCT c.downstream_lot_id AS lot_id, c.downstream_product_code AS fl_product "
                f"FROM {q.t('lot_closure')} c WHERE {q.isin('c.upstream_lot_id', lots)} "
                f"AND c.downstream_material_type = {q.p('FERT')}) "
                f"SELECT fl.lot_id AS fl_lot_id, fl.fl_product AS fl_product, {cols} "
                f"FROM fl LEFT JOIN {q.t('device_trace')} d ON d.finished_lot_id = fl.lot_id "
                "ORDER BY fl.lot_id, d.serial_number")

    def python(read: Any) -> list[dict[str, Any]]:
        fls: dict[str, Any] = {}
        for lot in lots:
            for c in read("lot_closure", {"upstream_lot_id": lot}):
                if c.get("downstream_material_type") == "FERT":
                    fls.setdefault(c["downstream_lot_id"], c.get("downstream_product_code"))
        out = []
        for fl, product in sorted(fls.items()):
            devs = sorted(read("device_trace", {"finished_lot_id": fl}), key=lambda d: str(d.get("serial_number")))
            if not devs:
                out.append({"fl_lot_id": fl, "fl_product": product, **{c: None for c in DEVICE_COLS}})
            for d in devs:
                out.append({"fl_lot_id": fl, "fl_product": product, **{c: d.get(c) for c in DEVICE_COLS}})
        return out

    return tiers.HotQuery("recall_simulate", ("lot_closure", "device_trace"), sql=sql, python=python,
                          types={"fl_lot_id": "STRING", "fl_product": "STRING"})


def _count(rows: list[dict[str, Any]], *keys: str) -> list[dict[str, Any]]:
    acc: dict[tuple, int] = {}
    for r in rows:
        k = tuple(r.get(x) for x in keys)
        acc[k] = acc.get(k, 0) + 1
    return [dict(zip(keys, k), units=n) for k, n in acc.items()]


def by_status(devices: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = _count(devices, "lifecycle_status")
    rank = {s: i for i, s in enumerate(STATUS_ORDER)}
    return sorted(rows, key=lambda r: (rank.get(str(r["lifecycle_status"]), 99), str(r["lifecycle_status"])))


def by_country(devices: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(_count(devices, "country_code", "region"), key=lambda r: (-r["units"], str(r["country_code"])))


def by_customer(devices: list[dict[str, Any]], top: int = TOP_CUSTOMERS) -> list[dict[str, Any]]:
    acc: dict[Any, dict[str, Any]] = {}
    for d in devices:
        cid = d.get("customer_id")
        if cid is None:
            continue
        a = acc.setdefault(cid, {"customer_id": cid, "customer_name": d.get("customer_name"),
                                 "country_code": d.get("country_code"), "units": 0, "installed": 0, "implanted": 0,
                                 "patients": set()})
        a["units"] += 1
        a["installed"] += d.get("lifecycle_status") == "INSTALLED"
        a["implanted"] += d.get("lifecycle_status") == "IMPLANTED"
        if d.get("patient_token"):
            a["patients"].add(d["patient_token"])
    rows = [{**a, "patients": len(a["patients"])} for a in acc.values()]
    return sorted(rows, key=lambda r: (-r["units"], str(r["customer_id"])))[:top]


def aggregate(rows: list[dict[str, Any]], lots: list[str]) -> dict[str, Any]:
    """Device rows (one per device, plus one null-device row per finished lot without devices) → the payload."""
    fls: dict[str, dict[str, Any]] = {}
    devices: list[dict[str, Any]] = []
    seen: set[str] = set()
    for r in rows:
        fl = fls.setdefault(r["fl_lot_id"], {"lot_id": r["fl_lot_id"], "product_code": r.get("fl_product"),
                                             "units": 0})
        sn = r.get("serial_number")
        if sn is None or sn in seen:
            continue
        seen.add(sn)
        fl["units"] += 1
        devices.append({c: r.get(c) for c in DEVICE_COLS})
    devices.sort(key=lambda d: str(d["serial_number"]))
    return {
        "trigger_lots": lots,
        "finished_lots": sorted(fls.values(), key=lambda f: str(f["lot_id"])),
        "units": len(devices),
        "by_status": by_status(devices),
        "by_country": by_country(devices),
        "by_product": sorted(_count(devices, "product_code"), key=lambda r: (-r["units"], str(r["product_code"]))),
        "customers": len({d["customer_id"] for d in devices if d.get("customer_id")}),
        "countries": len({d["country_code"] for d in devices if d.get("country_code")}),
        "patients": len({d["patient_token"] for d in devices if d.get("patient_token")}),
        "complaints": sum(int(d.get("complaint_count") or 0) for d in devices),
        "devices": devices[:DEVICE_LIMIT],
        "devices_truncated": len(devices) > DEVICE_LIMIT,
        "scope_hash": scope_hash([d["serial_number"] for d in devices]),
    }


def compute(lots: list[str]) -> tuple[dict[str, Any], list[dict[str, Any]], str, list[str]]:
    """``(payload, all device rows, source, notes)`` — investigations need every device, not the first 500."""
    t0 = time.perf_counter()
    rows, src, notes, sql_ms = tiers.run_hot(_hot(lots))
    payload = aggregate(rows, lots)
    seen: set[str] = set()
    every = []
    for r in rows:
        sn = r.get("serial_number")
        if sn is not None and sn not in seen:
            seen.add(sn)
            every.append({c: r.get(c) for c in DEVICE_COLS})
    payload["compute_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)
    payload["sql_ms"] = sql_ms
    extra = [] if payload["finished_lots"] else ["No finished lots are downstream of these lots in the genealogy"]
    return payload, every, src, unique_notes([*notes, *extra])


def simulate(body: dict[str, Any]) -> tuple[dict[str, Any], str, list[str]]:
    lots = check_lots(body.get("lot_ids"))
    payload, _, src, notes = compute(lots)
    return payload, src, notes


# ── recalls from QMS (gold) ──────────────────────────────────────────────────────────────────────────────────
def listing() -> tuple[list[dict[str, Any]], str, list[str]]:
    rows, src, notes = tiers.read_dataset("recall_summary")
    return sorted(rows, key=lambda r: (str(r.get("initiated_date") or ""), str(r.get("recall_id"))),
                  reverse=True), src, notes


def detail(recall_id: Any) -> tuple[dict[str, Any], str, list[str]]:
    rid = str(recall_id or "").strip()
    if not _RECALL.match(rid):
        raise BadRequest("invalid recall id")
    summary, s1, n1 = tiers.select("recall_summary", {"recall_id": rid})
    if not summary:
        raise NotFound(f"no recall {rid!r}" + (f" ({'; '.join(n1)})" if n1 else ""))
    scope, s2, n2 = tiers.select("recall_scope", {"recall_id": rid})
    devices, s3, n3 = tiers.select("recall_affected_devices", {"recall_id": rid})
    devices = sorted(devices, key=lambda d: (bool(d.get("in_qms_scope")), str(d.get("serial_number"))))
    scope = sorted(scope, key=lambda r: (str(r.get("scope_gap")) == "MATCH", str(r.get("lot_id"))))
    missed = [r for r in scope if r.get("scope_gap") == "MISSED_BY_QMS"]
    over = [r for r in scope if r.get("scope_gap") == "OVER_SCOPED"]
    gap = {"missed_lots": [r.get("lot_id") for r in missed], "over_scoped_lots": [r.get("lot_id") for r in over],
           "units_missed": sum(int(r.get("units") or 0) for r in missed),
           "units_in_field_missed": sum(int(r.get("units_in_field") or 0) for r in missed),
           "devices_outside_qms_scope": sum(1 for d in devices if d.get("in_qms_scope") is False)}
    payload = {"summary": summary[0], "scope": scope, "scope_gap": gap, "by_status": by_status(devices),
               "by_country": by_country(devices), "by_customer": by_customer(devices),
               "devices": devices[:DEVICE_LIMIT], "devices_total": len(devices),
               "patients": len({d["patient_token"] for d in devices if d.get("patient_token")})}
    return payload, worst_source([s1, s2, s3]), unique_notes([*n1, *n2, *n3])
