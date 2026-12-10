"""In-app admin delegation (CONTRACT §10 Admin; house rule).

Effective admins = bootstrap admins (``MDT_PLATFORM_ADMINS`` — the deployer plus platform admins passed in by the
bundle; cannot be revoked in the app) ∪ active ``app_admin`` rows (cached 10 s, invalidated on every grant / revoke so
a grant takes effect immediately, no restart). Every grant / revoke needs a reason and writes an audit row in the same
transaction. If the store is down only the bootstrap admins count and grants / revokes answer 503.

Write order: 400 (email / reason) → 503 (store) → 403 (caller not an admin) → 409 (already admin, bootstrap admin,
last admin) / 404 (not an admin).
"""
from __future__ import annotations

import re
import threading
import time
from typing import Any

from mdt.core import store
from mdt.core.config import settings
from mdt.core.errors import BadRequest, Conflict, Forbidden, NotFound, Unavailable
from mdt.core.identity import Actor, require_signed_in

CACHE_TTL_S = 10.0
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_cache: dict[str, Any] = {}
_lock = threading.Lock()


def invalidate() -> None:
    with _lock:
        _cache.clear()


def delegated() -> tuple[list[dict[str, Any]], str | None]:
    """Active delegated admins, or ``([], reason)`` when the store cannot be read (bootstrap admins only)."""
    with _lock:
        hit = _cache.get("rows")
        if hit and time.time() - hit[0] < CACHE_TTL_S:
            return hit[1], None
    try:
        s = store.get()
        s.require()
        rows = s.active_admins()
    except Unavailable as e:
        return [], f"{e.detail} — bootstrap admins only"
    except Exception as e:  # noqa: BLE001
        return [], f"operational store unavailable ({type(e).__name__}) — bootstrap admins only"
    rows = [dict(r, email=str(r.get("email") or "").lower()) for r in rows]
    with _lock:
        _cache["rows"] = (time.time(), rows)
    return rows, None


def effective() -> tuple[set[str], str | None]:
    rows, reason = delegated()
    return set(settings.platform_admins) | {r["email"] for r in rows if r.get("email")}, reason


def admin_source(email: str) -> str | None:
    e = (email or "").lower()
    if e in settings.platform_admins:
        return "bootstrap"
    rows, _ = delegated()
    return "delegated" if any(r["email"] == e for r in rows) else None


def is_admin(email: str) -> bool:
    return admin_source(email) is not None


def require_admin(a: Actor) -> None:
    require_signed_in(a)
    if not is_admin(a.email):
        raise Forbidden("Only an app admin can do this.")


def listing(a: Actor) -> tuple[dict[str, Any], str | None]:
    """Admins for the Admin page (admin only). Returns ``(payload, store_note)``."""
    require_admin(a)
    rows, note = delegated()
    boot = settings.platform_admins
    admins = [{"email": e, "source": "bootstrap", "revocable": False, "granted_by": "deployment (MDT_PLATFORM_ADMINS)",
               "granted_at": None, "reason": "Deployer / platform admin"} for e in boot]
    for r in rows:
        if r["email"] in boot:
            continue
        admins.append({"email": r["email"], "source": "delegated", "revocable": True, "granted_by": r.get("granted_by"),
                       "granted_at": r.get("granted_at"), "reason": r.get("reason")})
    return {"admins": admins, "me": a.email, "can_manage": note is None, "store_note": note}, note


def _email(v: Any) -> str:
    e = str(v or "").strip().lower()
    if not e or len(e) > 256 or not _EMAIL.match(e):
        raise BadRequest("email must be a workspace user's email address")
    return e


def _reason(v: Any) -> str:
    r = str(v or "").strip()
    if not r:
        raise BadRequest("reason is required")
    if len(r) > 2000:
        raise BadRequest("reason must be at most 2000 characters")
    return r


def grant(a: Actor, email: Any, reason: Any) -> dict[str, Any]:
    target, why = _email(email), _reason(reason)
    s = store.get()
    s.require()
    require_admin(a)
    if target in effective()[0]:
        raise Conflict(f"{target} is already an admin.")
    row = s.grant_admin(target, a.email, why)
    invalidate()
    return {**row, "email": target, "source": "delegated"}


def reset_demo(a: Actor, reason: Any) -> dict[str, Any]:
    """Presenter reset: clear the app-owned demo writes (alert triage, recall investigations + their devices and
    signatures, GDPR requests) in one transaction. Admin only, reason required, audited. 400 → 503 → 403. Admins and
    the audit trail are kept."""
    why = _reason(reason)
    s = store.get()
    s.require()
    require_admin(a)
    with s.transaction() as tx:
        counts = {t: tx.delete_all(t) for t in store.DEMO_TABLES}
        tx.audit(a.email, "admin.reset_demo", settings.lakebase_schema, {"reason": why, "deleted": counts})
    return {"deleted": counts, "total": sum(counts.values()), "kept": ["app_admin", "audit_log"], "reason": why,
            "by": a.email}


def revoke(a: Actor, email: Any, reason: Any) -> dict[str, Any]:
    target, why = _email(email), _reason(reason)
    s = store.get()
    s.require()
    require_admin(a)
    if target in settings.platform_admins:
        raise Conflict(f"{target} is a bootstrap admin (MDT_PLATFORM_ADMINS) and cannot be revoked in the app.")
    admins, _ = effective()
    if target not in admins:
        raise NotFound(f"{target} is not an active delegated admin.")
    if not (admins - {target}):
        raise Conflict("Refusing to revoke the last admin.")
    row = s.revoke_admin(target, a.email, why)
    invalidate()
    if row is None:
        raise NotFound(f"{target} is not an active delegated admin.")
    return {**row, "email": target}
