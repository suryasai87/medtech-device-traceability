"""MedTech Device Traceability & Quality Intelligence — FastAPI monolith for Databricks Apps (synthetic data only).

* ``/api/*`` — platform, page and governed-write routers (``mdt.routers.ROUTERS``). Unknown ``/api/...`` paths answer
  a JSON 404.
* ``/assets`` — the built SPA's hashed assets (``app/static/assets``), when the frontend has been built.
* ``/{path}`` — SPA catch-all registered LAST: a real file under ``app/static`` is served as-is, anything else gets
  ``index.html`` (client-side routes survive a refresh). Without a build, ``/`` answers a small JSON hint and the API
  still serves.
* Binds ``$DATABRICKS_APP_PORT`` on Apps (``MDT_PORT`` / 8850 locally). Startup never fails because Lakebase or the
  warehouse is down: they are probed in a background thread.
"""
from __future__ import annotations

import logging
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from mdt import VERSION
from mdt.core.config import settings
from mdt.core.envelope import SafeJSONResponse
from mdt.core.errors import install_handlers
from mdt.routers import ROUTERS

logging.basicConfig(level=getattr(logging, settings.log_level, logging.INFO),
                    format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("mdt.app")

STATIC_DIR = Path(__file__).resolve().parent / "static"


def _warm() -> None:
    try:
        from mdt.routers.platform import probe_tiers

        probe_tiers()
    except Exception as e:  # noqa: BLE001 - warm-up is best effort
        log.warning("startup probe failed: %s", e)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    threading.Thread(target=_warm, name="mdt-warm", daemon=True).start()
    yield
    try:
        from mdt.core import lakebase

        lakebase.close()
    except Exception:  # noqa: BLE001
        pass


def create_app(static_dir: Path | None = None) -> FastAPI:
    static = static_dir or STATIC_DIR
    app = FastAPI(title="MedTech Device Traceability (synthetic)", version=VERSION, lifespan=lifespan,
                  docs_url="/api/docs", redoc_url=None, openapi_url="/api/openapi.json")
    install_handlers(app)
    for r in ROUTERS:
        app.include_router(r)

    @app.api_route("/api/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"], include_in_schema=False)
    def api_not_found(path: str) -> SafeJSONResponse:
        return SafeJSONResponse({"detail": f"unknown API path /api/{path}", "code": "not_found"}, status_code=404)

    assets = static / "assets"
    if assets.is_dir():
        app.mount("/assets", StaticFiles(directory=assets), name="assets")

    root = static.resolve()
    index = root / "index.html"

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa(full_path: str, request: Request) -> Any:           # keep LAST
        if not index.is_file():
            return SafeJSONResponse({"app": "medtech-device-traceability", "version": VERSION,
                                     "hint": "The frontend is not built into app/static; the API is under /api "
                                             "(try /api/health or /api/docs)."})
        if full_path:
            candidate = (root / full_path).resolve()
            if candidate.is_file() and (candidate == root or root in candidate.parents):
                return FileResponse(candidate)
        return FileResponse(index, headers={"Cache-Control": "no-cache"})

    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=settings.port, log_level=settings.log_level.lower())
