"""HTTP errors in the write order of CONTRACT §0: 400 (validation) → 503 (store down) → 403 (not allowed) → 409.

Raise these from services and routes; :func:`install_handlers` turns them (and FastAPI's request-validation errors,
which would otherwise be 422) into ``{"detail": ..., "code": ...}`` JSON. Read routes additionally guard their body
(``mdt.routers._common.guarded``) so an unexpected error degrades into an envelope instead of a 500.
"""
from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

from mdt.core.envelope import SafeJSONResponse

log = logging.getLogger("mdt.errors")


class AppError(Exception):
    status = 500
    code = "error"

    def __init__(self, detail: str, **extra: Any):
        super().__init__(detail)
        self.detail = detail
        if extra.get("code"):
            self.code = str(extra.pop("code"))     # a service-specific code ("stale_scope") overrides the class code
        extra.pop("code", None)
        self.extra = extra


class BadRequest(AppError):
    status, code = 400, "bad_request"


class Forbidden(AppError):
    status, code = 403, "forbidden"


class NotFound(AppError):
    status, code = 404, "not_found"


class Conflict(AppError):
    status, code = 409, "conflict"


class Unavailable(AppError):
    status, code = 503, "unavailable"


def _validation_message(exc: RequestValidationError) -> str:
    parts = []
    for e in exc.errors():
        loc = ".".join(str(p) for p in e.get("loc", ()) if p not in ("body", "query", "path"))
        parts.append(f"{loc}: {e.get('msg')}" if loc else str(e.get("msg")))
    return "; ".join(parts) or "invalid request"


def install_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(_req: Request, exc: AppError) -> SafeJSONResponse:
        return SafeJSONResponse({"detail": exc.detail, "code": exc.code, **exc.extra}, status_code=exc.status)

    @app.exception_handler(RequestValidationError)
    async def _validation(_req: Request, exc: RequestValidationError) -> SafeJSONResponse:
        return SafeJSONResponse({"detail": _validation_message(exc), "code": "bad_request"}, status_code=400)

    @app.exception_handler(StarletteHTTPException)
    async def _http(_req: Request, exc: StarletteHTTPException) -> SafeJSONResponse:
        code = {404: "not_found", 405: "method_not_allowed"}.get(exc.status_code, "http_error")
        return SafeJSONResponse({"detail": str(exc.detail), "code": code}, status_code=exc.status_code)

    @app.exception_handler(Exception)
    async def _unexpected(req: Request, exc: Exception) -> SafeJSONResponse:
        log.exception("unhandled error on %s %s", req.method, req.url.path)
        return SafeJSONResponse({"detail": f"Unexpected error: {type(exc).__name__}: {str(exc)[:240]}",
                                 "code": "internal"}, status_code=500)
