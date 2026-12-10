"""Setup task — verify the deployment (CONTRACT §6 items 27–29, §9, §12). Fails the run on any FAIL.

CONTRACT    every contract.json dataset exists in Unity Catalog with exactly the contract's columns (name + type)
DQ          per-dataset primary-key uniqueness and non-emptiness + ``src/sql/tests/dq_checks.sql``
TRUTH       every planted signal S1–S7 re-found from the tables (``src/sql/tests/truth_checks.sql`` + S6 here)
GOVERNANCE  policy functions exist; row filters on gold_complaints / silver_pii_vault and column masks on
            silver_contact are in force; tokens are keyed (dq_checks.sql ``gov.*``)
LAKEBASE    every ``serve_lakebase`` dataset's ``serving_<name>`` copy has the UC row count (``serve_filter``
            applied), through ``mdt.lakebase`` (DATA-ADV)

Writes ``mdt_gold.dq_test_results`` (append, one run_id per run), ``mdt_gold.dq_expectation_results`` (every
expectation of every update in ``mdt_gold.pipeline_event_log``) and ``mdt_gold.dq_table_inventory`` (every table in
the four project schemas). Raises at the end when any test FAILED (a serverless task fails on the exception).
"""
from __future__ import annotations

import datetime as _dt
import json
import sys
import uuid

if "--root" not in sys.argv:
    raise SystemExit("--root <bundle file path> is required")
sys.path.insert(0, sys.argv[sys.argv.index("--root") + 1].rstrip("/") + "/src")

from mdt import jobargs  # noqa: E402
from mdt.dq import split_sql  # noqa: E402

SPARK_TYPES = {"string": "STRING", "int": "INT", "integer": "INT", "bigint": "BIGINT", "long": "BIGINT",
               "double": "DOUBLE", "date": "DATE", "timestamp": "TIMESTAMP", "boolean": "BOOLEAN"}
RESULT_COLS = ["run_id", "run_ts", "test_id", "category", "description", "status", "observed", "expected"]


class Results:
    def __init__(self, run_id: str, run_ts: _dt.datetime):
        self.run_id, self.run_ts, self.rows = run_id, run_ts, []

    def add(self, test_id, category, description, ok, observed, expected, status=None):
        st = status or ("PASS" if ok else "FAIL")
        self.rows.append((self.run_id, self.run_ts, str(test_id), category, str(description)[:500], st,
                          str(observed)[:1000], str(expected)[:500]))


def load_contract(root: str) -> dict:
    with open(f"{root}/app/mdt/data/contract.json", encoding="utf-8") as fh:
        return json.load(fh)


def spark_type(dt) -> str:
    s = dt.simpleString()
    return SPARK_TYPES.get(s, s.upper())


def contract_stage(spark, a, c: dict, res: Results) -> set[str]:
    present = set()
    for ds in c["datasets"]:
        fq = f"`{a.catalog}`.`{a.physical_schema(ds['schema'])}`.`{ds['table']}`"
        expected = [(col["name"], col["type"]) for col in ds["columns"]]
        try:
            schema = spark.table(fq).schema
        except Exception as e:  # noqa: BLE001 - missing table = failed contract test
            res.add(f"contract.{ds['name']}", "CONTRACT", f"{ds['table']} exists with the contract columns", False,
                    f"{type(e).__name__}: {str(e).splitlines()[0][:200]}", f"{len(expected)} columns")
            continue
        present.add(ds["name"])
        got = [(f.name, spark_type(f.dataType)) for f in schema.fields]
        missing = [f"{n} {t}" for n, t in expected if (n, t) not in got]
        extra = [f"{n} {t}" for n, t in got if (n, t) not in expected]
        res.add(f"contract.{ds['name']}", "CONTRACT", f"{ds['table']} exists with the contract columns",
                not missing and not extra,
                "ok" if not missing and not extra else f"missing={missing} extra={extra}", f"{len(expected)} columns")
    return present


def generated_dq(spark, a, c: dict, present: set[str], res: Results) -> None:
    for ds in c["datasets"]:
        if ds["name"] not in present:
            continue
        fq = f"`{a.catalog}`.`{a.physical_schema(ds['schema'])}`.`{ds['table']}`"
        pk = ", ".join(f"`{k}`" for k in ds["primary_key"])
        try:
            row = spark.sql(f"SELECT count(*) AS n, count(DISTINCT {pk}) AS k FROM {fq}").first()
        except Exception as e:  # noqa: BLE001
            res.add(f"dq.pk.{ds['name']}", "DQ", "primary key unique", False, type(e).__name__, "unique")
            continue
        res.add(f"dq.pk.{ds['name']}", "DQ", f"primary key ({pk}) unique", row["n"] == row["k"],
                f"rows={row['n']} distinct_keys={row['k']}", "rows = distinct keys")
        if ds["kind"] == "pipeline":
            res.add(f"dq.not_empty.{ds['name']}", "DQ", f"{ds['table']} is populated", row["n"] > 0, row["n"], "> 0")


def sql_tests(spark, a, path: str, res: Results) -> None:
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    for k, v in {"${catalog}": a.catalog, "${bronze}": a.schema("bronze"), "${silver}": a.schema("silver"),
                 "${gold}": a.schema("gold"), "${gov}": a.schema("gov"), "${secret_scope}": a.secret_scope}.items():
        text = text.replace(k, v)
    for i, stmt in enumerate(split_sql(text)):
        try:
            rows = spark.sql(stmt).collect()
        except Exception as e:  # noqa: BLE001 - a broken check is a failed check
            head = stmt.split("'", 2)[1] if "'" in stmt else f"stmt{i}"
            res.add(head, "DQ", "check query failed", False, f"{type(e).__name__}: {str(e).splitlines()[0][:300]}",
                    "query runs")
            continue
        for r in rows:
            res.add(r["test_id"], r["category"], r["description"], r["status"] == "PASS", r["observed"],
                    r["expected"], status=r["status"])


def s6_check(spark, a, res: Results) -> None:
    from synthetic import calibration as cal

    subject = cal.S6["contact_id"]
    n_bronze = spark.sql(f"SELECT count(*) AS n FROM `{a.catalog}`.`{a.schema('bronze')}`.bronze_sf_contact "
                         f"WHERE Id = '{subject}'").first()["n"]
    n_log = 0
    if spark.catalog.tableExists(f"{a.catalog}.{a.schema('gov')}.gdpr_erasure_log"):
        n_log = spark.sql(f"SELECT count(*) AS n FROM `{a.catalog}`.`{a.schema('gov')}`.gdpr_erasure_log "
                          f"WHERE subject_id = '{subject}'").first()["n"]
    res.add("s6.erasure_subject", "TRUTH", f"GDPR demo subject {subject} present (or erased with evidence)",
            n_bronze > 0 or n_log > 0, f"bronze_rows={n_bronze}, erasure_log_rows={n_log}",
            "bronze_rows > 0 or erasure_log_rows > 0")


def governance_stage(w, a, res: Results) -> None:
    gov = a.schema("gov")
    for fn in ("fn_region_filter", "fn_mask_email", "fn_mask_phone", "fn_mask_name", "fn_pii_vault_filter"):
        try:
            w.functions.get(f"{a.catalog}.{gov}.{fn}")
            res.add(f"gov.function.{fn}", "GOVERNANCE", f"{gov}.{fn} exists", True, "exists", "exists")
        except Exception as e:  # noqa: BLE001
            res.add(f"gov.function.{fn}", "GOVERNANCE", f"{gov}.{fn} exists", False, type(e).__name__, "exists")
    checks = [(f"{a.catalog}.{a.schema('gold')}.gold_complaints", "fn_region_filter", "region"),
              (f"{a.catalog}.{a.schema('silver')}.silver_pii_vault", "fn_pii_vault_filter", "pii_class")]
    for full, fn, col in checks:
        try:
            t = w.tables.get(full)
            rf = t.row_filter
            ok = rf is not None and rf.function_name.endswith(fn) and list(rf.input_column_names or []) == [col]
            obs = f"{rf.function_name} ON ({','.join(rf.input_column_names or [])})" if rf else "none"
        except Exception as e:  # noqa: BLE001
            ok, obs = False, type(e).__name__
        res.add(f"gov.row_filter.{full.split('.')[-1]}", "GOVERNANCE", f"row filter {fn} on {full}", ok, obs,
                f"{fn} ON ({col})")
    want = {"first_name": "fn_mask_name", "last_name": "fn_mask_name", "email": "fn_mask_email",
            "phone": "fn_mask_phone"}
    full = f"{a.catalog}.{a.schema('silver')}.silver_contact"
    try:
        cols = {c.name: c for c in (w.tables.get(full).columns or [])}
        got = {k: (cols[k].mask.function_name if k in cols and cols[k].mask else None) for k in want}
        ok = all(got[k] and got[k].endswith(v) for k, v in want.items())
        obs = json.dumps(got)
    except Exception as e:  # noqa: BLE001
        ok, obs = False, type(e).__name__
    res.add("gov.column_masks.silver_contact", "GOVERNANCE", "column masks on silver_contact names / email / phone",
            ok, obs, json.dumps(want))


def lakebase_stage(spark, w, a, c: dict, present: set[str], res: Results) -> None:
    serve = [d for d in c["datasets"] if d.get("serve_lakebase")]
    try:
        from mdt import lakebase
    except Exception as e:  # noqa: BLE001
        for d in serve:
            res.add(f"lakebase.{d['name']}", "LAKEBASE", "serving copy row count = UC", False,
                    f"mdt.lakebase unavailable: {type(e).__name__}", "equal")
        return
    try:
        conn = lakebase.connect(a.lakebase_endpoint, a.lakebase_database, application_name=f"{a.app_name}-verify", w=w)
    except Exception as e:  # noqa: BLE001
        for d in serve:
            res.add(f"lakebase.{d['name']}", "LAKEBASE", "serving copy row count = UC", False,
                    f"connect failed: {type(e).__name__}: {str(e)[:160]}", "equal")
        return
    try:
        counts = lakebase.table_counts(conn, a.lakebase_schema, prefix="serving_")
        for d in serve:
            st = lakebase.serving_table(d["name"])
            if d["name"] not in present:
                res.add(f"lakebase.{d['name']}", "LAKEBASE", f"{st} row count = UC", False, "UC table missing",
                        "equal")
                continue
            fq = f"`{a.catalog}`.`{a.physical_schema(d['schema'])}`.`{d['table']}`"
            where = f" WHERE {d['serve_filter']}" if d.get("serve_filter") else ""
            n_uc = spark.sql(f"SELECT count(*) AS n FROM {fq}{where}").first()["n"]
            n_pg = counts.get(st)
            res.add(f"lakebase.{d['name']}", "LAKEBASE", f"{a.lakebase_schema}.{st} row count = UC{where}",
                    n_pg == n_uc, f"lakebase={n_pg} uc={n_uc}", "equal")
    finally:
        conn.close()


def expectation_results(spark, a) -> int:
    ev = f"`{a.catalog}`.`{a.schema('gold')}`.pipeline_event_log"
    if not spark.catalog.tableExists(f"{a.catalog}.{a.schema('gold')}.pipeline_event_log"):
        jobargs.log("pipeline_event_log not found; dq_expectation_results left unchanged")
        return 0
    df = spark.sql(f"""
        WITH e AS (
          SELECT origin.update_id AS update_id, timestamp AS ts,
                 explode(from_json(details:flow_progress:data_quality:expectations,
                         'array<struct<name:string,dataset:string,passed_records:bigint,failed_records:bigint>>')) AS x
          FROM {ev}
          WHERE event_type = 'flow_progress' AND details:flow_progress:data_quality:expectations IS NOT NULL)
        SELECT update_id, max(ts) AS update_ts, x.dataset AS dataset, x.name AS expectation,
               sum(x.passed_records) AS passed_records, sum(x.failed_records) AS failed_records,
               CASE WHEN sum(x.passed_records) + sum(x.failed_records) = 0 THEN NULL
                    ELSE sum(x.passed_records) / (sum(x.passed_records) + sum(x.failed_records)) END AS pass_rate
        FROM e GROUP BY update_id, x.dataset, x.name""")
    out = f"`{a.catalog}`.`{a.schema('gold')}`.dq_expectation_results"
    df.select("update_id", "update_ts", "dataset", "expectation", "passed_records", "failed_records",
              df.pass_rate.cast("double").alias("pass_rate")) \
        .write.mode("overwrite").option("overwriteSchema", "true").saveAsTable(out)
    return spark.table(out).count()


def table_inventory(spark, w, a) -> int:
    from synthetic import calibration as cal  # noqa: F401 - keeps the import graph explicit for the job env
    from mdt.dq import source_system

    rows = []
    for layer in ("bronze", "silver", "gold", "gov"):
        schema = a.schema(layer)
        for t in w.tables.list(catalog_name=a.catalog, schema_name=schema):
            if t.name.startswith("__") or t.name.startswith("event_log"):
                continue
            ttype = getattr(t.table_type, "value", str(t.table_type))
            try:
                n = spark.sql(f"SELECT count(*) AS n FROM `{a.catalog}`.`{schema}`.`{t.name}`").first()["n"]
            except Exception:  # noqa: BLE001 - views over removed objects, permission gaps
                n = None
            modified = _dt.datetime.fromtimestamp(t.updated_at / 1000, tz=_dt.timezone.utc) if t.updated_at else None
            rows.append((t.full_name, layer, source_system(t.name) if layer == "bronze" else None, ttype, n, modified,
                         t.comment))
    from pyspark.sql.types import (LongType, StringType, StructField, StructType, TimestampType)

    schema = StructType([StructField("full_name", StringType()), StructField("layer", StringType()),
                         StructField("source_system", StringType()), StructField("table_type", StringType()),
                         StructField("rows", LongType()), StructField("last_modified", TimestampType()),
                         StructField("comment", StringType())])
    out = f"`{a.catalog}`.`{a.schema('gold')}`.dq_table_inventory"
    spark.createDataFrame(rows, schema).write.mode("overwrite").option("overwriteSchema", "true").saveAsTable(out)
    return len(rows)


def write_results(spark, a, res: Results) -> None:
    from pyspark.sql.types import StringType, StructField, StructType, TimestampType

    schema = StructType([StructField("run_id", StringType()), StructField("run_ts", TimestampType()),
                         StructField("test_id", StringType()), StructField("category", StringType()),
                         StructField("description", StringType()), StructField("status", StringType()),
                         StructField("observed", StringType()), StructField("expected", StringType())])
    out = f"`{a.catalog}`.`{a.schema('gold')}`.dq_test_results"
    spark.sql(f"CREATE TABLE IF NOT EXISTS {out} (run_id STRING, run_ts TIMESTAMP, test_id STRING, category STRING, "
              f"description STRING, status STRING, observed STRING, expected STRING) "
              f"COMMENT 'verify results: contract, data-quality, planted-signal truth, governance and Lakebase parity "
              f"tests. Synthetic data.'")
    df = spark.createDataFrame(res.rows, schema)
    df.select(*["run_id", "run_ts", "test_id", "category", "description", "status", "observed", "expected"]) \
        .write.mode("append").saveAsTable(out)


def comment_tables(spark, a, c: dict) -> None:
    for ds in c["datasets"]:
        if ds["table"] in ("dq_test_results", "dq_expectation_results", "dq_table_inventory"):
            fq = f"`{a.catalog}`.`{a.physical_schema(ds['schema'])}`.`{ds['table']}`"
            spark.sql(f"COMMENT ON TABLE {fq} IS '{ds['comment'].replace(chr(39), chr(39) * 2)}'")
            for col in ds["columns"]:
                cmt = col["comment"].replace("'", "''")
                spark.sql(f"ALTER TABLE {fq} ALTER COLUMN `{col['name']}` COMMENT '{cmt}'")


def main() -> None:
    a = jobargs.parse(description=__doc__)
    spark = jobargs.spark_session()
    w = jobargs.workspace_client()
    c = load_contract(a.root)
    run_ts = _dt.datetime.now(tz=_dt.timezone.utc)
    res = Results(f"verify-{run_ts:%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:6]}", run_ts)
    # first run only: create verify's own outputs so the contract test can find them
    write_results(spark, a, Results(res.run_id, run_ts))
    gold = f"{a.catalog}.{a.schema('gold')}"
    if not spark.catalog.tableExists(f"{gold}.dq_expectation_results"):
        expectation_results(spark, a)
    if not spark.catalog.tableExists(f"{gold}.dq_table_inventory"):
        table_inventory(spark, w, a)
    comment_tables(spark, a, c)
    present = contract_stage(spark, a, c, res)
    # parity BEFORE verify rewrites its own outputs: load_lakebase (the task before verify) copied them as they are now
    lakebase_stage(spark, w, a, c, present, res)
    n_exp = expectation_results(spark, a)
    generated_dq(spark, a, c, present, res)
    sql_tests(spark, a, f"{a.root}/src/sql/tests/dq_checks.sql", res)
    sql_tests(spark, a, f"{a.root}/src/sql/tests/truth_checks.sql", res)
    s6_check(spark, a, res)
    governance_stage(w, a, res)
    write_results(spark, a, res)
    n_inv = table_inventory(spark, w, a)                     # again, so the inventory counts this run's results
    by = {}
    for r in res.rows:
        by.setdefault(r[3], {}).setdefault(r[5], 0)
        by[r[3]][r[5]] += 1
    for r in res.rows:
        if r[5] != "PASS":
            jobargs.log(f"{r[5]:4s} {r[3]:10s} {r[2]}: observed {r[6]} | expected {r[7]}")
    jobargs.log(f"verify {res.run_id}: {json.dumps(by, sort_keys=True)}; expectations rows {n_exp}; "
                f"inventory {n_inv} tables")
    failed = [r for r in res.rows if r[5] == "FAIL"]
    if failed:
        raise RuntimeError(f"{len(failed)} verify test(s) failed: " + ", ".join(r[2] for r in failed[:25]))


if __name__ == "__main__":
    main()
