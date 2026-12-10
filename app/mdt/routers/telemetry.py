"""Live Telemetry (CONTRACT §10): alert feed, triage (governed write), stream status, admin "+6 h" tick."""
from __future__ import annotations

from fastapi import APIRouter, Request

from mdt.core import identity, telemetry
from mdt.core.envelope import SafeJSONResponse
from mdt.routers._common import json_body, read

router = APIRouter()


@router.get("/api/telemetry/alerts")
def alerts(status: str = "open", severity: str | None = None, product_code: str | None = None,
           limit: str | None = None) -> SafeJSONResponse:
    telemetry._filters(status, severity, product_code, None, limit)           # 400 before the read
    return read(lambda: telemetry.alerts(status, severity, product_code, None, limit),
                {"alerts": [], "counts": telemetry.summarize([])}, "alerts")


@router.post("/api/telemetry/alerts/{alert_id}/triage")
async def triage(alert_id: str, request: Request) -> SafeJSONResponse:
    body = await json_body(request)
    return SafeJSONResponse(telemetry.triage(identity.actor(request), alert_id, body), status_code=201)


@router.get("/api/telemetry/stream")
def stream() -> SafeJSONResponse:
    return read(telemetry.stream, {"progress": [], "last_event_ts": None, "job": None}, "stream progress")


@router.post("/api/telemetry/tick")
def tick(request: Request) -> SafeJSONResponse:
    return SafeJSONResponse(telemetry.tick(identity.actor(request)), status_code=202)


@router.get("/api/telemetry/device/{serial}")
def device(serial: str) -> SafeJSONResponse:
    return read(lambda: telemetry.device(serial), {"device": None, "health": [], "alerts": []}, "device telemetry")
