"""ER payload for ``GET /api/data-model`` (er-data-model skill): Architecture → Domains → Entities → Columns.

* ``tables`` — every contract dataset (gold data products, job-written ML / DQ tables, governance datasets), the
  bronze landing tables (CONTRACT §4) and silver tables (§5) and the extra governance mapping tables (``medallion``),
  every Lakebase ``serving_<dataset>`` copy and the ``mdt_ops`` operational tables (§8). Each carries id
  (``<schema>.<table>``), layer, store (``uc`` | ``lakebase``), columns (live UC types + comments when the warehouse
  answers, else the declared ones), primary key (declared, else the leading ``*_id`` column → ``inferred``), row count
  (gold ``table_inventory`` written by ``verify``) and ``lane`` (bronze / silver / gold / ml / gov / lakebase).
* ``domains`` — the contract's 7 domains; every table in exactly ONE (dataset ``domain``; bronze / silver / ops via
  ``medallion.DOMAIN_OF``; serving copies follow their dataset; anything unmapped → "Other").
* ``relationships`` — the contract's declared logical FKs + declared Lakebase ↔ UC links (serving copy of, alert
  triage → live alert → gold alert, investigation devices → device trace). Ends that do not resolve to a known table
  AND column are dropped with a note. Logical only: Delta / UC do not enforce FKs.
* ``architecture`` — SAP / Salesforce / MES / IoT / QMS as systems of record OUTSIDE the boundary ("referenced,
  never written") → landing volume + Auto Loader → bronze → silver → gold → ML / streaming alerts → Lakebase → app,
  with Unity Catalog governance across.
"""
from __future__ import annotations

import re
from typing import Any

from mdt.core import contract, medallion, tiers, uc_meta
from mdt.core.config import settings
from mdt.core.contract import Dataset
from mdt.core.envelope import worst_source

DOMAINS = [("Traceability", "Serial / UDI → components → lots → plant → shipment → customer → install / implant."),
           ("Manufacturing Quality", "MES process data, SPC, NCRs, CAPAs, supplier CoAs and supplier quality."),
           ("Post-market", "Service cases, complaints, MDR / vigilance reporting and complaint signal detection."),
           ("Recall", "Recalls / field actions, genealogy scope vs QMS scope, investigations and e-signatures."),
           ("Telemetry & ML", "Connected-device telemetry, health, streaming alerts, failure-risk model."),
           ("Data Quality", "Expectations, quarantine, DQ / truth tests and the table inventory."),
           ("Governance", "PII vault, classification, row filters / column masks, grants, audit, GDPR, admins.")]
OTHER = ("Other", "Tables whose domain is not one of the declared domains.")
ML_TABLES = {"device_failure_risk", "device_failure_risk_history", "ml_model_metrics", "ml_feature_importance",
             "ml_lead_time", "gold_device_features_weekly"}
_ID_COL = re.compile(r"^[a-z0-9_]*_id$")


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(s).lower()).strip("-") or "domain"


def infer_primary_key(columns: list[dict[str, Any]]) -> list[str]:
    names = [str(c.get("name") or "") for c in columns]
    return [names[0]] if names and _ID_COL.match(names[0]) else []


def _cols(decl: list[tuple[str, str]], live: dict[str, Any] | None) -> list[dict[str, Any]]:
    if live and live.get("column_list"):
        return [dict(c) for c in live["column_list"]]
    return [{"name": n, "type": t, "comment": ""} for n, t in decl]


def _lane(layer: str, table: str) -> str:
    if table in ML_TABLES:
        return "ml"
    if layer in ("ref", "bronze"):
        return "bronze"
    return layer if layer in ("silver", "gold", "gov", "lakebase") else "gold"


def _entry(name: str, schema: str, layer: str, columns: list[dict[str, Any]], comment: str, domain: str,
           pk: list[str] | None, *, store: str = "uc", dataset: str | None = None, **extra: Any) -> dict[str, Any]:
    pk_src = "declared" if pk else None
    if not pk:
        pk = infer_primary_key(columns)
        pk_src = "inferred" if pk else None
    full = (f"{settings.lakebase_database}.{schema}.{name}" if store == "lakebase"
            else f"{settings.catalog}.{schema}.{name}")
    return {"name": name, "table": f"{schema}.{name}", "dataset": dataset, "schema": schema, "full_name": full,
            "layer": layer, "lane": "lakebase" if store == "lakebase" else _lane(layer, name), "store": store,
            "comment": comment, "columns": columns, "primary_key": pk, "primary_key_source": pk_src,
            "row_count": None, "row_count_source": None, "_domain": domain, **extra}


def _dataset_entry(ds: Dataset, live: dict[str, Any] | None) -> dict[str, Any]:
    cols_live = (live or {}).get("columns") or {}
    columns = [{"name": c.name, "type": c.type, "comment": cols_live.get(c.name) or c.comment} for c in ds.columns]
    schema = ds.physical_schema()
    layer = "gov" if schema == settings.layer_schema("gov") else ds.layer
    return _entry(ds.table, schema, layer, columns, (live or {}).get("comment") or ds.comment, ds.domain,
                  list(ds.primary_key), dataset=ds.name, filters=list(ds.filters), serve_lakebase=ds.serve_lakebase,
                  kind=ds.extra.get("kind"))


def tables(live: dict[str, dict[str, Any]], c: contract.Contract) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for ds in c.datasets.values():
        e = _dataset_entry(ds, live.get(ds.table_id()))
        out.append(e)
        seen.add(e["table"])
    bronze, silver, gov = (settings.layer_schema(x) for x in ("bronze", "silver", "gov"))
    for name, (system, path, cols) in medallion.BRONZE.items():
        tid = f"{bronze}.{name}"
        if tid not in seen:
            out.append(_entry(name, bronze, "bronze", _cols(cols + medallion.INGEST_COLS, live.get(tid)),
                              (live.get(tid) or {}).get("comment") or
                              f"{medallion.SYSTEMS[system]['label']} landing ({path}) as delivered, via Auto Loader.",
                              medallion.DOMAIN_OF.get(name, OTHER[0]), None, source_system=system))
            seen.add(tid)
    for name, cols in medallion.REF.items():
        tid = f"{bronze}.{name}"
        if tid not in seen:
            out.append(_entry(name, bronze, "ref", _cols(cols, live.get(tid)),
                              (live.get(tid) or {}).get("comment") or "Reference data (materialized view).",
                              medallion.DOMAIN_OF.get(name, OTHER[0]), None))
            seen.add(tid)
    for name, (comment, cols) in medallion.SILVER.items():
        tid = f"{silver}.{name}"
        if tid not in seen:
            out.append(_entry(name, silver, "silver", _cols(cols, live.get(tid)),
                              (live.get(tid) or {}).get("comment") or comment,
                              medallion.DOMAIN_OF.get(name, OTHER[0]), medallion.SILVER_PK.get(name)))
            seen.add(tid)
    for name, (comment, cols) in medallion.GOV_EXTRA.items():
        tid = f"{gov}.{name}"
        if tid not in seen:
            out.append(_entry(name, gov, "gov", _cols(cols, live.get(tid)), comment,
                              medallion.DOMAIN_OF.get(name, "Governance"), None))
            seen.add(tid)
    lb = settings.lakebase_schema
    for ds in c.datasets.values():
        if ds.serve_lakebase:
            out.append(_entry(ds.serving_table, lb, "lakebase",
                              [{"name": col.name, "type": col.type, "comment": col.comment} for col in ds.columns],
                              f"Lakebase serving copy of {ds.table} (loaded by load_lakebase; indexed on the primary "
                              "key + declared filters).", ds.domain, list(ds.primary_key), store="lakebase",
                              dataset=ds.name))
    health = c.get("health_alerts")
    for name, meta in medallion.OPS_TABLES.items():
        cols = [{"name": n, "type": t, "comment": ""} for n, t in meta["columns"]]
        if not cols and health is not None:
            cols = [{"name": col.name, "type": col.type, "comment": col.comment} for col in health.columns]
        out.append(_entry(name, lb, "lakebase", cols, meta["comment"], meta["domain"], list(meta["pk"]),
                          store="lakebase"))
    return out


def _end(raw: str, by_bare: dict[str, str], known: set[str]) -> tuple[str, list[str]] | None:
    s = str(raw or "").strip()
    m = re.match(r"^(?P<t>.+)\.\((?P<cols>[^)]*)\)$", s)
    if m:
        tpart, cols = m["t"], [x.strip() for x in m["cols"].split(",") if x.strip()]
    else:
        if "." not in s:
            return None
        tpart, col = s.rsplit(".", 1)
        cols = [col]
    if tpart in known:
        return tpart, cols
    tid = by_bare.get(tpart.split(".")[-1])
    return (tid, cols) if tid else None


def declared_links(c: contract.Contract) -> list[dict[str, Any]]:
    lb = settings.lakebase_schema
    out: list[dict[str, Any]] = []
    for ds in c.datasets.values():
        if ds.serve_lakebase and ds.primary_key:
            cols = list(ds.primary_key)
            end = cols[0] if len(cols) == 1 else f"({','.join(cols)})"
            out.append({"from": f"{lb}.{ds.serving_table}.{end}", "to": f"{ds.table_id()}.{end}",
                        "label": "serving copy of"})
    health = c.get("health_alerts")
    trace = c.get("device_trace")
    out.append({"from": f"{lb}.alert_triage.alert_id", "to": f"{lb}.live_device_alerts.alert_id",
                "label": "triage of live alert"})
    if health is not None:
        out.append({"from": f"{lb}.live_device_alerts.alert_id", "to": f"{health.table_id()}.alert_id",
                    "label": "streamed upsert of"})
    out.append({"from": f"{lb}.recall_investigation_device.investigation_id",
                "to": f"{lb}.recall_investigation.investigation_id", "label": "device in scope of"})
    out.append({"from": f"{lb}.recall_signature.investigation_id",
                "to": f"{lb}.recall_investigation.investigation_id", "label": "e-signature on"})
    if trace is not None:
        out.append({"from": f"{lb}.recall_investigation_device.serial_number",
                    "to": f"{trace.table_id()}.serial_number", "label": "frozen copy of device"})
        out.append({"from": f"{lb}.live_device_alerts.serial_number", "to": f"{trace.table_id()}.serial_number",
                    "label": "alert on device"})
    return out


def relationships(tabs: list[dict[str, Any]], c: contract.Contract) -> tuple[list[dict[str, Any]], int]:
    known = {t["table"] for t in tabs}
    cols_of = {t["table"]: {col["name"] for col in t["columns"]} for t in tabs}
    layer_of = {t["table"]: t["layer"] for t in tabs}
    by_bare: dict[str, str] = {}
    for t in tabs:
        by_bare.setdefault(t["name"], t["table"])
    rels: list[dict[str, Any]] = []
    dropped = 0
    for i, r in enumerate([*c.relationships, *declared_links(c)], start=1):
        f = _end(r.get("from", ""), by_bare, known)
        to = _end(r.get("to", ""), by_bare, known)
        if not f or not to or not set(f[1]) <= cols_of.get(f[0], set()) or not set(to[1]) <= cols_of.get(to[0], set()):
            dropped += 1
            continue
        fmt = lambda tid, cs: f"{tid}.{cs[0]}" if len(cs) == 1 else f"{tid}.({','.join(cs)})"  # noqa: E731
        kind = "lakebase" if "lakebase" in (layer_of[f[0]], layer_of[to[0]]) else (
            "within" if layer_of[f[0]] == layer_of[to[0]] else "medallion")
        rels.append({"id": f"rel-{i:03d}", "from": fmt(*f), "to": fmt(*to), "label": str(r.get("label") or ""),
                     "from_table": f[0], "from_columns": f[1], "to_table": to[0], "to_columns": to[1],
                     "kind": kind, "enforced": False})
    return rels, dropped


def domains(tabs: list[dict[str, Any]], c: contract.Contract) -> tuple[list[dict[str, Any]], list[str]]:
    declared = [(str(d["name"]), str(d.get("description") or d.get("summary") or "")) for d in c.domains] or DOMAINS
    meta = {n: {"id": slug(n), "name": n, "summary": s} for n, s in [*declared, OTHER]}
    acc: dict[str, list[str]] = {}
    unknown: set[str] = set()
    for t in tabs:
        dom = t.pop("_domain", "") or ""
        if dom not in meta:
            if dom:
                unknown.add(dom)
            dom = OTHER[0]
        t["domain"] = meta[dom]["id"]
        acc.setdefault(dom, []).append(t["table"])
    layer_of = {t["table"]: t["layer"] for t in tabs}
    out = []
    for name in [n for n, _ in declared] + [OTHER[0]]:
        ids = acc.get(name)
        if not ids:
            continue
        d = meta[name]
        out.append({"id": d["id"], "name": d["name"], "summary": d["summary"], "description": d["summary"],
                    "tables": ids, "table_count": len(ids), "layers": list(dict.fromkeys(layer_of[i] for i in ids))})
    notes = [f"Domains not declared in contract.domains: {', '.join(sorted(unknown))}"] if unknown else []
    return out, notes


def _facts(*pairs: tuple[str, Any]) -> list[dict[str, str]]:
    return [{"label": k, "value": str(v)} for k, v in pairs if v not in (None, "")]


def architecture(tabs: list[dict[str, Any]]) -> dict[str, Any]:
    def stats(pred: Any) -> tuple[int, int | None]:
        ts = [t for t in tabs if pred(t)]
        rows = [t.get("row_count") for t in ts]
        total = sum(r for r in rows if isinstance(r, int)) if ts and all(isinstance(r, int) for r in rows) else None
        return len(ts), total

    bronze_ids = {t["name"]: t["table"] for t in tabs if t["layer"] == "bronze"}
    nodes: list[dict[str, Any]] = []
    for row, (sid, meta) in enumerate(medallion.SYSTEMS.items()):
        targets = sorted(bronze_ids[n] for n, (sys, _, _) in medallion.BRONZE.items() if sys == sid and n in bronze_ids)
        nodes.append({"id": f"sor-{sid.lower()}", "label": meta["label"], "vendor": meta["detail"], "kind": "external",
                      "zone": "outside", "col": 0, "row": row, "logo": None,
                      "mono": "".join(w[0] for w in meta["label"].split() if w[0].isalpha())[:2].upper(),
                      "summary": meta["detail"], "items": [f"{n} ← {p}" for n, (s, p, _) in medallion.BRONZE.items()
                                                           if s == sid],
                      "facts": _facts(("Route", meta["route"]), ("Write-back", "None — referenced, never written")),
                      "targets": targets})

    def layer(nid: str, title: str, pred: Any, col: int, row: int, lane: str, products: list[str], summary: str,
              schema: str | None) -> dict[str, Any]:
        n, rows = stats(pred)
        return {"id": nid, "label": title, "kind": "layer", "zone": "inside", "col": col, "row": row, "lane": lane,
                "products": products, "schema": schema, "tables": n, "rows": rows, "summary": summary,
                "facts": _facts(("Schema", f"{settings.catalog}.{schema}" if schema else None), ("Tables", n),
                                ("Rows", f"{rows:,}" if isinstance(rows, int) else None))}

    lb_n = sum(1 for t in tabs if t["store"] == "lakebase")
    nodes += [
        layer("bronze", "Bronze · landing", lambda t: t["layer"] in ("bronze", "ref"), 1, 1, "bronze",
              ["unity-catalog", "delta-lake", "auto-loader"],
              "Auto Loader streaming tables over the landing volume, as delivered + ingest metadata, rescued data kept.",
              settings.layer_schema("bronze")),
        layer("silver", "Silver · conformed", lambda t: t["layer"] == "silver", 2, 1, "silver",
              ["unity-catalog", "delta-lake", "lakeflow"],
              "Typed, deduplicated, ISO / UTC conformed; expectations + quarantine; SCD2 customers; tokenized PII.",
              settings.layer_schema("silver")),
        layer("gold", "Gold · data products", lambda t: t["layer"] == "gold" and t["lane"] == "gold", 3, 1, "gold",
              ["unity-catalog", "delta-lake", "lakeflow"],
              "Device trace, lot closure, quality KPIs, complaint signals, SPC, recall scope, market exposure.",
              settings.layer_schema("gold")),
        layer("ml", "ML · failure model", lambda t: t["lane"] == "ml", 4, 0, "ml", ["mlflow", "unity-catalog"],
              "Weekly features → HistGradientBoosting (MLflow, UC model alias champion) → risk scores, lead time.",
              settings.layer_schema("gold")),
        {"id": "stream", "label": "Streaming alerts", "kind": "service", "zone": "inside", "col": 4, "row": 2,
         "lane": "gold", "products": ["spark-structured-streaming"], "tables": 2, "rows": None,
         "summary": "Structured Streaming over silver telemetry: watermark, 1-day windows, rules → MERGE gold alerts + "
                    "upsert Lakebase live alerts.", "facts": _facts(("Trigger", "availableNow (serverless)"))},
        {"id": "lakebase", "label": f"Lakebase · {settings.lakebase_schema}", "kind": "store", "zone": "inside",
         "col": 5, "row": 1, "lane": "lakebase", "products": ["lakebase"], "tables": lb_n, "rows": None,
         "summary": "Serving copies of the hot gold datasets, live alerts, and the app's governed writes + audit.",
         "facts": _facts(("Project", settings.lakebase_project), ("Database", settings.lakebase_database),
                         ("Schema", settings.lakebase_schema), ("Tables", lb_n))},
        {"id": "app", "label": "Databricks App", "kind": "app", "zone": "inside", "col": 6, "row": 1,
         "products": ["databricks-apps"], "summary": "Reads governed data products; writes only its own Lakebase "
                                                     "tables (triage, investigations, e-signatures, GDPR requests).",
         "facts": _facts(("Write-back to source systems", "None"))},
        {"id": "governance", "label": "Unity Catalog governance", "kind": "governance", "zone": "inside", "col": 3,
         "row": 3, "products": ["unity-catalog"], "tables": stats(lambda t: t["layer"] == "gov")[0], "rows": None,
         "summary": "Tags, row filters (region), column masks (contact PII), PII vault, grants, lineage, audit.",
         "facts": _facts(("Schema", f"{settings.catalog}.{settings.layer_schema('gov')}"))},
    ]
    ids = {n["id"] for n in nodes}
    edge_defs = [(f"sor-{s.lower()}", "bronze", "landing volume · Auto Loader — referenced, never written", "read")
                 for s in medallion.SYSTEMS]
    edge_defs += [("bronze", "silver", "expectations · dedup · SCD2 · tokenize", "flow"),
                  ("silver", "gold", "data products (SDP)", "flow"),
                  ("gold", "ml", "features → train / score", "flow"),
                  ("silver", "stream", "telemetry stream", "flow"),
                  ("gold", "lakebase", "serving copies (load_lakebase)", "publish"),
                  ("ml", "lakebase", "risk scores", "publish"),
                  ("stream", "lakebase", "live alerts upsert", "publish"),
                  ("lakebase", "app", "low-latency reads", "publish"),
                  ("gold", "app", "warehouse fallback", "publish"),
                  ("app", "lakebase", "governed writes + audit", "write"),
                  ("governance", "silver", "masks · row filters", "govern"),
                  ("governance", "gold", "grants · lineage", "govern")]
    edges = [{"id": f"arch-{a}-{b}", "from": a, "to": b, "label": lab, "kind": k}
             for a, b, lab, k in edge_defs if a in ids and b in ids]
    return {"title": "MedTech device traceability — systems of record to decisions (synthetic)",
            "boundary": "Databricks", "nodes": nodes, "edges": edges}


def build() -> tuple[dict[str, Any], str, list[str]]:
    """``(payload, source, notes)``."""
    c = contract.load()
    notes = list(c.notes[:5])
    live, why = uc_meta.tables()
    if why:
        notes.append(f"Columns and comments are the declared ones (live Unity Catalog metadata unavailable: {why})")
    tabs = tables(live if not why else {}, c)
    inv_src = "snapshot"
    if c.get("table_inventory") is not None:
        inv, inv_src, inv_notes = tiers.read_dataset("table_inventory")
        counts = {str(r.get("full_name")): r.get("rows") for r in inv}
        for t in tabs:
            if t["store"] == "uc" and isinstance(counts.get(t["full_name"]), int):
                t["row_count"], t["row_count_source"] = counts[t["full_name"]], "table_inventory"
        notes += [f"table_inventory: {n}" for n in inv_notes]
    rels, dropped = relationships(tabs, c)
    if dropped:
        notes.append(f"{dropped} declared relationship(s) skipped: an end table or column is not in the model")
    doms, dnotes = domains(tabs, c)
    lb = settings.lakebase_schema
    payload = {
        "title": "Device traceability data model — systems of record to columns (synthetic)",
        "catalog": settings.catalog,
        "schemas": [{"name": settings.layer_schema(lay), "layer": lay,
                     "full_name": f"{settings.catalog}.{settings.layer_schema(lay)}"}
                    for lay in ("bronze", "silver", "gold", "gov")],
        "lakebase": {"schema": lb, "database": settings.lakebase_database, "project": settings.lakebase_project,
                     "tier": "lakebase"},
        "tables": tabs, "domains": doms, "relationships": rels,
        "primary_keys": {t["table"]: t["primary_key"] for t in tabs if t["primary_key"]},
        "architecture": architecture(tabs),
        "contract": {"version": c.version, "as_of": c.as_of, "seed": c.seed, "datasets": len(c.datasets)},
        "counts": {"tables": len(tabs), "uc": sum(1 for t in tabs if t["store"] == "uc"),
                   "lakebase": sum(1 for t in tabs if t["store"] == "lakebase"), "relationships": len(rels)},
        "synthetic": True,
    }
    source = worst_source([inv_src, "warehouse" if not why else "snapshot"])
    return payload, source, [*notes, *dnotes]


def minimal(reason: str) -> dict[str, Any]:
    """The degraded payload when building failed (the client derives the rest)."""
    return {"title": "Device traceability data model", "tables": [], "domains": [], "relationships": [],
            "architecture": {"nodes": [], "edges": []}, "synthetic": True, "error": reason}
