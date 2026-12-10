"""GDPR erasure requests (CONTRACT §8, §9; GDPR Art. 17) — recorded in Lakebase, applied by the gdpr-erasure job.

* **create** (admin) — ``gdpr_request`` row ``REQUESTED``; the partial UNIQUE index allows one open request
  (``REQUESTED`` / ``APPLYING``) per subject → a second one is a 409 carrying the open request.
* **apply** (admin) — in ONE transaction: lock the request row → must be ``REQUESTED`` (else 409) → ``jobs.run_now``
  (``MDT_GDPR_JOB_ID``, ``job_parameters={"request_id": …}``) → status ``APPLYING`` + ``job_run_id`` → audit. The job
  deletes the subject from the Salesforce contact bronze rows, silver contact and the PII vault, logs
  ``mdt_gov.gdpr_erasure_log`` and sets the request ``APPLIED`` with evidence (Delta versions). A Jobs API 403 is a
  403 (missing grant), not an outage.

Write order: 400 → 503 (store / job not configured) → 403 (not an admin; job permission) → 404 → 409.
"""
from __future__ import annotations

import re
from typing import Any

from mdt.core import admins, jobs, store
from mdt.core.envelope import clean
from mdt.core.errors import BadRequest, Conflict, NotFound, Unavailable
from mdt.core.identity import Actor

_SUBJECT = re.compile(r"^[A-Za-z0-9]{6,32}$")


def create(a: Actor, body: dict[str, Any]) -> dict[str, Any]:
    subject = str(body.get("subject_id") or "").strip()
    if not _SUBJECT.match(subject):
        raise BadRequest("subject_id must be a Salesforce contact id (6–32 letters / digits)")
    stype = str(body.get("subject_type") or "CONTACT").strip().upper()
    if stype != "CONTACT":
        raise BadRequest("subject_type must be CONTACT")
    rtype = str(body.get("request_type") or "ERASURE").strip().upper()
    if rtype != "ERASURE":
        raise BadRequest("request_type must be ERASURE")
    reason = str(body.get("reason") or "").strip()
    if len(reason) < 3 or len(reason) > 2000:
        raise BadRequest("reason is required (3–2000 characters)")
    s = store.get()
    s.require()
    admins.require_admin(a)
    rid = store.new_id()
    with s.transaction() as tx:
        try:
            row = tx.insert_gdpr({"request_id": rid, "subject_type": stype, "subject_id": subject,
                                  "request_type": rtype, "reason": reason, "status": "REQUESTED",
                                  "requested_by": a.email, "requested_at": store.utcnow()})
        except store.DuplicateRequest as dup:
            raise Conflict(f"subject {subject} already has an open erasure request", code="request_open",
                           existing=clean(dup.existing)) from None
        tx.audit(a.email, "gdpr.request.create", str(rid), {"subject_id": subject, "reason": reason})
    return {"request": clean(row)}


def apply(a: Actor, request_id: Any) -> dict[str, Any]:
    rid = store.parse_uuid(request_id, "request id")
    s = store.get()
    s.require()
    if not jobs.job_id("gdpr_erasure"):
        raise Unavailable("The GDPR erasure job is not configured (MDT_GDPR_JOB_ID) — deploy the bundle",
                          code="job_not_configured")
    admins.require_admin(a)
    with s.transaction() as tx:
        req = tx.gdpr(rid, for_update=True)
        if req is None:
            raise NotFound(f"no GDPR request {rid}")
        if req["status"] != "REQUESTED":
            raise Conflict(f"request is {req['status']} — only a REQUESTED request can be applied", code="not_requested",
                           existing=clean(req))
        run = jobs.run_now("gdpr_erasure", {"request_id": str(rid)})
        row = tx.update_gdpr(rid, {"status": "APPLYING", "job_run_id": run["run_id"], "applied_by": a.email})
        tx.audit(a.email, "gdpr.request.apply", str(rid),
                 {"subject_id": req["subject_id"], "run_id": run["run_id"], "job_id": run["job_id"]})
    return {"request": clean(row), "run": run}


def listing(limit: int = 100) -> tuple[list[dict[str, Any]], str, list[str]]:
    """``(requests newest first, source, notes)``; each request with a job run carries its run state. Store down →
    ``([], "snapshot", [note])``."""
    try:
        s = store.get()
        s.require()
        rows = [clean(r) for r in s.list_gdpr(limit)]
    except Unavailable as e:
        return [], "snapshot", [e.detail]
    notes: list[str] = []
    for r in rows:
        r["run"] = None
        if r.get("job_run_id") and r.get("status") in ("APPLYING", "FAILED", "APPLIED"):
            run, note = jobs.get_run(r["job_run_id"])
            r["run"] = run
            if note:
                notes.append(note)
    return rows, "lakebase", notes
