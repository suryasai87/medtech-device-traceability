"""Admin (CONTRACT §10): admin delegation, audit, job runs, presenter reset. Admin only (403 otherwise)."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request

from mdt.core import admins, audit, directory, identity, jobs, tiers
from mdt.core.envelope import SafeJSONResponse
from mdt.routers._common import json_body, read

router = APIRouter()


@router.get("/api/admins")
def list_admins(request: Request) -> SafeJSONResponse:
    a = identity.actor(request)
    admins.require_admin(a)

    def run() -> tuple[Any, str, list[str]]:
        payload, note = admins.listing(a)
        return payload, "lakebase" if note is None else "snapshot", [note] if note else []
    return read(run, {"admins": [], "me": a.email, "can_manage": False}, "admins")


@router.post("/api/admins")
async def grant_admin(request: Request) -> SafeJSONResponse:
    body = await json_body(request)
    row = admins.grant(identity.actor(request), body.get("email"), body.get("reason"))
    return SafeJSONResponse({"admin": row}, status_code=201)


@router.delete("/api/admins/{email}")
async def revoke_admin(email: str, request: Request, reason: str | None = None) -> SafeJSONResponse:
    why = reason
    if why is None and request.headers.get("content-type", "").startswith("application/json"):
        try:
            body = await request.json()
            why = body.get("reason") if isinstance(body, dict) else None
        except ValueError:
            why = None
    row = admins.revoke(identity.actor(request), email, why)
    return SafeJSONResponse({"revoked": row})


@router.get("/api/audit")
def audit_log(request: Request, limit: str | None = None) -> SafeJSONResponse:
    a = identity.actor(request)
    audit.check_limit(limit)
    admins.require_admin(a)

    def run() -> tuple[Any, str, list[str]]:
        rows, note = audit.recent(a, limit)
        return rows, "lakebase" if note is None else "snapshot", [note] if note else []
    return read(run, [], "audit")


@router.get("/api/admin/jobs")
def admin_jobs(request: Request) -> SafeJSONResponse:
    admins.require_admin(identity.actor(request))

    def run() -> tuple[Any, str, list[str]]:
        rows, notes = jobs.overview()
        return rows, tiers.live_source(), notes
    return read(run, [], "job runs")


@router.get("/api/directory/workspace-users")
def workspace_users(request: Request, q: str | None = None) -> SafeJSONResponse:
    """Admin only: SCIM lookup for the grant-admin picker → ``{users:[{email, display_name}], reason}``."""
    admins.require_admin(identity.actor(request))

    def run() -> tuple[Any, str, list[str]]:
        users, reason = directory.search(q)
        return {"users": users, "reason": reason}, tiers.live_source(), []
    return read(run, {"users": [], "reason": "directory unavailable"}, "workspace users")


@router.post("/api/admin/reset-demo")
async def reset_demo(request: Request) -> SafeJSONResponse:
    body = await json_body(request)
    return SafeJSONResponse(admins.reset_demo(identity.actor(request), body.get("reason")))
