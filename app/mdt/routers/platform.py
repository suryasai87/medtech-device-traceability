"""Platform endpoints (CONTRACT §10): health, me, Where it runs, data model, the allow-listed generic dataset read."""
from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Request

from mdt import VERSION
from mdt.core import admins, contract, datamodel, identity, lakebase, needs, resources, store, tiers, warehouse
from mdt.core.config import settings
from mdt.core.envelope import SafeJSONResponse, now_iso, respond
from mdt.routers._common import guarded, read

log = logging.getLogger("mdt.platform")
router = APIRouter()


def probe_tiers(only_unprobed: bool = False) -> None:
    """Actively probe Lakebase and the warehouse and feed the breakers (startup warm-up, ``/api/health?probe=1``,
    and the first health call). Never raises."""
    lb = lakebase.get()
    ok, why = lb.configured()
    if ok and not (only_unprobed and (tiers.breaker("lakebase").last_ok_at or tiers.breaker("lakebase").is_open())):
        ok, why = lb.probe()
        tiers.record_probe("lakebase", ok, why)
        try:
            store.get().prepare(force=True)
        except Exception as e:  # noqa: BLE001
            log.info("store prepare failed: %s", e)
    ok, why = warehouse.configured()
    if ok and not (only_unprobed and (tiers.breaker("warehouse").last_ok_at or tiers.breaker("warehouse").is_open())):
        ok, why = warehouse.probe()
        tiers.record_probe("warehouse", ok, why)


@router.get("/api/health")
def health(probe: bool = False) -> SafeJSONResponse:
    try:
        probe_tiers(only_unprobed=not probe)
        st = tiers.status()
        c = contract.load()
        try:
            store_state = store.get().status()
        except Exception as e:  # noqa: BLE001
            store_state = {"ok": False, "reason": f"{type(e).__name__}"}
        top = next((n for n in settings.tiers if n != "snapshot" and st.get(n, {}).get("configured")), None)
        status = "ok" if top and st[top]["ok"] else "degraded"
        bindings = needs.check(c)
        body = {"status": status, "version": VERSION, "as_of": now_iso(),
                "tiers": {n: st.get(n, {"ok": False, "reason": "not in MDT_TIERS"})
                          for n in ("lakebase", "warehouse", "snapshot")},
                "store": store_state,
                "contract": {"datasets": len(c.datasets), "as_of": c.as_of, "notes": c.notes[:5]},
                "bindings": {"ok": all(b["ok"] for b in bindings), "problems": [b for b in bindings if not b["ok"]
                                                                               or b["unindexed_filters"]]},
                "config": settings.public()}
        return SafeJSONResponse(body)
    except Exception as e:  # noqa: BLE001 - health never 500s
        log.exception("health failed")
        return SafeJSONResponse({"status": "degraded", "version": VERSION, "as_of": now_iso(),
                                 "tiers": {"lakebase": {"ok": False, "reason": "unknown"},
                                           "warehouse": {"ok": False, "reason": "unknown"},
                                           "snapshot": {"ok": False, "tables": 0}},
                                 "error": f"{type(e).__name__}"})


@router.get("/api/me")
def me(request: Request) -> SafeJSONResponse:
    a = identity.actor(request)
    try:
        src = admins.admin_source(a.email) if a.signed_in else None
    except Exception:  # noqa: BLE001
        src = "bootstrap" if a.email in settings.platform_admins else None
    return SafeJSONResponse({"email": a.email, "display_name": a.display_name, "is_admin": src is not None,
                             "admin_source": src, "signed_in": a.signed_in, "origin": a.origin,
                             "user_token": bool(a.token)})


@router.get("/api/platform/resources")
def platform_resources() -> SafeJSONResponse:
    def run() -> tuple[Any, str, list[str]]:
        groups, notes = resources.groups()
        return groups, tiers.live_source(), notes
    return read(run, [], "resources")


@router.get("/api/data-model")
def data_model() -> SafeJSONResponse:
    return read(datamodel.build, datamodel.minimal("data model unavailable"), "data model")


@router.get("/api/ds")
def datasets_index() -> SafeJSONResponse:
    """The allow-list: every contract dataset with its layer, filters and columns."""
    def run() -> tuple[Any, str, list[str]]:
        c = contract.load()
        items = [{"name": d.name, "layer": d.layer, "table": d.full_name(), "domain": d.domain,
                  "filters": list(tiers.filterable(d)), "serve_lakebase": d.serve_lakebase, "snapshot": d.snapshot,
                  "primary_key": list(d.primary_key),
                  "columns": [{"name": col.name, "type": col.type, "comment": col.comment} for col in d.columns]}
                 for d in c.datasets.values()]
        return items, tiers.live_source(), c.notes
    return read(run, [], "dataset index")


@router.get("/api/ds/{dataset}")
def dataset(dataset: str, request: Request, limit: str | None = None) -> SafeJSONResponse:
    """Rows of one allow-listed dataset; ``?<col>=<value>`` equality filters on declared filters / primary-key
    columns only (400 otherwise); default limit 2,000 (a note says when a result was cut)."""
    filters = {k: v for k, v in request.query_params.items() if k != "limit"}
    lim = tiers.check_limit(limit) or tiers.DEFAULT_LIMIT
    ds = tiers.dataset(dataset)                                        # 404 before anything else
    tiers.typed_filters(ds, filters, enforce_required=True)            # 400 for undeclared filters

    def run() -> SafeJSONResponse:
        probe = lim + 1 if lim < tiers.MAX_LIMIT else lim                  # one extra row reveals a cut
        rows, source, notes = tiers.read_dataset(dataset, filters, probe)
        if len(rows) > lim:
            rows = rows[:lim]
            notes = [*notes, f"Truncated at {lim} rows (limit); add a declared filter or raise limit (max "
                             f"{tiers.MAX_LIMIT})"]
        return respond(rows, source, notes, tiers.as_of(source))
    return guarded(run, [], f"dataset {dataset}")
