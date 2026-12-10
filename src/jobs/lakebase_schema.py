"""Job task ``lakebase_schema`` — create the app's Lakebase schema and governed write tables (CONTRACT §8).

Applies ``src/sql/lakebase_schema.sql`` (``${schema}`` = ``--lakebase-schema``) in ONE transaction to database
``--lakebase-database`` on endpoint ``--lakebase-endpoint`` as the job identity, which therefore owns the schema.
Idempotent (``IF NOT EXISTS`` only; nothing is dropped or truncated). The ``serving_*`` copies are created by
``load_lakebase``; the app service principal's privileges by ``grant_app``.

Prints the resulting table list with row counts. Locally: ``python src/jobs/lakebase_schema.py --root . <args>``.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

if "--root" in sys.argv:
    _ROOT = Path(sys.argv[sys.argv.index("--root") + 1]).resolve()
    for _p in (_ROOT / "src", _ROOT / "src" / "jobs"):
        if str(_p) not in sys.path:
            sys.path.insert(0, str(_p))

DDL_FILE = Path("src") / "sql" / "lakebase_schema.sql"
WRITE_TABLES = ("live_device_alerts", "alert_triage", "recall_investigation", "recall_investigation_device",
                "recall_signature", "gdpr_request", "app_admin", "audit_log")


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S', time.gmtime())}] lakebase_schema: {msg}", flush=True)


def main(argv: list[str]) -> None:
    import adv_common as C
    from mdt import lakebase as lb

    a = C.parse_args(argv, __doc__ or "")
    schema = lb.schema_name(a.lakebase_schema)
    ddl = (Path(a.root) / DDL_FILE).read_text()
    conn = lb.connect(a.lakebase_endpoint, a.lakebase_database, f"{a.app_name}-lakebase-schema")
    try:
        n = lb.run_script(conn, ddl, {"schema": schema})
        log(f"applied {n} statements from {DDL_FILE} to {a.lakebase_database}.{schema}")
        counts = lb.table_counts(conn, schema, prefix="")
    finally:
        conn.close()
    missing = [t for t in WRITE_TABLES if t not in counts]
    if missing:
        raise RuntimeError(f"tables missing after DDL: {missing}")
    width = max(len(t) for t in counts)
    print("\n".join(f"  {schema}.{t.ljust(width)}  {counts[t]:>10,} rows" for t in sorted(counts)), flush=True)
    log(f"{len(counts)} tables in {schema} ({len(WRITE_TABLES)} operational, "
        f"{sum(1 for t in counts if t.startswith('serving_'))} serving copies)")


if __name__ == "__main__":
    main(sys.argv[1:])
