"""Governance (CONTRACT §10): classification / policies / grants, personas × access, the live policy check, lineage
and the audit trail.

* **Policy check** — the SAME two statements run as the signed-in user (on-behalf-of token from
  ``X-Forwarded-Access-Token``, ``user_api_scopes: sql``) and as the app service principal: complaints per region
  (row filter ``mdt_gov.fn_region_filter(region)`` on ``gold_complaints``) and a 5-row contact sample from
  ``silver_contact`` (UC column masks on names / email / phone). Unity Catalog enforces both; the app shows what each
  identity was given. Without a user token (local run, user authorization not granted) only the app side runs.
* **Lineage** — Unity Catalog lineage REST (``GET /api/2.0/lineage-tracking/table-lineage``) as the app SP; on any
  failure the declared design lineage (``medallion.LINEAGE``), labelled ``declared``.
"""
from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from mdt.core import contract, medallion, tiers
from mdt.core.config import PKG_DIR, ident, settings
from mdt.core.envelope import unique_notes, worst_source
from mdt.core.errors import BadRequest
from mdt.core.identity import Actor

CONTENT = PKG_DIR / "content" / "governance.json"
CONTACT_COLS = ("contact_token", "first_name", "last_name", "email", "phone", "title", "mailing_country",
                "country_code", "gdpr_consent")
_TABLE = re.compile(r"^[A-Za-z0-9_]{1,128}(\.[A-Za-z0-9_]{1,128}){0,2}$")


def content() -> tuple[dict[str, Any], str | None]:
    try:
        doc = json.loads(CONTENT.read_text(encoding="utf-8"))
        return (doc if isinstance(doc, dict) else {}), None
    except (OSError, ValueError) as e:
        return {}, f"governance.json unavailable ({type(e).__name__})"


def overview() -> tuple[dict[str, Any], str, list[str]]:
    out = tiers.compose("classification", "policies", "grant_plan")
    doc, note = content()
    payload = {"classification": out["data"]["classification"], "policies": out["data"]["policies"],
               "grant_plan": out["data"]["grant_plan"], "personas": doc.get("personas") or [],
               "areas": doc.get("areas") or [], "levels": doc.get("levels") or [],
               "controls": doc.get("controls") or [], "grants_note": doc.get("grants_note"),
               "disclaimer": doc.get("disclaimer")}
    return payload, out["source"], unique_notes([*out["notes"], *([note] if note else [])])


# ── live policy check ────────────────────────────────────────────────────────────────────────────────────────
def statements() -> dict[str, str]:
    c = contract.load()
    comp = c.get("complaints")
    comp_fq = settings.fq(comp.schema, comp.table) if comp else \
        f"`{ident(settings.catalog)}`.`{ident(settings.layer_schema('gold'))}`.`gold_complaints`"
    contact_fq = f"`{ident(settings.catalog)}`.`{ident(settings.layer_schema('silver'))}`.`silver_contact`"
    return {"regions": f"SELECT region, COUNT(*) AS complaints FROM {comp_fq} GROUP BY region ORDER BY region",
            "contacts": f"SELECT * FROM {contact_fq} LIMIT 5"}


def _run(client: Any, sql: str) -> dict[str, Any]:
    from mdt.core import warehouse

    try:
        cols, rows = warehouse.query(sql, client=client, timeout_s=40, row_limit=100)
        return {"ok": True, "columns": [c[0] for c in cols], "rows": rows, "error": None}
    except warehouse.WarehouseAuthError as e:
        return {"ok": False, "columns": [], "rows": [], "error": e.detail, "code": "not_authorized"}
    except warehouse.WarehouseError as e:
        return {"ok": False, "columns": [], "rows": [], "error": e.detail, "code": "statement_failed"}
    except Exception as e:  # noqa: BLE001 - one identity failing must not fail the check
        return {"ok": False, "columns": [], "rows": [], "error": getattr(e, "detail", None) or type(e).__name__,
                "code": "unavailable"}


def _side(principal: str, client: Any, sqls: dict[str, str]) -> dict[str, Any]:
    """``{principal, ok, reason, rows_by_region:[{region, rows}], contact_sample:[…], errors}``."""
    reg = _run(client, sqls["regions"])
    con = _run(client, sqls["contacts"])
    regions = [{"region": r[0], "rows": int(r[1]) if r[1] not in (None, "") else 0} for r in reg["rows"]]
    contacts = []
    for r in con["rows"]:
        d = dict(zip(con["columns"], r))
        contacts.append({k: d[k] for k in CONTACT_COLS if k in d})
    errors = {k: v["error"] for k, v in (("regions", reg), ("contacts", con)) if v["error"]}
    reason = None
    if errors:
        reason = "; ".join(f"{k}: {v}" for k, v in errors.items())
    return {"principal": principal, "ok": reg["ok"], "reason": reason, "rows_by_region": regions,
            "total_rows": sum(x["rows"] for x in regions), "contact_sample": contacts, "contacts_ok": con["ok"],
            "errors": errors}


def app_principal() -> str:
    """Who the "app" side really runs as: the app service principal on Apps; locally the CLI profile's user."""
    import os

    from mdt.core import workspace

    if settings.on_databricks_apps:
        cid = (os.environ.get("DATABRICKS_CLIENT_ID") or "").strip()
        return f"app service principal {cid}".strip()
    who = workspace.current_user_email() or "the CLI profile identity"
    return f"{who} (local run: the CLI profile stands in for the app service principal)"


def _unavailable(principal: str, reason: str) -> dict[str, Any]:
    return {"principal": principal, "ok": False, "reason": reason, "rows_by_region": [], "total_rows": None,
            "contact_sample": [], "contacts_ok": False, "errors": {}}


def policy_check(a: Actor) -> tuple[dict[str, Any], str, list[str]]:
    from mdt.core import warehouse, workspace

    ok, why = warehouse.configured()
    sqls = statements()
    base = {"query": sqls["regions"], "queries": sqls,
            "enforced_by": "Unity Catalog row filter fn_region_filter(region) + column masks fn_mask_* — the app adds "
                           "no filtering of its own"}
    if not ok:
        reason = f"The policy check runs on the SQL warehouse only, which is unavailable: {why}"
        return {**base, "app": _unavailable(app_principal(), reason), "user": _unavailable(a.email, reason),
                "comparison": None}, "snapshot", [reason]
    user_client = None
    user_reason = None
    if a.token:
        try:
            user_client = workspace.user_client(a.token)
        except Exception as e:  # noqa: BLE001
            user_reason = f"Your on-behalf-of token could not be used ({getattr(e, 'detail', type(e).__name__)})"
    else:
        user_reason = ("No user token forwarded (local run, or user authorization not granted): the on-behalf-of side "
                       "cannot run — only the app service principal's view is shown")
    with ThreadPoolExecutor(max_workers=2, thread_name_prefix="mdt-policy") as pool:
        f_app = pool.submit(_side, app_principal(), None, sqls)
        f_user = pool.submit(_side, a.email, user_client, sqls) if user_client is not None else None
        app_side = f_app.result()
        user_side = f_user.result() if f_user else _unavailable(a.email, user_reason or "not run")
    diff = None
    if user_side["ok"] and app_side["ok"]:
        ra = {r["region"] for r in app_side["rows_by_region"]}
        ru = {r["region"] for r in user_side["rows_by_region"]}
        diff = {"regions_only_app": sorted(ra - ru, key=str), "regions_only_user": sorted(ru - ra, key=str),
                "same": app_side["rows_by_region"] == user_side["rows_by_region"]}
    answered = app_side["ok"] or user_side["ok"]
    notes = [user_reason] if user_reason else []
    return {**base, "app": app_side, "user": user_side, "comparison": diff}, \
        ("warehouse" if answered else "snapshot"), notes


# ── lineage ──────────────────────────────────────────────────────────────────────────────────────────────────
def resolve_table(table: Any) -> str:
    """A dataset name, ``<schema>.<table>`` or ``<catalog>.<schema>.<table>`` inside this install → full name."""
    s = str(table or "").strip()
    if not _TABLE.match(s):
        raise BadRequest("table must be a dataset name or [catalog.]schema.table")
    ds = contract.load().get(s)
    if ds is not None:
        return ds.full_name()
    parts = s.split(".")
    if len(parts) == 1:
        for schema, names in ((settings.layer_schema("bronze"), [*medallion.BRONZE, *medallion.REF]),
                              (settings.layer_schema("silver"), list(medallion.SILVER)),
                              (settings.layer_schema("gov"), list(medallion.GOV_EXTRA))):
            if s in names:
                return f"{settings.catalog}.{schema}.{s}"
        hit = contract.load().by_table(s)
        if hit is not None:
            return hit.full_name()
        raise BadRequest(f"unknown table {s!r}")
    if len(parts) == 2:
        parts = [settings.catalog, *parts]
    if parts[0] != settings.catalog or not parts[1].startswith(settings.schema_prefix):
        raise BadRequest("lineage is available for this install's tables only")
    return ".".join(parts)


def _info(item: Any) -> dict[str, Any] | None:
    if not isinstance(item, dict):
        return None
    ti = item.get("tableInfo") or item.get("table_info")
    if isinstance(ti, dict) and ti.get("name"):
        name = ".".join(str(ti.get(k)) for k in ("catalog_name", "schema_name", "name") if ti.get(k))
        return {"name": name, "type": ti.get("table_type"), "lineage_timestamp": ti.get("lineage_timestamp"),
                "kind": "table"}
    return None                      # notebook / job / pipeline entities are summarised in entity_kinds


MAX_DECLARED_DEPTH = 3


def table_options() -> list[str]:
    """Full names the lineage selector offers: every UC contract dataset, then silver and bronze tables."""
    idx = _schema_index()
    gold = [d.full_name() for d in contract.load().datasets.values()]
    rest = [idx[n] for n in [*medallion.SILVER, *medallion.BRONZE] if n in idx]
    return list(dict.fromkeys([*gold, *rest]))


def _declared(bare: str, schema_of: dict[str, str]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The declared design lineage walked up to ``MAX_DECLARED_DEPTH`` hops each way (``to`` / ``from`` = the
    neighbour one hop closer to the selected table)."""
    def walk(start: str, step: Any, link: str) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        seen = {start}
        frontier = [start]
        for depth in range(1, MAX_DECLARED_DEPTH + 1):
            nxt = []
            for cur in frontier:
                for t in step(cur):
                    if t in seen:
                        continue
                    seen.add(t)
                    nxt.append(t)
                    out.append({"name": schema_of.get(t, t), "type": None, "depth": depth,
                                link: schema_of.get(cur, cur)})
            frontier = nxt
        return out
    return walk(bare, medallion.upstream, "to"), walk(bare, medallion.downstream, "from")


def lineage(table: Any) -> tuple[dict[str, Any], str, list[str]]:
    """``{table, source: "uc"|"declared", upstream:[{name, type, depth, to?}], downstream:[{name, type, depth,
    from?}], tables:[selector options], note}``."""
    full = resolve_table(table)
    bare = full.split(".")[-1]
    try:
        from mdt.core import workspace

        resp = workspace.client().api_client.do(
            "GET", "/api/2.0/lineage-tracking/table-lineage",
            query={"table_name": full, "include_entity_lineage": "true"})
        raw_up = list((resp or {}).get("upstreams") or [])
        raw_down = list((resp or {}).get("downstreams") or [])
        ups = [{**x, "depth": 1} for x in (_info(i) for i in raw_up) if x]
        downs = [{**x, "depth": 1} for x in (_info(i) for i in raw_down) if x]
        entities = sorted({k for i in [*raw_up, *raw_down] if isinstance(i, dict)
                           for k in ("notebookInfos", "jobInfos", "pipelineInfos") if i.get(k)})
        if ups or downs:
            return {"table": full, "source": "uc", "upstream": ups, "downstream": downs, "entity_kinds": entities,
                    "tables": table_options(), "note": "Unity Catalog lineage (direct neighbours), read as the app "
                                                       "service principal"}, tiers.live_source(), []
        note = "Unity Catalog has no lineage recorded for this table yet — showing the declared pipeline lineage"
    except Exception as e:  # noqa: BLE001 - lineage falls back to the declared design
        note = (f"Unity Catalog lineage unavailable ({getattr(e, 'detail', None) or type(e).__name__}) — showing the "
                "declared pipeline lineage")
    ups, downs = _declared(bare, _schema_index())
    return {"table": full, "source": "declared", "upstream": ups, "downstream": downs, "entity_kinds": [],
            "tables": table_options(), "note": note}, "snapshot", [note]


def _schema_index() -> dict[str, str]:
    out: dict[str, str] = {}
    for n in [*medallion.BRONZE, *medallion.REF]:
        out[n] = f"{settings.catalog}.{settings.layer_schema('bronze')}.{n}"
    for n in medallion.SILVER:
        out[n] = f"{settings.catalog}.{settings.layer_schema('silver')}.{n}"
    for ds in contract.load().datasets.values():
        out.setdefault(ds.table, ds.full_name())
    return out


# ── audit ────────────────────────────────────────────────────────────────────────────────────────────────────
def audit(a: Actor, limit: int = 200) -> tuple[dict[str, Any], str, list[str]]:
    from mdt.core import audit as audit_mod

    uc, src, notes = tiers.read_dataset("uc_audit")
    uc = sorted(uc, key=lambda r: str(r.get("event_time") or ""), reverse=True)[:limit]
    app_rows, note = audit_mod.recent(a, limit, admin_only=False)
    srcs = [src] + (["lakebase"] if note is None else ["snapshot"])
    return {"uc": uc, "app": app_rows}, worst_source(srcs), unique_notes([*notes, *([note] if note else [])])
