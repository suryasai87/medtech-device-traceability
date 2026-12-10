"""Device Trace (CONTRACT §10): search by serial prefix / GS1 UDI / lot, and the real-time digital thread of one device.

* :func:`search` — one hot statement (serial prefix ∪ devices built from a lot via ``lot_closure``), ≤ 20 rows.
* :func:`device` — point lookups on the primary-key / declared-filter indexes of the serving copies, run in parallel
  through the read choke point (each dataset falls back on its own), then the timeline is assembled. ``lookup_ms`` is
  the wall time of the whole lookup (cache bypassed, so the badge is honest).

The snapshot tier answers both with the same Python logic over the bundled rows.
"""
from __future__ import annotations

import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from mdt.core import telemetry, tiers, udi
from mdt.core.envelope import unique_notes, worst_source
from mdt.core.errors import BadRequest, NotFound

SEARCH_COLS = ("serial_number", "product_code", "finished_lot_id", "lifecycle_status", "country_code")
SEARCH_LIMIT = 20
HEALTH_DAYS = 30
_TOKEN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._\-/]{0,79}$")


def _like_prefix(text: str) -> str:
    """``LIKE`` pattern for a literal prefix with ``!`` as the escape character (valid in every dialect)."""
    return text.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"


def resolve_query(q: Any) -> dict[str, Any]:
    """``{"kind": "udi"|"text", "serial", "lot", "text", "udi"}`` (400 for an empty / malformed query)."""
    s = str(q or "").strip()
    if len(s) < 2:
        raise BadRequest("q must have at least 2 characters (serial prefix, GS1 UDI or lot id)")
    if len(s) > 200:
        raise BadRequest("q is too long")
    parsed = udi.parse(s)
    if parsed:
        return {"kind": "udi", "serial": parsed["serial"], "lot": parsed["lot"], "text": None, "udi": parsed}
    if not _TOKEN.match(s):
        raise BadRequest("q may contain letters, digits and . _ - / only (or be a GS1 UDI)")
    return {"kind": "text", "serial": None, "lot": None, "text": s.upper(), "udi": None}


def _search_hot(r: dict[str, Any]) -> tiers.HotQuery:
    cols = ", ".join(f"d.{c}" for c in SEARCH_COLS)

    def sql(q: tiers.Sql) -> str:
        conds = []
        if r["kind"] == "udi":
            if r["serial"]:
                conds.append(f"d.serial_number = {q.p(r['serial'])}")
            elif r["lot"]:
                conds.append(f"d.finished_lot_id IN (SELECT c.downstream_lot_id FROM {q.t('lot_closure')} c "
                             f"WHERE c.upstream_lot_id = {q.p(r['lot'])})")
        else:
            conds.append(f"upper(d.serial_number) LIKE {q.p(_like_prefix(r['text']))} ESCAPE '!'")
            conds.append(f"d.finished_lot_id IN (SELECT c.downstream_lot_id FROM {q.t('lot_closure')} c "
                         f"WHERE c.upstream_lot_id = {q.p(r['text'])})")
        where = " OR ".join(f"({c})" for c in conds) if conds else "1 = 0"
        return (f"SELECT {cols} FROM {q.t('device_trace')} d WHERE {where} "
                f"ORDER BY d.serial_number LIMIT {SEARCH_LIMIT}")

    def python(read: Any) -> list[dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        if r["kind"] == "udi" and r["serial"]:
            for d in read("device_trace", {"serial_number": r["serial"]}):
                out[d["serial_number"]] = d
        else:
            lot = r["lot"] if r["kind"] == "udi" else r["text"]
            lots = {c["downstream_lot_id"] for c in read("lot_closure", {"upstream_lot_id": lot})} if lot else set()
            prefix = r["text"] if r["kind"] == "text" else None
            for d in read("device_trace", None):
                sn = str(d.get("serial_number") or "")
                if (prefix and sn.upper().startswith(prefix)) or d.get("finished_lot_id") in lots:
                    out[sn] = d
        rows = [{c: d.get(c) for c in SEARCH_COLS} for _, d in sorted(out.items())]
        return rows[:SEARCH_LIMIT]

    return tiers.HotQuery("trace_search", ("device_trace", "lot_closure"), sql=sql, warehouse=True, python=python)


def search(q: Any) -> tuple[dict[str, Any], str, list[str]]:
    r = resolve_query(q)
    if r["kind"] == "udi" and not r["serial"] and not r["lot"]:
        raise BadRequest("the UDI carries neither a serial (21) nor a lot (10)")
    rows, source, notes, ms = tiers.run_hot(_search_hot(r))
    return {"query": str(q).strip(), "kind": r["kind"], "udi": r["udi"], "results": rows, "ms": ms}, source, notes


# ── one device ───────────────────────────────────────────────────────────────────────────────────────────────
def resolve_serial(serial_or_udi: Any) -> tuple[str, dict[str, Any] | None]:
    s = str(serial_or_udi or "").strip()
    parsed = udi.parse(s)
    if parsed:
        if not parsed["serial"]:
            raise BadRequest("the UDI has no serial number (AI 21) — a device lookup needs the UDI-PI serial")
        return parsed["serial"], parsed
    if not _TOKEN.match(s):
        raise BadRequest("serial must contain letters, digits and . _ - / only (or be a GS1 UDI)")
    return s, None


def _drivers(text: Any) -> list[dict[str, Any]]:
    """``top_drivers`` (JSON array string, CONTRACT §6 #20) → list; malformed → []."""
    if isinstance(text, list):
        return text
    try:
        out = json.loads(text) if text else []
    except (TypeError, ValueError):
        return []
    return out if isinstance(out, list) else []


def timeline(device: dict[str, Any], complaints: list[dict[str, Any]], alerts: list[dict[str, Any]],
             recalls: list[dict[str, Any]], recall_meta: dict[str, dict[str, Any]],
             risk: dict[str, Any] | None) -> list[dict[str, Any]]:
    ev: list[dict[str, Any]] = []

    def add(ts: Any, kind: str, title: str, detail: str = "") -> None:
        if ts:
            ev.append({"ts": str(ts), "kind": kind, "title": title, "detail": detail})

    d = device
    add(d.get("mfg_date"), "MANUFACTURED", f"Built in lot {d.get('finished_lot_id')}",
        f"{d.get('plant_id') or ''} {d.get('line_id') or ''} · final test {d.get('final_test_result') or 'n/a'}".strip())
    add(d.get("ship_date"), "SHIPPED", f"Shipped from {d.get('ship_from_dc') or 'DC'}",
        f"Delivery {d.get('delivery_id') or ''} to {d.get('customer_name') or d.get('customer_id') or ''} "
        f"({d.get('country_code') or ''})".strip())
    add(d.get("install_date"), "INSTALLED", "Installed", f"Account {d.get('install_account_id') or ''}".strip())
    add(d.get("implant_date"), "IMPLANTED", "Implanted", f"Patient {d.get('patient_token') or '(tokenized)'}")
    for a in alerts:
        add(a.get("first_event_ts"), "ALERT", f"{a.get('severity')} alert · {a.get('rule_code')}",
            f"{a.get('event_count')} event(s); metric {a.get('metric_value')} vs threshold {a.get('threshold')}")
    for c in complaints:
        add(c.get("received_date"), "COMPLAINT", f"Complaint {c.get('complaint_id')} · {c.get('failure_mode_code')}",
            f"{c.get('patient_involvement') or ''}{' · reportable' if c.get('reportable') else ''}"
            f"{' · ' + str(c.get('report_type')) if c.get('report_type') not in (None, 'NONE') else ''}")
    for r in recalls:
        meta = recall_meta.get(str(r.get("recall_id"))) or {}
        add(meta.get("initiated_date"), "RECALL", f"{r.get('recall_id')} · {meta.get('classification') or ''}".strip(),
            f"{meta.get('title') or ''} (scope basis {r.get('scope_basis')})".strip())
    if risk and risk.get("first_high_risk_week"):
        add(risk.get("first_high_risk_week"), "RISK", "Predicted HIGH failure risk",
            f"score {risk.get('risk_score')} · model v{risk.get('model_version')}")
    add(d.get("last_telemetry_ts"), "TELEMETRY", "Last telemetry", f"health {d.get('health_status') or 'n/a'}")
    return sorted(ev, key=lambda e: (e["ts"][:19], e["kind"]))


def device(serial_or_udi: Any) -> tuple[dict[str, Any], str, list[str]]:
    t0 = time.perf_counter()
    serial, parsed = resolve_serial(serial_or_udi)
    by_serial = {"device_trace": "device", "failure_risk": "risk", "complaints": "complaints",
                 "device_health_daily": "health", "recall_affected_devices": "recalls"}
    results: dict[str, tuple[list[dict[str, Any]], str, list[str]]] = {}
    with ThreadPoolExecutor(max_workers=6, thread_name_prefix="mdt-trace") as pool:
        futs = {name: pool.submit(tiers.select, name, {"serial_number": serial}, fresh=True) for name in by_serial}
        f_alerts = pool.submit(telemetry.alerts, status="all", serial=serial, limit=200)
        f_recalls = pool.submit(tiers.read_dataset, "recall_summary")
        for name, f in futs.items():
            results[name] = f.result()
        alerts_payload, a_src, a_notes = f_alerts.result()
        recall_rows, r_src, r_notes = f_recalls.result()
    dev_rows = results["device_trace"][0]
    if not dev_rows:
        raise NotFound(f"no device with serial {serial!r}"
                       + (f" ({'; '.join(results['device_trace'][2])})" if results["device_trace"][2] else ""))
    dev = dev_rows[0]
    lot_id = dev.get("finished_lot_id")
    with ThreadPoolExecutor(max_workers=2, thread_name_prefix="mdt-trace-lot") as pool:
        f_lot = pool.submit(tiers.select, "lot_summary", {"lot_id": lot_id}, fresh=True)
        f_up = pool.submit(tiers.select, "lot_closure", {"downstream_lot_id": lot_id}, fresh=True)
        lot_rows, l_src, l_notes = f_lot.result()
        up_rows, u_src, u_notes = f_up.result()
    summaries, s_src, s_notes = tiers.read_dataset("lot_summary")
    by_lot = {s.get("lot_id"): s for s in summaries}
    upstream = []
    for c in sorted(up_rows, key=lambda r: (r.get("depth") or 0, str(r.get("upstream_lot_id")))):
        s = by_lot.get(c.get("upstream_lot_id")) or {}
        upstream.append({**c, "material_desc": s.get("material_desc"), "supplier_name": s.get("supplier_name"),
                         "coa_status": s.get("coa_status"), "batch_status": s.get("batch_status"),
                         "ncr_count": s.get("ncr_count")})
    risk = (results["failure_risk"][0] or [None])[0]
    if risk is not None:
        risk = {**risk, "drivers": _drivers(risk.get("top_drivers"))}
    health = sorted(results["device_health_daily"][0], key=lambda r: str(r.get("day")))[-HEALTH_DAYS:]
    complaints = sorted(results["complaints"][0], key=lambda r: str(r.get("received_date")))
    recalls = results["recall_affected_devices"][0]
    recall_meta = {str(r.get("recall_id")): r for r in recall_rows}
    alerts = alerts_payload.get("alerts", [])
    notes: list[str] = []
    if parsed:
        if dev.get("udi_di") and parsed["di"] != dev.get("udi_di"):
            notes.append(f"UDI-DI {parsed['di']} does not match the device's registered UDI-DI {dev.get('udi_di')}")
        if not parsed["di_valid"]:
            notes.append(f"UDI-DI {parsed['di']} fails the GS1 check digit")
    sources = [results[n][1] for n in by_serial] + [a_src, r_src, l_src, u_src, s_src]
    for n in by_serial:
        notes += [f"{n}: {x}" for x in results[n][2]]
    notes += [f"alerts: {x}" for x in a_notes] + [f"recall_summary: {x}" for x in r_notes]
    notes += [f"lot_summary: {x}" for x in l_notes + s_notes] + [f"lot_closure: {x}" for x in u_notes]
    payload = {
        "device": dev, "udi": parsed, "risk": risk, "lot": (lot_rows or [None])[0], "upstream": upstream,
        "complaints": complaints, "alerts": alerts, "health": health,
        "recalls": [{**r, **{k: (recall_meta.get(str(r.get("recall_id"))) or {}).get(k)
                             for k in ("title", "classification", "action_type", "status", "initiated_date")}}
                    for r in recalls],
        "timeline": timeline(dev, complaints, alerts, recalls, recall_meta, risk),
        "lookup_ms": round((time.perf_counter() - t0) * 1000.0, 1),
    }
    return payload, worst_source(sources), unique_notes(notes)
