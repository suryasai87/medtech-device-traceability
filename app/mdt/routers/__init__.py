"""Routers in registration order (literal paths before path parameters inside each router)."""
from __future__ import annotations

from mdt.routers import admin, domain, governance, platform, recall, telemetry

ROUTERS = [platform.router, admin.router, domain.router, telemetry.router, recall.router, governance.router]
