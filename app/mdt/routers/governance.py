"""Governance (CONTRACT §10): overview, lineage, audit, live policy check, GDPR erasure requests."""
from __future__ import annotations

from fastapi import APIRouter, Request

from mdt.core import gdpr, governance, identity
from mdt.core.envelope import SafeJSONResponse
from mdt.routers._common import json_body, read

router = APIRouter()


@router.get("/api/governance/overview")
def overview() -> SafeJSONResponse:
    return read(governance.overview, {"classification": [], "policies": [], "grant_plan": [], "personas": [],
                                      "controls": []}, "governance overview")


@router.get("/api/governance/lineage")
def lineage(table: str | None = None) -> SafeJSONResponse:
    table = table if (table or "").strip() else "device_trace"               # first load: the traceability spine
    governance.resolve_table(table)                                          # 400 before the read
    return read(lambda: governance.lineage(table), {"table": table, "upstreams": [], "downstreams": []}, "lineage")


@router.get("/api/governance/audit")
def audit(request: Request) -> SafeJSONResponse:
    a = identity.actor(request)
    return read(lambda: governance.audit(a), {"uc": [], "app": []}, "audit trail")


@router.get("/api/governance/policy-check")
def policy_check(request: Request) -> SafeJSONResponse:
    a = identity.actor(request)
    return read(lambda: governance.policy_check(a), {"app": None, "user": None}, "policy check")


@router.get("/api/governance/gdpr-requests")
def list_gdpr() -> SafeJSONResponse:
    return read(gdpr.listing, [], "GDPR requests")


@router.post("/api/governance/gdpr-requests")
async def create_gdpr(request: Request) -> SafeJSONResponse:
    body = await json_body(request)
    return SafeJSONResponse(gdpr.create(identity.actor(request), body), status_code=201)


@router.post("/api/governance/gdpr-requests/{request_id}/apply")
def apply_gdpr(request_id: str, request: Request) -> SafeJSONResponse:
    return SafeJSONResponse(gdpr.apply(identity.actor(request), request_id), status_code=202)
