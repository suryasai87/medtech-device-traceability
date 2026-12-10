"""The audit trail of governed writes (``audit_log`` in Lakebase).

Rows are written in the same transaction as the write they describe (see ``ACTIONS``). ``GET /api/audit`` is admin
only; the Governance page shows the latest rows to any signed-in user. When the store is down the read degrades to an
empty list with a note (never a 500).
"""
from __future__ import annotations

from typing import Any

from mdt.core import admins, store
from mdt.core.errors import BadRequest, Unavailable
from mdt.core.identity import Actor

ACTIONS = ("admin.grant", "admin.revoke", "admin.reset_demo", "alert.triage.acknowledge",
           "alert.triage.escalate_complaint", "alert.triage.dismiss_false_positive", "recall.investigation.create",
           "recall.investigation.rescope", "recall.signature.reviewed", "recall.signature.approved",
           "recall.signature.rejected", "recall.notifications.export", "gdpr.request.create", "gdpr.request.apply",
           "telemetry.tick")
MAX_LIMIT = 1000


def check_limit(limit: Any, default: int = 200) -> int:
    if limit is None or limit == "":
        return default
    try:
        n = int(limit)
    except (TypeError, ValueError) as e:
        raise BadRequest("limit must be an integer") from e
    if n < 1 or n > MAX_LIMIT:
        raise BadRequest(f"limit must be between 1 and {MAX_LIMIT}")
    return n


def recent(a: Actor, limit: Any = None, *, admin_only: bool = True) -> tuple[list[dict[str, Any]], str | None]:
    """``(rows, note)`` — newest first."""
    n = check_limit(limit)
    if admin_only:
        admins.require_admin(a)
    try:
        s = store.get()
        s.require()
        return s.list_audit(n), None
    except Unavailable as e:
        return [], e.detail
