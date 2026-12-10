"""Job task ``load_lakebase`` — Lakebase serving copies of the app's gold datasets (CONTRACT §6, §8).

For every contract dataset with ``serve_lakebase = true`` (``--datasets a,b`` limits the set; an unknown name is an
error) the task:

1. reads the Unity Catalog table with Spark — contract columns in contract order, cast to the contract type,
   ``WHERE <serve_filter>`` when the dataset declares one (e.g. the last 30 days of device health);
2. stages it in Lakebase: ``DROP``/``CREATE <schema>.serving_<name>__staging`` (Postgres types from the contract:
   STRING → text, INT → integer, BIGINT → bigint, DOUBLE → double precision, DATE → date, TIMESTAMP → timestamptz,
   BOOLEAN → boolean; primary key + comments), ``COPY`` the rows, index every declared filter column, ``ANALYZE``,
   and checks the staged count equals the UC count;
   Loaders that run at the same time (setup, stream-cycle, ml-retrain, gdpr-erasure) take turns on a session
   advisory lock, because they share the staging names.
3. swaps ALL staged tables in ONE transaction (drop the live copy, rename staging → ``serving_<name>``, rename its
   key / indexes, re-grant SELECT to the app role when it exists), so the app sees either the previous or the new
   copies, never a mix. A full load (no ``--datasets``) also drops ``serving_*`` tables the contract no longer
   declares — only that prefix, only in this schema.

Timestamps travel as ISO-8601 text with offset and dates as ``yyyy-MM-dd`` (no driver time-zone ambiguity).
"""
from __future__ import annotations

import sys
import time
from pathlib import Path
from typing import Any

if "--root" in sys.argv:
    _ROOT = Path(sys.argv[sys.argv.index("--root") + 1]).resolve()
    for _p in (_ROOT / "src", _ROOT / "src" / "jobs"):
        if str(_p) not in sys.path:
            sys.path.insert(0, str(_p))

STAGING_SUFFIX = "__staging"
LOCK_WAIT_S = 1200          # concurrent loaders (setup, stream-cycle, ml-retrain, gdpr-erasure) take turns


# ── pure rendering (unit-tested) ─────────────────────────────────────────────────────────────────────────────
def select_sql(fq: str, ds: dict[str, Any]) -> str:
    """The Spark SELECT for one dataset: contract order + types; timestamps / dates rendered as text."""
    from adv_common import q, spark_type

    parts = []
    for c in ds["columns"]:
        t = spark_type(c["type"])
        col = q(c["name"])
        if t == "TIMESTAMP":
            expr = f"date_format(CAST({col} AS TIMESTAMP), \"yyyy-MM-dd'T'HH:mm:ss.SSSSSSxxx\")"
        elif t == "DATE":
            expr = f"CAST(CAST({col} AS DATE) AS STRING)"
        else:
            expr = f"CAST({col} AS {t})"
        parts.append(f"{expr} AS {col}")
    where = f"\nWHERE {ds['serve_filter']}" if ds.get("serve_filter") else ""
    return f"SELECT {', '.join(parts)}\nFROM {fq}{where}"


def staging_name(ds: dict[str, Any]) -> str:
    from mdt.lakebase import serving_table

    return serving_table(ds["name"]) + STAGING_SUFFIX


def index_columns(ds: dict[str, Any]) -> list[str]:
    """Declared filter columns that need their own index (the PK's leading column is already indexed)."""
    pk = list(ds.get("primary_key") or [])
    cols = {c["name"] for c in ds["columns"]}
    out = []
    for f in ds.get("filters") or []:
        if f in cols and f not in out and not (pk and f == pk[0]):
            out.append(f)
    return out


def staging_ddl(schema: str, ds: dict[str, Any]) -> list[str]:
    from mdt.lakebase import pg_type, plit, pq

    t = f"{pq(schema)}.{pq(staging_name(ds))}"
    cols = [f"{pq(c['name'])} {pg_type(c['type'])}" for c in ds["columns"]]
    if ds.get("primary_key"):
        cols.append(f"CONSTRAINT {pq(staging_name(ds) + '_pkey')} PRIMARY KEY "
                    f"({', '.join(pq(k) for k in ds['primary_key'])})")
    out = [f"DROP TABLE IF EXISTS {t}", f"CREATE TABLE {t} (\n  " + ",\n  ".join(cols) + "\n)"]
    if ds.get("comment"):
        out.append(f"COMMENT ON TABLE {t} IS {plit(ds['comment'])}")
    for c in ds["columns"]:
        if c.get("comment"):
            out.append(f"COMMENT ON COLUMN {t}.{pq(c['name'])} IS {plit(c['comment'])}")
    return out


def index_ddl(schema: str, ds: dict[str, Any]) -> list[str]:
    from mdt.lakebase import pq

    t = f"{pq(schema)}.{pq(staging_name(ds))}"
    return [f"CREATE INDEX {pq(f'{staging_name(ds)}_i{i}')} ON {t} ({pq(col)})"
            for i, col in enumerate(index_columns(ds), start=1)]


def swap_sql(schema: str, ds: dict[str, Any], app_role: str | None) -> list[str]:
    """Drop the live copy and promote the staged one (names of key and indexes included)."""
    from mdt.lakebase import pq, serving_table

    live, stage = serving_table(ds["name"]), staging_name(ds)
    s = pq(schema)
    out = [f"DROP TABLE IF EXISTS {s}.{pq(live)}",
           f"ALTER TABLE {s}.{pq(stage)} RENAME TO {pq(live)}"]
    if ds.get("primary_key"):
        out.append(f"ALTER TABLE {s}.{pq(live)} RENAME CONSTRAINT {pq(stage + '_pkey')} TO {pq(live + '_pkey')}")
    for i, _col in enumerate(index_columns(ds), start=1):
        out.append(f"ALTER INDEX {s}.{pq(f'{stage}_i{i}')} RENAME TO {pq(f'{live}_i{i}')}")
    if app_role:
        out.append(f"GRANT SELECT ON {s}.{pq(live)} TO {pq(app_role)}")
    return out


def stale_tables(existing: list[str], wanted: set[str]) -> list[str]:
    """``serving_*`` tables (and leftover staging tables) the contract does not declare — the only drop targets."""
    out = []
    for t in existing:
        if not t.startswith("serving_"):
            continue
        base = t[:-len(STAGING_SUFFIX)] if t.endswith(STAGING_SUFFIX) else t
        if base not in wanted or t.endswith(STAGING_SUFFIX):
            out.append(t)
    return sorted(out)


def select_datasets(contract: dict[str, Any], names: tuple[str, ...]) -> list[dict[str, Any]]:
    serve = [d for d in contract.get("datasets", []) if d.get("serve_lakebase")]
    if not names:
        return serve
    by = {d["name"]: d for d in serve}
    unknown = [n for n in names if n not in by]
    if unknown:
        raise ValueError(f"--datasets names no serve_lakebase dataset: {unknown} (known: {sorted(by)})")
    return [by[n] for n in names]


# ── runtime ──────────────────────────────────────────────────────────────────────────────────────────────────
def acquire_loader_lock(conn: Any, schema: str, log: Any, wait_s: int = LOCK_WAIT_S) -> None:
    """Session advisory lock per schema: one loader at a time stages and swaps (the staging names are shared)."""
    key = f"{schema}:load_lakebase"
    deadline = time.time() + wait_s
    waited = False
    while True:
        with conn.cursor() as cur:
            cur.execute("SELECT pg_try_advisory_lock(hashtext(%s))", (key,))
            got = bool(cur.fetchone()[0])
        conn.commit()
        if got:
            if waited:
                log("loader lock acquired")
            return
        if time.time() > deadline:
            raise RuntimeError(f"another load_lakebase run held the loader lock for more than {wait_s} s")
        if not waited:
            log("another load_lakebase run is in progress — waiting for the loader lock")
            waited = True
        time.sleep(5)


def main(argv: list[str]) -> None:
    import adv_common as C
    from mdt import lakebase as lb

    a = C.parse_args(argv, __doc__ or "")
    log = C.make_logger("load_lakebase")
    schema = lb.schema_name(a.lakebase_schema)
    contract = C.load_contract(a.root)
    datasets = select_datasets(contract, a.datasets)
    spark = C.spark_session()
    w = C.workspace_client()
    app_role = C.app_service_principal(w, a.app_name)
    t_all = time.time()
    conn = lb.connect(a.lakebase_endpoint, a.lakebase_database, f"{a.app_name}-load-lakebase", w=w)
    report = []
    try:
        acquire_loader_lock(conn, schema, log)
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM pg_namespace WHERE nspname = %s", (schema,))
            if cur.fetchone() is None:
                raise C.TaskError(f"Lakebase schema {schema} does not exist — run the lakebase_schema task first")
            role_ok = bool(app_role) and lb.role_exists(cur, app_role)
        conn.commit()
        for ds in datasets:
            t0 = time.time()
            fq = f"{C.q(a.catalog)}.{C.q(a.physical_schema(ds['schema']))}.{C.q(ds['table'])}"
            if ds.get("kind") == "job" and not spark.catalog.tableExists(
                    f"{a.catalog}.{a.physical_schema(ds['schema'])}.{ds['table']}"):
                # a job-written table whose task has not run yet in this install (e.g. verify's dq_* results on
                # the first setup run): serve the contract-shaped empty table, never a missing one
                C.ensure_table(spark, a, contract, ds["name"])
                log(f"{fq} did not exist yet — created empty from the contract (its task writes it later)")
            have = set(spark.table(fq).columns)
            missing = [c for c in C.column_names(ds) if c not in have]
            if missing:
                raise C.TaskError(f"{fq} lacks contract columns {missing}")
            df = spark.sql(select_sql(fq, ds))
            uc_rows = df.count()
            with conn.transaction():
                with conn.cursor() as cur:
                    for st in staging_ddl(schema, ds):
                        cur.execute(st)
                    written = lb.copy_rows(cur, schema, staging_name(ds), C.column_names(ds),
                                           (tuple(r) for r in df.toLocalIterator()))
                    for st in index_ddl(schema, ds):
                        cur.execute(st)
                    cur.execute(f"ANALYZE {lb.pq(schema)}.{lb.pq(staging_name(ds))}")
                    cur.execute(f"SELECT count(*) FROM {lb.pq(schema)}.{lb.pq(staging_name(ds))}")
                    staged = int(cur.fetchone()[0])
            if not (uc_rows == written == staged):
                raise C.TaskError(f"{ds['name']}: UC {uc_rows} rows, COPY wrote {written}, staged {staged}")
            report.append([lb.serving_table(ds["name"]), uc_rows, staged, f"{time.time() - t0:.1f}s"])
            log(f"staged {lb.serving_table(ds['name'])}: {staged:,} rows ({time.time() - t0:.1f} s)")
        dropped: list[str] = []
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute("SET LOCAL lock_timeout = '60s'")
                for ds in datasets:
                    for st in swap_sql(schema, ds, app_role if role_ok else None):
                        cur.execute(st)
                if not a.datasets:
                    cur.execute("SELECT tablename FROM pg_tables WHERE schemaname = %s", (schema,))
                    wanted = {lb.serving_table(d["name"]) for d in datasets}
                    dropped = stale_tables([r[0] for r in cur.fetchall()], wanted)
                    for t in dropped:
                        cur.execute(f"DROP TABLE {lb.pq(schema)}.{lb.pq(t)}")
        counts = lb.table_counts(conn, schema)
    finally:
        conn.close()
    rows = []
    for name, uc_rows, staged, took in report:
        live = counts.get(name)
        rows.append((name, f"{uc_rows:,}", f"{live:,}" if live is not None else "missing",
                     "ok" if live == uc_rows else "MISMATCH", took))
    print(C.table_report(rows, ("serving table", "uc rows", "lakebase rows", "check", "load")), flush=True)
    bad = [r[0] for r in rows if r[3] != "ok"]
    if bad:
        raise C.TaskError(f"serving copies do not match Unity Catalog after the swap: {bad}")
    log(f"{len(rows)} serving tables swapped in one transaction into {a.lakebase_database}.{schema} "
        f"({sum(r[2] for r in report):,} rows, {time.time() - t_all:.0f} s); stale dropped: {dropped or 'none'}; "
        f"app role {'granted SELECT' if role_ok else 'not registered yet (grant_app)'}")


if __name__ == "__main__":
    main(sys.argv[1:])
