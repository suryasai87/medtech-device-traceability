"""Shared helpers for routers.

* :func:`read` — every read endpoint answers through it: ``fn() -> (data, source, notes)`` becomes the envelope
  ``{data, source, as_of, notes}``. Client errors (400 / 403 / 404) pass through; ANY other failure (including a 503
  from a dependency) degrades into ``fallback`` with ``source: snapshot`` and a note — read endpoints never 500.
* :func:`json_body` — the request body as a dict (400 on invalid JSON).
"""
from __future__ import annotations

import logging
from typing import Any, Callable

from fastapi import Request

from mdt.core import tiers
from mdt.core.envelope import SafeJSONResponse, respond
from mdt.core.errors import BadRequest, Forbidden, NotFound

log = logging.getLogger("mdt.routers")

CLIENT_ERRORS = (BadRequest, Forbidden, NotFound)


def guarded(fn: Callable[[], SafeJSONResponse], fallback: Any, what: str) -> SafeJSONResponse:
    try:
        return fn()
    except CLIENT_ERRORS:
        raise
    except Exception as e:  # noqa: BLE001 - reads degrade, never 500
        log.exception("%s failed; serving the degraded fallback", what)
        detail = getattr(e, "detail", None) or f"{type(e).__name__}: {str(e)[:200]}"
        return respond(fallback, "snapshot", [f"{what} degraded: {detail}"])


def read(fn: Callable[[], tuple[Any, str, list[str]]], fallback: Any, what: str) -> SafeJSONResponse:
    def run() -> SafeJSONResponse:
        data, source, notes = fn()
        return respond(data, source, notes, tiers.as_of(source))
    return guarded(run, fallback, what)


async def json_body(request: Request) -> dict[str, Any]:
    try:
        body = await request.json()
    except Exception as e:  # noqa: BLE001
        raise BadRequest("request body must be valid JSON") from e
    if not isinstance(body, dict):
        raise BadRequest("request body must be a JSON object")
    return body
