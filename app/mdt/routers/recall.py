"""Recall Impact (CONTRACT §10): QMS recalls, the blast-radius simulator, investigations + e-signatures.

Route order matters: the literal paths (``list``, ``simulate``, ``investigations``) are registered before
``/api/recall/{recall_id}``."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import Response

from mdt.core import identity, investigations, recall
from mdt.core.envelope import SafeJSONResponse
from mdt.core.errors import Unavailable
from mdt.routers._common import json_body, read

router = APIRouter()


@router.get("/api/recall/list")
def recall_list() -> SafeJSONResponse:
    return read(recall.listing, [], "recall list")


@router.post("/api/recall/simulate")
async def simulate(request: Request) -> SafeJSONResponse:
    body = await json_body(request)
    recall.check_lots(body.get("lot_ids"))                                   # 400 before the read
    return read(lambda: recall.simulate(body), {"trigger_lots": body.get("lot_ids"), "finished_lots": [], "units": 0,
                                                "devices": []}, "recall simulation")


@router.get("/api/recall/investigations")
def list_investigations(limit: str | None = None) -> SafeJSONResponse:
    def run() -> tuple[Any, str, list[str]]:
        rows, note = investigations.listing(limit)
        return rows, "lakebase" if note is None else "snapshot", [note] if note else []
    return read(run, [], "investigations")


@router.post("/api/recall/investigations")
async def create_investigation(request: Request) -> SafeJSONResponse:
    body = await json_body(request)
    return SafeJSONResponse(investigations.create(identity.actor(request), body), status_code=201)


@router.get("/api/recall/investigations/{investigation_id}")
def get_investigation(investigation_id: str) -> SafeJSONResponse:
    from mdt.core import store

    store.parse_uuid(investigation_id, "investigation id")

    def run() -> tuple[Any, str, list[str]]:
        try:
            return investigations.detail(investigation_id), "lakebase", []
        except Unavailable as e:
            return {"investigation": None, "signatures": [], "devices": []}, "snapshot", [e.detail]
    return read(run, {"investigation": None, "signatures": [], "devices": []}, "investigation")


@router.post("/api/recall/investigations/{investigation_id}/sign")
async def sign(investigation_id: str, request: Request) -> SafeJSONResponse:
    body = await json_body(request)
    result, replayed = investigations.sign(identity.actor(request), investigation_id, body)
    return SafeJSONResponse({**result, "replayed": replayed}, status_code=200 if replayed else 201)


@router.post("/api/recall/investigations/{investigation_id}/rescope")
async def rescope(investigation_id: str, request: Request) -> SafeJSONResponse:
    body = await json_body(request)
    return SafeJSONResponse(investigations.rescope(identity.actor(request), investigation_id, body))


@router.get("/api/recall/investigations/{investigation_id}/notifications.csv")
def notifications(investigation_id: str, request: Request) -> Response:
    name, text = investigations.notifications_csv(identity.actor(request), investigation_id)
    return Response(text, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})


@router.get("/api/recall/{recall_id}")
def recall_detail(recall_id: str) -> SafeJSONResponse:
    return read(lambda: recall.detail(recall_id), {"summary": None, "scope": [], "by_status": [], "by_country": [],
                                                   "by_customer": [], "devices": []}, "recall")
