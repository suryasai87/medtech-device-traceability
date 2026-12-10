"""Job task ``governance_apply`` — classification tags, comments, the persona grants plan, the policy and
classification inventories, and the analyst recall-impact table function (CONTRACT §6 governance tables, §9).

1. The governance evidence tables (``classification_inventory``, ``policy_inventory``, ``grant_plan``,
   ``audit_events``, ``gdpr_erasure_log``) from their contract datasets (IF NOT EXISTS).
2. ``src/sql/functions/fn_recall_impact.sql``: ``<prefix>gold.fn_recall_impact(lot_ids STRING)``.
3. Unity Catalog tags on every table of ``<catalog>.<prefix>{bronze,silver,gold,gov}`` — table tags ``classification``
   (phi | pii | confidential | public), ``data_layer``, ``source_system``; column tags ``classification`` +
   ``pii_type`` on every personal-data column. The rules (:data:`COLUMN_RULES`) match column names, so new
   columns are classified without a code change; the table classification is the most sensitive column class.
4. Table / column comments from ``app/mdt/data/contract.json`` where Unity Catalog has none (pipeline datasets carry
   their own comments from their definitions).
5. Grants plan ``src/sql/governance/apply_grants.sql``: each GRANT runs only when its group exists (workspace SCIM);
   every privilege is recorded in ``grant_plan`` as APPLIED / SKIPPED_NO_GROUP / FAILED. Groups are never created;
   ``users`` / ``account users`` / ``admins`` are refused outright.
6. ``classification_inventory`` and ``policy_inventory`` are READ BACK from ``information_schema`` (tags, row
   filters, column masks actually attached) — never a declared list.
"""
from __future__ import annotations

import argparse
import datetime as dt
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

if "--root" in sys.argv:
    _ROOT = Path(sys.argv[sys.argv.index("--root") + 1]).resolve()
    for _p in (_ROOT / "src", _ROOT / "src" / "jobs"):
        if str(_p) not in sys.path:
            sys.path.insert(0, str(_p))

LAYERS = ("bronze", "silver", "gold", "gov")
CLASS_RANK = {"public": 0, "confidential": 1, "pii": 2, "phi": 3}
FORBIDDEN_PRINCIPALS = {"users", "account users", "admins", "all users"}
GOV_DATASETS = ("classification", "policies", "grant_plan", "uc_audit", "gdpr_log")
GRANTS_SQL = Path("src") / "sql" / "governance" / "apply_grants.sql"
TVF_SQL = Path("src") / "sql" / "functions" / "fn_recall_impact.sql"

# (table regex, column regex, classification, pii_type) — first match wins; names compared lower-case.
COLUMN_RULES: tuple[tuple[str, str, str, str], ...] = (
    (r".*", r"patient_mrn(__c)?|mrn", "phi", "medical_record_number"),
    (r".*", r"patient_initials(__c)?", "phi", "patient_initials"),
    (r".*", r"patient_birth_year(__c)?|birth_year", "phi", "birth_year"),
    (r".*", r"patient_sex(__c)?", "phi", "sex"),
    (r".*", r"patient_token", "phi", "pseudonymous_patient_id"),
    (r".*implant.*|.*device_trace.*|.*recall_affected.*|.*recall_impact.*", r"implant_date(__c)?", "phi",
     "date_of_service"),
    (r".*implant.*", r"age_band|sex", "phi", "quasi_identifier"),
    (r".*pii_vault.*", r"value", "phi", "vault_value"),
    (r".*pii_vault.*", r"subject_id", "pii", "subject_id"),
    (r".*", r"surgeon_name(__c)?", "pii", "hcp_name"),
    (r".*", r"e?mail|smtp_addr|email_address", "pii", "email"),
    (r".*", r"phone|telf1|mobile(phone)?", "pii", "phone"),
    (r".*", r"first_?name", "pii", "first_name"),
    (r".*", r"last_?name", "pii", "last_name"),
    (r".*", r"contact_token", "pii", "pseudonymous_contact_id"),
    (r".*", r"gdpr_consent(__c)?", "pii", "consent"),
    (r".*sf_contact.*|.*silver_contact.*", r"id|contact_id|title|mailing_?country", "pii", "contact_attribute"),
    (r".*", r"contactid|contact_id", "pii", "contact_id"),
    (r".*sap_kna1.*", r"stras|pstlz", "confidential", "organization_address"),
    (r".*sf_case.*|.*qms_complaint.*|.*bronze_.*", r"description", "pii", "free_text"),
    (r".*audit_events.*", r"user_identity|source_ip", "pii", "user_identity"),
    (r".*region_access.*|.*pii_readers.*", r"principal|granted_by", "pii", "user_identity"),
    (r".*gdpr_erasure_log.*", r"subject_id", "pii", "subject_id"),
)

PUBLIC_TABLES = re.compile(r"^ref_(country|product|failure_mode|alarm_code)$")
SOURCE_BY_PREFIX = (("bronze_sap_", "sap_erp"), ("bronze_sf_", "salesforce"), ("bronze_mes_", "mes"),
                    ("bronze_iot_", "iot"), ("bronze_qms_", "qms"), ("ref_", "reference"))
SOURCE_BY_ENTITY = {
    "material": "sap_erp", "supplier": "sap_erp", "customer": "sap_erp", "delivery_serial": "sap_erp",
    "account": "salesforce", "contact": "salesforce", "pii_vault": "salesforce", "asset": "salesforce",
    "implant": "salesforce", "case": "salesforce", "lot": "sap_erp,mes,qms", "genealogy": "mes",
    "serial": "mes", "process_measurement": "mes", "device_telemetry": "iot", "complaint": "qms", "ncr": "qms",
    "capa": "qms", "recall": "qms", "coa": "qms", "quarantine": "sap_erp,salesforce,mes,iot,qms",
}
SOURCE_BY_GOLD = (
    (r"device_trace|recall_affected|market_exposure|recall_summary|recall_scope", "sap_erp,salesforce,mes,iot,qms"),
    (r"lot_closure|genealogy_edges|lot_summary|supplier_quality", "sap_erp,mes,qms"),
    (r"quality_kpis|complaint", "sap_erp,mes,salesforce,qms"),
    (r"spc_points|ncr_pareto", "mes,qms"),
    (r"device_health|device_features|stream_progress|failure|ml_|lead_time", "iot,mes,qms"),
    (r"dim_customer", "sap_erp,salesforce"),
    (r"dq_|pipeline_event_log|ref_truth", "lakehouse"),
)


@dataclass(frozen=True)
class Grant:
    principal: str
    securable_type: str
    securable: str
    privileges: tuple[str, ...]
    statement: str

    @property
    def securable_label(self) -> str:
        return f"{self.securable_type} {self.securable}"


def parse_args(argv: list[str]) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=(__doc__ or "").strip().splitlines()[0])
    ap.add_argument("--root", required=True)
    ap.add_argument("--catalog", required=True)
    ap.add_argument("--schema-prefix", default="mdt_")
    return ap.parse_known_args(argv)[0]


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S', time.gmtime())}] governance_apply: {msg}", flush=True)


# ── pure rules + rendering (unit-tested) ──────────────────────────────────────────────────────────────────────
def lit(value: object) -> str:
    """Spark SQL string literal: backslash escapes (a doubled quote would silently drop the quote)."""
    s = " ".join(str(value if value is not None else "").split())
    return "'" + s.replace("\\", "\\\\").replace("'", "\\'") + "'"


def q(name: str) -> str:
    if not name or "`" in name:
        raise ValueError(f"invalid identifier {name!r}")
    return f"`{name}`"


def classify_column(table: str, column: str) -> tuple[str, str] | None:
    """``(classification, pii_type)`` for a personal-data column, else None."""
    t, c = table.lower(), column.lower()
    for t_rx, c_rx, cls, ptype in COLUMN_RULES:
        if re.fullmatch(t_rx, t) and re.fullmatch(c_rx, c):
            return cls, ptype
    return None


def is_internal(table: str) -> bool:
    """Pipeline-internal backing tables (``__materialization_*``, ``__apply_changes_storage_*``)."""
    return table.startswith("__")


def layer_of(schema: str, prefix: str) -> str:
    layer = schema[len(prefix):] if schema.startswith(prefix) else schema
    return "governance" if layer == "gov" else layer


def source_system(schema_layer: str, table: str) -> str:
    t = table.lower()
    for pre, src in SOURCE_BY_PREFIX:
        if t.startswith(pre):
            return src
    if schema_layer == "silver" and t.startswith("silver_"):
        return SOURCE_BY_ENTITY.get(t[len("silver_"):], "lakehouse")
    if schema_layer == "governance":
        return "unity_catalog" if "audit" in t else "governance"
    for rx, src in SOURCE_BY_GOLD:
        if re.search(rx, t):
            return src
    return "lakehouse"


def table_tags(schema_layer: str, table: str, column_classes: Iterable[str]) -> dict[str, str]:
    classes = list(column_classes)
    if classes:
        cls = max(classes, key=lambda c: CLASS_RANK[c])
        if CLASS_RANK[cls] < CLASS_RANK["confidential"]:
            cls = "confidential"
    else:
        cls = "public" if PUBLIC_TABLES.match(table.lower()) else "confidential"
    return {"classification": cls, "data_layer": schema_layer, "source_system": source_system(schema_layer, table)}


# Governed tags (account-level tag policies) may restrict a key to a vocabulary. A value outside it is mapped when a
# faithful mapping exists, and the project's exact value is then kept under the ungoverned twin key ``mdt_<key>``
# for EVERY object (decided per key over the whole run, so consumers find one consistent key).
TWIN_PREFIX = "mdt_"
GOVERNED_MAP = {"classification": {"phi": "restricted", "pii": "restricted"},
                "pii_type": {"first_name": "name", "last_name": "name", "hcp_name": "name",
                             "organization_address": "address"},
                "data_layer": {}, "source_system": {}}


def fetch_policies(w: Any, keys: Iterable[str]) -> dict[str, list[str] | None]:
    """Allowed values per tag key: None = ungoverned, [] = governed with free values."""
    from databricks.sdk.errors import NotFound, ResourceDoesNotExist

    out: dict[str, list[str] | None] = {}
    for k in sorted(set(keys)):
        try:
            tp = w.tag_policies.get_tag_policy(tag_key=k)
            out[k] = [str(v.name) for v in (tp.values or [])]
        except (NotFound, ResourceDoesNotExist):
            out[k] = None
    return out


def _allowed(policies: dict[str, list[str] | None], key: str, value: str) -> str | None:
    """The policy's spelling of ``value`` (case-insensitive) when allowed, else None."""
    allowed = policies.get(key)
    if allowed is None or not allowed:
        return value
    return {a.lower(): a for a in allowed}.get(value.lower())


def twin_keys(desired: Iterable[dict[str, str]], policies: dict[str, list[str] | None]) -> set[str]:
    """Governed keys for which at least one value of this run is outside the vocabulary."""
    out = set()
    for tags in desired:
        for k, v in tags.items():
            if _allowed(policies, k, v) is None:
                out.add(k)
    return out


def resolve_tags(desired: dict[str, str], policies: dict[str, list[str] | None], twins: set[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for k, v in desired.items():
        hit = _allowed(policies, k, v)
        if hit is None:
            mapped = GOVERNED_MAP.get(k, {}).get(v)
            hit = _allowed(policies, k, mapped) if mapped else None
        if hit is not None:
            out[k] = hit
        if k in twins:
            out[TWIN_PREFIX + k] = v
    return out


ALTER_KIND = {"MATERIALIZED_VIEW": "MATERIALIZED VIEW", "STREAMING_TABLE": "STREAMING TABLE", "VIEW": "VIEW",
              "METRIC_VIEW": "VIEW"}


def tag_statements(fq: str, table_type: str, ttags: dict[str, str],
                   ctags: dict[str, dict[str, str]]) -> list[str]:
    """``SET TAG`` statements for one table (works for tables, views, materialized views and streaming tables)."""
    del table_type  # SET TAG ON TABLE addresses every relation kind
    out = [f"SET TAG ON TABLE {fq} {q(k)} = {q(v)}" for k, v in sorted(ttags.items())]
    for col, tags in sorted(ctags.items()):
        out += [f"SET TAG ON COLUMN {fq}.{q(col)} {q(k)} = {q(v)}" for k, v in sorted(tags.items())]
    return out


def comment_statements(fq: str, table_type: str, table_comment: str | None,
                       column_comments: dict[str, str]) -> list[str]:
    kind = ALTER_KIND.get(table_type.upper(), "TABLE")
    out = []
    if table_comment:
        out.append(f"COMMENT ON TABLE {fq} IS {lit(table_comment)}")
    for col, text in sorted(column_comments.items()):
        out.append(f"ALTER {kind} {fq} ALTER COLUMN {q(col)} COMMENT {lit(text)}")
    return out


_GRANT_RX = re.compile(
    r"^GRANT\s+(?P<privs>.+?)\s+ON\s+(?P<type>CATALOG|SCHEMA|TABLE|VOLUME|FUNCTION|VIEW)\s+(?P<name>\S+)\s+"
    r"TO\s+`(?P<principal>[^`]+)`$", re.IGNORECASE | re.DOTALL)


def parse_grants(sql_text: str) -> list[Grant]:
    """Every GRANT of the plan (template variables already rendered). Anything else in the file is an error."""
    from mdt.lakebase import split_sql

    out = []
    for st in split_sql(sql_text):
        flat = " ".join(st.split())
        m = _GRANT_RX.match(flat)
        if not m:
            raise ValueError(f"not a plan GRANT statement: {flat[:120]}")
        principal = m.group("principal")
        if principal.strip().lower() in FORBIDDEN_PRINCIPALS:
            raise ValueError(f"the grants plan must never grant to {principal!r}")
        privs = tuple(p.strip().upper() for p in m.group("privs").split(","))
        out.append(Grant(principal, m.group("type").upper(), m.group("name").replace("`", ""), privs, flat))
    return out


def plan_rows(grants: list[Grant], existing_groups: set[str], results: dict[str, str | None],
              at: dt.datetime) -> list[tuple[Any, ...]]:
    """grant_plan rows: one per (grant, privilege). ``results[statement]`` = None when it ran, else the error."""
    rows = []
    for g in grants:
        for priv in g.privileges:
            if g.principal not in existing_groups:
                status, detail = "SKIPPED_NO_GROUP", f"group {g.principal} does not exist in this workspace"
            elif results.get(g.statement) is None and g.statement in results:
                status, detail = "APPLIED", g.statement
            else:
                status, detail = "FAILED", (results.get(g.statement) or "not executed")[:500]
            rows.append((g.principal, g.securable_label, priv, status, detail, at))
    return rows


# ── runtime ──────────────────────────────────────────────────────────────────────────────────────────────────
def render(root: Path, rel: Path, values: dict[str, str]) -> str:
    from mdt.lakebase import render_sql

    return render_sql((root / rel).read_text(), values)


def run_sql_file(spark: Any, root: Path, rel: Path, values: dict[str, str]) -> int:
    from mdt.lakebase import split_sql

    stmts = split_sql(render(root, rel, values))
    for st in stmts:
        spark.sql(st)
    return len(stmts)


def existing_groups(w: Any, names: Iterable[str]) -> set[str]:
    found = set()
    for n in sorted(set(names)):
        hits = list(w.groups.list(filter=f'displayName eq "{n}"', attributes="id,displayName"))
        if any(getattr(g, "display_name", None) == n for g in hits):
            found.add(n)
    return found


def run_parallel(spark: Any, statements: list[str], workers: int = 8) -> dict[str, str | None]:
    def one(st: str) -> tuple[str, str | None]:
        try:
            spark.sql(st)
            return st, None
        except Exception as e:  # noqa: BLE001 — recorded per statement, summarized, never swallowed silently
            return st, f"{type(e).__name__}: {str(e).strip().splitlines()[0][:300]}"

    with ThreadPoolExecutor(max_workers=workers) as ex:
        return dict(ex.map(one, statements))


def main(argv: list[str]) -> None:
    import adv_common as C

    a = C.parse_args(argv, __doc__ or "")
    root, cat, pre = a.root, a.catalog, a.schema_prefix
    spark = C.spark_session()
    w = C.workspace_client()
    contract = C.load_contract(root)
    schemas = {layer: f"{pre}{layer}" for layer in LAYERS}
    values = {"catalog": cat, **schemas}
    fqs = {name: C.ensure_table(spark, a, contract, name) for name in GOV_DATASETS}
    log(f"governance tables ensured: {', '.join(fqs.values())}")
    run_sql_file(spark, root, TVF_SQL, values)
    log(f"created {cat}.{schemas['gold']}.fn_recall_impact ({TVF_SQL})")

    in_list = ", ".join(lit(s) for s in schemas.values())
    # pipeline-internal backing tables (__materialization_*, __apply_changes_storage_*) are not governed objects
    # (filtered in Python: information_schema pushes startswith / LIKE down with '_' as a wildcard)
    tables = [r for r in spark.sql(
        f"SELECT table_schema, table_name, table_type, comment FROM {q(cat)}.information_schema.tables "
        f"WHERE table_schema IN ({in_list})").collect() if not is_internal(r["table_name"])]
    cols = [r for r in spark.sql(
        f"SELECT table_schema, table_name, column_name, comment FROM {q(cat)}.information_schema.columns "
        f"WHERE table_schema IN ({in_list})").collect() if not is_internal(r["table_name"])]
    by_table: dict[tuple[str, str], list[Any]] = {}
    for c in cols:
        by_table.setdefault((c["table_schema"], c["table_name"]), []).append(c)
    log(f"{len(tables)} tables / views and {len(cols)} columns in {', '.join(schemas.values())}")

    # 3. classification tags (governed-tag aware)
    plan_tags: list[tuple[str, str, dict[str, str], dict[str, dict[str, str]]]] = []
    for t in tables:
        layer = layer_of(t["table_schema"], pre)
        ctags = {}
        for c in by_table.get((t["table_schema"], t["table_name"]), []):
            hit = classify_column(t["table_name"], c["column_name"])
            if hit:
                ctags[c["column_name"]] = {"classification": hit[0], "pii_type": hit[1]}
        ttags = table_tags(layer, t["table_name"], [v["classification"] for v in ctags.values()])
        fq = f"{q(cat)}.{q(t['table_schema'])}.{q(t['table_name'])}"
        plan_tags.append((fq, t["table_type"] or "MANAGED", ttags, ctags))
    desired = [tt for _f, _k, tt, _c in plan_tags] + [ct for _f, _k, _t, cs in plan_tags for ct in cs.values()]
    policies = fetch_policies(w, {k for d in desired for k in d})
    twins = twin_keys(desired, policies)
    governed = {k: v for k, v in policies.items() if v is not None}
    log(f"tag policies: governed keys {sorted(governed) or 'none'}; exact project values kept under "
        f"{sorted(TWIN_PREFIX + k for k in twins) or 'the contract keys'}")
    tag_sql: list[str] = []
    for fq, kind, ttags, ctags in plan_tags:
        tag_sql += tag_statements(fq, kind, resolve_tags(ttags, policies, twins),
                                  {c: resolve_tags(v, policies, twins) for c, v in ctags.items()})
    res = run_parallel(spark, tag_sql)
    failed = {s: e for s, e in res.items() if e}
    log(f"tags: {len(res) - len(failed)}/{len(res)} SET TAG statements applied")
    for s, e in list(failed.items())[:10]:
        log(f"  tag FAILED: {s[:140]} → {e}")
    if failed and len(failed) == len(res):
        raise RuntimeError("no classification tag could be applied — see the errors above")

    # 4. comments from the contract where UC has none
    have = {(t["table_schema"], t["table_name"]): t for t in tables}
    com_sql: list[str] = []
    for ds in contract.get("datasets", []):
        schema = a.physical_schema(ds["schema"])
        t = have.get((schema, ds["table"]))
        if t is None:
            continue
        uc_cols = {c["column_name"]: c["comment"] for c in by_table.get((schema, ds["table"]), [])}
        missing_cols = {c["name"]: c["comment"] for c in ds.get("columns", [])
                        if c.get("comment") and c["name"] in uc_cols and not uc_cols[c["name"]]}
        fq = f"{q(cat)}.{q(schema)}.{q(ds['table'])}"
        com_sql += comment_statements(fq, t["table_type"] or "MANAGED",
                                      ds.get("comment") if not t["comment"] else None, missing_cols)
    cres = run_parallel(spark, com_sql)
    cfail = {s: e for s, e in cres.items() if e}
    log(f"comments: {len(cres) - len(cfail)}/{len(cres)} applied where Unity Catalog had none")
    for s, e in list(cfail.items())[:5]:
        log(f"  comment FAILED: {s[:120]} → {e}")

    # 5. grants plan
    grants = parse_grants(render(root, GRANTS_SQL, values))
    groups = existing_groups(w, (g.principal for g in grants))
    log(f"grants plan: {len(grants)} GRANT statements for {len({g.principal for g in grants})} personas; "
        f"groups present: {sorted(groups) or 'none'}")
    gres = run_parallel(spark, [g.statement for g in grants if g.principal in groups], workers=4)
    now = dt.datetime.now(dt.timezone.utc)
    rows = plan_rows(grants, groups, gres, now)
    n_plan = C.overwrite_rows(spark, fqs["grant_plan"], C.dataset(contract, "grant_plan"), rows)
    summary: dict[str, int] = {}
    for r in rows:
        summary[r[3]] = summary.get(r[3], 0) + 1
    log(f"grant_plan: {n_plan} privileges — {summary}")

    # 6. inventories read back from information_schema
    tag_rows = [r for r in spark.sql(
        f"SELECT concat_ws('.', catalog_name, schema_name, table_name) AS full_name, table_name, '' AS "
        f"column_name, tag_name AS tag_key, tag_value FROM {q(cat)}.information_schema.table_tags "
        f"WHERE schema_name IN ({in_list}) UNION ALL "
        f"SELECT concat_ws('.', catalog_name, schema_name, table_name), table_name, column_name, tag_name, tag_value "
        f"FROM {q(cat)}.information_schema.column_tags WHERE schema_name IN ({in_list})").collect()
        if not is_internal(r["table_name"])]
    n_cls = C.overwrite_rows(spark, fqs["classification"], C.dataset(contract, "classification"),
                             [(r["full_name"], r["column_name"], r["tag_key"], r["tag_value"]) for r in tag_rows])
    pol = spark.sql(
        f"WITH fn AS (SELECT concat_ws('.', routine_catalog, routine_schema, routine_name) AS fname, comment "
        f"FROM {q(cat)}.information_schema.routines) "
        f"SELECT concat_ws('.', r.table_catalog, r.table_schema, r.table_name) AS full_name, "
        f"coalesce(r.target_columns, '') AS column_name, 'ROW_FILTER' AS policy_type, r.filter_name AS function_name, "
        f"fn.comment AS description FROM {q(cat)}.information_schema.row_filters r "
        f"LEFT JOIN fn ON fn.fname = r.filter_name WHERE r.table_schema IN ({in_list}) UNION ALL "
        f"SELECT concat_ws('.', m.table_catalog, m.table_schema, m.table_name), m.column_name, 'COLUMN_MASK', "
        f"m.mask_name, fn.comment FROM {q(cat)}.information_schema.column_masks m "
        f"LEFT JOIN fn ON fn.fname = m.mask_name WHERE m.table_schema IN ({in_list})").collect()
    n_pol = C.overwrite_rows(spark, fqs["policies"], C.dataset(contract, "policies"), [tuple(r) for r in pol])
    kinds: dict[str, int] = {}
    for r in pol:
        kinds[r["policy_type"]] = kinds.get(r["policy_type"], 0) + 1
    log(f"classification_inventory: {n_cls} tags · policy_inventory: {n_pol} policies {kinds}")
    if n_pol == 0:
        log("WARNING: no row filter / column mask is attached to any table in these schemas")


if __name__ == "__main__":
    main(sys.argv[1:])
