"""Live Telemetry (CONTRACT §10): alert feed with triage state, alert triage writes, stream progress, "+6 h" tick.

Alert feed tiers:

1. **Lakebase** — ``live_device_alerts`` (upserted by the Structured Streaming job) ``LEFT JOIN`` the latest
   ``alert_triage`` row per alert (``ROW_NUMBER() OVER (PARTITION BY alert_id ORDER BY at DESC)``), filtered, sorted
   and limited in SQL.
2. **Warehouse / snapshot** — the gold ``device_health_alerts`` rows of that tier; the latest triage per alert is merged
   from the store when it is reachable (else every alert shows as untriaged, with a note), then the same filter /
   sort / limit run in Python.

Triage states: no decision → ``OPEN``; ``ACKNOWLEDGE`` → ``ACKNOWLEDGED`` (still open); ``ESCALATE_COMPLAINT`` →
``ESCALATED`` and ``DISMISS_FALSE_POSITIVE`` → ``DISMISSED`` (closed). Triage is recorded only in the app's Lakebase
tables — escalation is a proposal for QMS complaint intake; nothing is written to the QMS.
"""
from __future__ import annotations

import re
from typing import Any

from mdt.core import jobs, store, tiers
from mdt.core.envelope import unique_notes, worst_source
from mdt.core.errors import BadRequest, Conflict, NotFound, Unavailable
from mdt.core.identity import Actor, require_signed_in

DECISIONS = ("ACKNOWLEDGE", "ESCALATE_COMPLAINT", "DISMISS_FALSE_POSITIVE")
CLOSING = ("ESCALATE_COMPLAINT", "DISMISS_FALSE_POSITIVE")
STATE = {"ACKNOWLEDGE": "ACKNOWLEDGED", "ESCALATE_COMPLAINT": "ESCALATED", "DISMISS_FALSE_POSITIVE": "DISMISSED"}
OPEN_STATES = ("OPEN", "ACKNOWLEDGED")
SEVERITIES = ("HIGH", "MEDIUM", "LOW")
SEV_RANK = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}
ALERT_COLS = store.ALERT_COLS
TRIAGE_OUT = ("triage_state", "triage_decision", "triage_note", "triage_actor", "triage_at")
TRIAGE_TYPES = {"triage_state": "STRING", "triage_decision": "STRING", "triage_note": "STRING",
                "triage_actor": "STRING", "triage_at": "TIMESTAMP", "n": "BIGINT"}
DEFAULT_LIMIT, MAX_LIMIT = 200, 2000
_ID = re.compile(r"^[A-Za-z0-9_\-:.]{1,128}$")
_STATE_SQL = ("CASE t.decision WHEN 'ACKNOWLEDGE' THEN 'ACKNOWLEDGED' WHEN 'ESCALATE_COMPLAINT' THEN 'ESCALATED' "
              "WHEN 'DISMISS_FALSE_POSITIVE' THEN 'DISMISSED' ELSE 'OPEN' END")


def _filters(status: Any, severity: Any, product_code: Any, serial: Any, limit: Any) -> dict[str, Any]:
    st = str(status or "open").strip().lower()
    if st not in ("open", "all"):
        raise BadRequest("status must be open or all")
    sev = str(severity).strip().upper() if severity not in (None, "") else None
    if sev and sev not in SEVERITIES:
        raise BadRequest(f"severity must be one of {', '.join(SEVERITIES)}")
    pc = str(product_code).strip().upper() if product_code not in (None, "") else None
    if pc and not _ID.match(pc):
        raise BadRequest("invalid product_code")
    sn = str(serial).strip() if serial not in (None, "") else None
    if sn and not _ID.match(sn):
        raise BadRequest("invalid serial")
    try:
        lim = int(limit) if limit not in (None, "") else DEFAULT_LIMIT
    except (TypeError, ValueError) as e:
        raise BadRequest("limit must be an integer") from e
    if lim < 1 or lim > MAX_LIMIT:
        raise BadRequest(f"limit must be between 1 and {MAX_LIMIT}")
    return {"status": st, "severity": sev, "product_code": pc, "serial_number": sn, "limit": lim}


def _triage_cte(q: tiers.Sql) -> str:
    return (f"WITH t AS (SELECT alert_id, decision, note, actor, at, ROW_NUMBER() OVER (PARTITION BY alert_id "
            f"ORDER BY at DESC, triage_id) AS rn FROM {q.ops('alert_triage')}) ")


def _where(q: tiers.Sql, f: dict[str, Any]) -> str:
    conds = ["1 = 1"]
    for col in ("severity", "product_code", "serial_number"):
        if f[col]:
            conds.append(f"a.{col} = {q.p(f[col])}")
    if f["status"] == "open":
        conds.append("(t.decision IS NULL OR t.decision = 'ACKNOWLEDGE')")
    return " AND ".join(conds)


def _merge_triage(hq: tiers.HotQuery, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Gold alert rows → rows with the latest triage from the store (or untriaged + a note)."""
    latest: dict[str, dict[str, Any]] = {}
    try:
        s = store.get()
        s.require()
        latest = s.latest_triage_map([str(r["alert_id"]) for r in rows])
    except Unavailable as e:
        hq.notes.append(f"Triage state unavailable — every alert shows as untriaged ({e.detail})")
    out = []
    for r in rows:
        t = latest.get(str(r.get("alert_id")))
        dec = t.get("decision") if t else None
        out.append({**{c: r.get(c) for c in ALERT_COLS}, "triage_state": STATE.get(dec, "OPEN"),
                    "triage_decision": dec, "triage_note": t.get("note") if t else None,
                    "triage_actor": t.get("actor") if t else None,
                    "triage_at": tiers.coerce(t.get("at"), "TIMESTAMP") if t else None})
    return out


def sort_alerts(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = sorted(rows, key=lambda r: str(r.get("alert_id") or ""))
    out = sorted(out, key=lambda r: (r.get("last_event_ts") is not None, str(r.get("last_event_ts") or "")),
                 reverse=True)
    return sorted(out, key=lambda r: SEV_RANK.get(str(r.get("severity")), 3))


def _rows_hot(f: dict[str, Any]) -> tiers.HotQuery:
    cols = ", ".join(f"a.{c}" for c in ALERT_COLS)

    def lakebase(q: tiers.Sql) -> str:
        return (_triage_cte(q)
                + f"SELECT {cols}, {_STATE_SQL} AS triage_state, t.decision AS triage_decision, t.note AS triage_note, "
                  f"t.actor AS triage_actor, t.at AS triage_at FROM {q.ops(store.LIVE_TABLE)} a "
                  f"LEFT JOIN t ON t.alert_id = a.alert_id AND t.rn = 1 WHERE {_where(q, f)} "
                  "ORDER BY CASE a.severity WHEN 'HIGH' THEN 0 WHEN 'MEDIUM' THEN 1 WHEN 'LOW' THEN 2 ELSE 3 END, "
                  f"a.last_event_ts DESC NULLS LAST, a.alert_id LIMIT {int(f['limit'])}")

    def python(read: Any) -> list[dict[str, Any]]:
        eq = {c: f[c] for c in ("severity", "product_code", "serial_number") if f[c]}
        rows = _merge_triage(hq, read("health_alerts", eq))
        if f["status"] == "open":
            rows = [r for r in rows if r["triage_state"] in OPEN_STATES]
        return sort_alerts(rows)[: f["limit"]]

    hq = tiers.HotQuery("alerts", ("health_alerts",), lakebase=lakebase, warehouse="python", python=python,
                        types=TRIAGE_TYPES, lakebase_datasets=())
    return hq


def _counts_hot(f: dict[str, Any]) -> tiers.HotQuery:
    def lakebase(q: tiers.Sql) -> str:
        base = dict(f, status="all")
        return (_triage_cte(q)
                + f"SELECT a.severity, a.rule_code, a.product_code, {_STATE_SQL} AS triage_state, COUNT(*) AS n "
                  f"FROM {q.ops(store.LIVE_TABLE)} a LEFT JOIN t ON t.alert_id = a.alert_id AND t.rn = 1 "
                  f"WHERE {_where(q, base)} GROUP BY a.severity, a.rule_code, a.product_code, {_STATE_SQL}")

    def python(read: Any) -> list[dict[str, Any]]:
        eq = {c: f[c] for c in ("severity", "product_code", "serial_number") if f[c]}
        acc: dict[tuple, int] = {}
        for r in _merge_triage(hq, read("health_alerts", eq)):
            k = (r.get("severity"), r.get("rule_code"), r.get("product_code"), r["triage_state"])
            acc[k] = acc.get(k, 0) + 1
        return [{"severity": k[0], "rule_code": k[1], "product_code": k[2], "triage_state": k[3], "n": n}
                for k, n in acc.items()]

    hq = tiers.HotQuery("alert_counts", ("health_alerts",), lakebase=lakebase, warehouse="python", python=python,
                        types=TRIAGE_TYPES, lakebase_datasets=())
    return hq


def summarize(groups: list[dict[str, Any]]) -> dict[str, Any]:
    def tally(key: str, only_open: bool) -> dict[str, int]:
        out: dict[str, int] = {}
        for g in groups:
            if only_open and g["triage_state"] not in OPEN_STATES:
                continue
            out[str(g.get(key))] = out.get(str(g.get(key)), 0) + int(g.get("n") or 0)
        return dict(sorted(out.items()))
    total = sum(int(g.get("n") or 0) for g in groups)
    open_n = sum(int(g.get("n") or 0) for g in groups if g["triage_state"] in OPEN_STATES)
    return {"total": total, "open": open_n, "by_state": tally("triage_state", False),
            "open_by_severity": tally("severity", True), "open_by_rule": tally("rule_code", True),
            "open_by_product": tally("product_code", True)}


def alerts(status: Any = "open", severity: Any = None, product_code: Any = None, serial: Any = None,
           limit: Any = None) -> tuple[dict[str, Any], str, list[str]]:
    f = _filters(status, severity, product_code, serial, limit)
    rows, src, notes, ms = tiers.run_hot(_rows_hot(f))
    groups, src2, notes2, _ = tiers.run_hot(_counts_hot(f))
    payload = {"alerts": rows, "counts": summarize(groups), "filters": f,
               "live_table": src == "lakebase", "ms": ms}
    return payload, worst_source([src, src2]), unique_notes([*notes, *notes2])


def open_alert_count() -> tuple[int, str, list[str]]:
    groups, src, notes, _ = tiers.run_hot(_counts_hot(_filters("all", None, None, None, None)))
    return summarize(groups)["open"], src, notes


# ── triage (governed write) ──────────────────────────────────────────────────────────────────────────────────
def triage(a: Actor, alert_id: Any, body: dict[str, Any]) -> dict[str, Any]:
    """400 → 503 → 403 → 404 → 409. One transaction: advisory lock on the alert → existence in
    ``live_device_alerts`` → latest decision (a closed alert or a repeated decision is a 409) → insert → audit."""
    aid = str(alert_id or "").strip()
    if not _ID.match(aid):
        raise BadRequest("invalid alert_id")
    decision = str(body.get("decision") or "").strip().upper()
    if decision not in DECISIONS:
        raise BadRequest(f"decision must be one of {', '.join(DECISIONS)}")
    note = body.get("note")
    if note is not None and not isinstance(note, str):
        raise BadRequest("note must be a string")
    note = (note or "").strip() or None
    if note and len(note) > 2000:
        raise BadRequest("note must be at most 2000 characters")
    if decision == "DISMISS_FALSE_POSITIVE" and not note:
        raise BadRequest("dismissing an alert as a false positive needs a note (the justification is audited)")
    s = store.get()
    s.require()
    require_signed_in(a)
    with s.transaction() as tx:
        tx.lock(f"triage:{aid}")
        alert = tx.alert(aid)
        if alert is None:
            raise NotFound(f"no live alert {aid}")
        last = tx.latest_triage(aid)
        if last and last.get("decision") in CLOSING:
            raise Conflict(f"alert {aid} is already {STATE[last['decision']].lower()}", code="alert_closed",
                           existing=last)
        if last and last.get("decision") == decision:
            raise Conflict(f"alert {aid} is already {STATE[decision].lower()}", code="duplicate_decision",
                           existing=last)
        row = tx.insert_triage(aid, decision, note, a.email)
        tx.audit(a.email, f"alert.triage.{decision.lower()}", aid,
                 {"triage_id": row.get("triage_id"), "decision": decision, "note": (note or "")[:500],
                  "serial_number": alert.get("serial_number"), "rule_code": alert.get("rule_code"),
                  "severity": alert.get("severity")})
    return {"triage": row, "alert_id": aid, "triage_state": STATE[decision],
            "note": "Recorded in the app's Lakebase only; QMS complaint intake is a separate system of record "
                    "(never written by this app)." if decision == "ESCALATE_COMPLAINT" else None}


# ── stream status + tick ─────────────────────────────────────────────────────────────────────────────────────
def stream() -> tuple[dict[str, Any], str, list[str]]:
    rows, src, notes = tiers.read_dataset("stream_progress")
    rows = sorted(rows, key=lambda r: (str(r.get("processed_at") or ""), r.get("batch_id") or 0), reverse=True)
    last_ts = max((str(r["max_event_ts"]) for r in rows if r.get("max_event_ts")), default=None)
    lat = [float(r["latency_sec"]) for r in rows[:20] if isinstance(r.get("latency_sec"), (int, float))]
    job, job_note = jobs.latest_run("stream_cycle")
    payload = {"progress": rows[:20], "last_event_ts": last_ts, "batches": len(rows),
               "avg_latency_sec": round(sum(lat) / len(lat), 2) if lat else None, "job": job}
    return payload, src, unique_notes([*notes, *([job_note] if job_note else [])])


def device(serial: Any) -> tuple[dict[str, Any], str, list[str]]:
    sn = str(serial or "").strip()
    if not _ID.match(sn):
        raise BadRequest("invalid serial")
    dev, s1, n1 = tiers.select("device_trace", {"serial_number": sn})
    health, s2, n2 = tiers.select("device_health_daily", {"serial_number": sn})
    risk, s3, n3 = tiers.select("failure_risk", {"serial_number": sn})
    al, s4, n4 = alerts(status="all", serial=sn, limit=200)
    if not dev and not health:
        raise NotFound(f"no telemetry or device record for serial {sn!r}")
    keep = ("serial_number", "product_code", "finished_lot_id", "current_firmware", "monitored", "health_status",
            "last_telemetry_ts", "country_code", "lifecycle_status")
    payload = {"device": {k: dev[0].get(k) for k in keep} if dev else None,
               "health": sorted(health, key=lambda r: str(r.get("day")))[-30:],
               "risk": risk[0] if risk else None, "alerts": al["alerts"], "counts": al["counts"]}
    return payload, worst_source([s1, s2, s3, s4]), unique_notes([*n1, *n2, *n3, *n4])


def tick(a: Actor) -> dict[str, Any]:
    """Admin: run the stream-cycle job (simulate +6 h → pipeline → alerts → Lakebase). 503 → 403 → run → audit."""
    from mdt.core import admins

    s = store.get()
    s.require()
    admins.require_admin(a)
    run = jobs.run_now("stream_cycle", None)
    s.audit(a.email, "telemetry.tick", "stream_cycle", {"run_id": run["run_id"], "job_id": run["job_id"]})
    return run
