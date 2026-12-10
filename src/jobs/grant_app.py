"""Job task ``grant_app`` — least-privilege access for the app's service principal (CONTRACT §8, §9).

Resolves the SP from ``--app-name`` (``w.apps.get(name).service_principal_client_id``) and exits cleanly when the
app does not exist yet (``scripts/deploy.sh`` re-runs this task once the app is created). Idempotent.

Unity Catalog (SQL, as the job identity):
  USE CATALOG; USE SCHEMA on ``<prefix>{bronze,silver,gold,gov}``; SELECT on silver, gold and gov (bronze holds raw
  PII / PHI — the app never reads it, so it gets no SELECT there); EXECUTE on the ``<prefix>gov`` functions
  (schema-level), on ``<prefix>gold.fn_recall_impact`` and on the registered model (models are FUNCTION securables).
Lakebase:
  register the SP as a ``LAKEBASE_OAUTH_V1`` role on the branch (Postgres API; a SQL ``CREATE ROLE`` would be a
  password role its OAuth token cannot log in with), then in ``--lakebase-schema``:
  USAGE on the schema; SELECT on every ``serving_*`` table and ``live_device_alerts``; SELECT / INSERT / UPDATE /
  DELETE on the governed write tables; SELECT / INSERT only on ``audit_log`` (append-only); SELECT / INSERT / UPDATE
  on ``app_admin`` (revocation is an update, never a delete); USAGE + SELECT on the sequences; and
  ``ALTER DEFAULT PRIVILEGES`` so the ``serving_*`` tables that ``load_lakebase`` swaps in later keep SELECT.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

if "--root" in sys.argv:
    _ROOT = Path(sys.argv[sys.argv.index("--root") + 1]).resolve()
    for _p in (_ROOT / "src", _ROOT / "src" / "jobs"):
        if str(_p) not in sys.path:
            sys.path.insert(0, str(_p))

UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
WRITE_TABLES = ("alert_triage", "recall_investigation", "recall_investigation_device", "recall_signature",
                "gdpr_request")
APPEND_ONLY = ("audit_log",)
NO_DELETE = ("app_admin",)
READ_ONLY = ("live_device_alerts",)


def sp_principal(client_id: str) -> str:
    if not UUID.match(client_id or ""):
        raise ValueError(f"service principal id {client_id!r} is not an application (client) id")
    return f"`{client_id}`"


def uc_statements(catalog: str, prefix: str, client_id: str, model_exists: bool, tvf_exists: bool) -> list[str]:
    sp = sp_principal(client_id)
    cat = f"`{catalog}`"
    out = [f"GRANT USE CATALOG ON CATALOG {cat} TO {sp}",
           f"GRANT USE SCHEMA ON SCHEMA {cat}.`{prefix}bronze` TO {sp}"]
    for layer in ("silver", "gold", "gov"):
        out.append(f"GRANT USE SCHEMA, SELECT ON SCHEMA {cat}.`{prefix}{layer}` TO {sp}")
    out.append(f"GRANT EXECUTE ON SCHEMA {cat}.`{prefix}gov` TO {sp}")
    if tvf_exists:
        out.append(f"GRANT EXECUTE ON FUNCTION {cat}.`{prefix}gold`.`fn_recall_impact` TO {sp}")
    if model_exists:
        out.append(f"GRANT EXECUTE ON FUNCTION {cat}.`{prefix}gold`.`device_failure_model` TO {sp}")
    return out


def pg_statements(schema: str, role: str, serving_tables: list[str], present: set[str]) -> list[str]:
    """Postgres GRANTs for the app role (tables listed only when they exist)."""
    from mdt.lakebase import pq

    s, r = pq(schema), pq(role)
    out = [f"GRANT USAGE ON SCHEMA {s} TO {r}"]
    for t in sorted(serving_tables) + [t for t in READ_ONLY if t in present]:
        out.append(f"GRANT SELECT ON {s}.{pq(t)} TO {r}")
    for t in WRITE_TABLES:
        if t in present:
            out.append(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {s}.{pq(t)} TO {r}")
    for t in APPEND_ONLY:
        if t in present:
            out.append(f"REVOKE UPDATE, DELETE, TRUNCATE ON {s}.{pq(t)} FROM {r}")
            out.append(f"GRANT SELECT, INSERT ON {s}.{pq(t)} TO {r}")
    for t in NO_DELETE:
        if t in present:
            out.append(f"REVOKE DELETE, TRUNCATE ON {s}.{pq(t)} FROM {r}")
            out.append(f"GRANT SELECT, INSERT, UPDATE ON {s}.{pq(t)} TO {r}")
    out += [f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA {s} TO {r}",
            f"ALTER DEFAULT PRIVILEGES IN SCHEMA {s} GRANT SELECT ON TABLES TO {r}",
            f"ALTER DEFAULT PRIVILEGES IN SCHEMA {s} GRANT USAGE, SELECT ON SEQUENCES TO {r}"]
    return out


def model_exists(w, name: str) -> bool:
    from databricks.sdk.errors import NotFound, ResourceDoesNotExist

    try:
        w.registered_models.get(name)
        return True
    except (NotFound, ResourceDoesNotExist):
        return False


def function_exists(w, name: str) -> bool:
    from databricks.sdk.errors import NotFound, ResourceDoesNotExist

    try:
        w.functions.get(name)
        return True
    except (NotFound, ResourceDoesNotExist):
        return False


def main(argv: list[str]) -> None:
    import adv_common as C
    from mdt import lakebase as lb

    a = C.parse_args(argv, __doc__ or "")
    log = C.make_logger("grant_app")
    w = C.workspace_client()
    sp = C.app_service_principal(w, a.app_name)
    if not sp:
        log(f"app {a.app_name!r} does not exist in this workspace yet — nothing to grant "
            f"(scripts/deploy.sh re-runs this task after the app is created)")
        return
    log(f"app {a.app_name}: service principal {sp}")
    spark = C.spark_session()
    gold = a.schema("gold")
    stmts = uc_statements(a.catalog, a.schema_prefix, sp, model_exists(w, a.model_name),
                          function_exists(w, f"{a.catalog}.{gold}.fn_recall_impact"))
    for st in stmts:
        spark.sql(st)
        log(f"UC  {st.split(' TO ')[0]}")
    schema = lb.schema_name(a.lakebase_schema)
    log("Lakebase role: " + lb.ensure_oauth_role(w, lb.branch_of(a.lakebase_endpoint), sp,
                                                  lb.role_id_for(a.app_name)))
    conn = lb.connect(a.lakebase_endpoint, a.lakebase_database, f"{a.app_name}-grant-app", w=w)
    try:
        with conn.cursor() as cur:
            if not lb.role_exists(cur, sp):
                raise C.TaskError(f"Lakebase role {sp} is registered but not visible in pg_roles yet — re-run")
            cur.execute("SELECT tablename FROM pg_tables WHERE schemaname = %s", (schema,))
            present = {r[0] for r in cur.fetchall()}
        conn.commit()
        if not present:
            raise C.TaskError(f"Lakebase schema {schema} has no tables — run the lakebase_schema task first")
        serving = sorted(t for t in present if t.startswith("serving_"))
        pg = pg_statements(schema, sp, serving, present)
        with conn.transaction():
            with conn.cursor() as cur:
                for st in pg:
                    cur.execute(st)
        with conn.cursor() as cur:
            cur.execute("SELECT table_name, string_agg(privilege_type, ',' ORDER BY privilege_type) "
                        "FROM information_schema.role_table_grants WHERE grantee = %s AND table_schema = %s "
                        "GROUP BY table_name ORDER BY table_name", (sp, schema))
            granted = cur.fetchall()
        conn.commit()
    finally:
        conn.close()
    log(f"Lakebase {schema}: {len(pg)} statements → {len(granted)} tables granted to {sp} "
        f"({len(serving)} serving copies)")
    for t, privs in granted:
        print(f"  {t:<40} {privs}", flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
