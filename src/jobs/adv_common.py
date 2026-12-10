"""Shared runtime helpers for the DATA-ADV job tasks (governance, streaming, ML, Lakebase, GDPR).

Every task is a serverless ``spark_python_task`` started with ``--root ${workspace.file_path}`` plus the job
parameters of CONTRACT §9 as ``--kebab-case`` arguments; :func:`parse_args` uses the shared parser
``mdt.jobargs.parser`` (unknown extra arguments are ignored so a job can add parameters without breaking older
tasks).

Unity Catalog names: the contract (``app/mdt/data/contract.json``) names schemas with the canonical prefix ``mdt_``;
:meth:`Args.schema` maps a layer (``bronze`` / ``silver`` / ``gold`` / ``gov``) to this install's
``<schema_prefix><layer>``. Job-written tables are created from their contract dataset (column order, types and
comments), so the contract check in ``verify`` and the Lakebase serving copy see exactly the declared shape.
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Sequence

CANONICAL_PREFIX = "mdt_"
LAYERS = ("bronze", "silver", "gold", "gov")
CONTRACT_JSON = Path("app") / "mdt" / "data" / "contract.json"
_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_PREFIX = re.compile(r"^[a-z][a-z0-9_]*_$")
_TYPES = {"STRING", "INT", "BIGINT", "DOUBLE", "DATE", "TIMESTAMP", "BOOLEAN", "FLOAT", "SMALLINT"}


class TaskError(RuntimeError):
    """The task cannot do its job; the message says what to fix. Raised so the run fails loudly."""


@dataclass(frozen=True)
class Args:
    root: Path
    catalog: str
    schema_prefix: str
    warehouse_id: str
    lakebase_endpoint: str
    lakebase_database: str
    lakebase_schema: str
    secret_scope: str
    app_name: str
    deployer: str
    experiment_path: str
    request_id: str
    job_run_id: str
    datasets: tuple[str, ...]

    def schema(self, layer: str) -> str:
        if layer not in LAYERS:
            raise TaskError(f"unknown layer {layer!r}")
        return f"{self.schema_prefix}{layer}"

    def physical_schema(self, contract_schema: str) -> str:
        """``mdt_gold`` (contract) → ``<schema_prefix>gold``."""
        if not contract_schema.startswith(CANONICAL_PREFIX):
            raise TaskError(f"contract schema {contract_schema!r} does not start with {CANONICAL_PREFIX!r}")
        return self.schema_prefix + contract_schema[len(CANONICAL_PREFIX):]

    def fq(self, layer: str, table: str) -> str:
        """Back-quoted ``catalog.<prefix>layer.table``."""
        return f"{q(self.catalog)}.{q(self.schema(layer))}.{q(ident(table))}"

    def plain(self, layer: str, table: str) -> str:
        return f"{self.catalog}.{self.schema(layer)}.{ident(table)}"

    @property
    def model_name(self) -> str:
        return f"{self.catalog}.{self.schema('gold')}.device_failure_model"

    @property
    def checkpoint_root(self) -> str:
        return f"/Volumes/{self.catalog}/{self.schema('bronze')}/checkpoints"

    @property
    def landing_root(self) -> str:
        return f"/Volumes/{self.catalog}/{self.schema('bronze')}/landing"


def parse_args(argv: Sequence[str], description: str = "") -> Args:
    """The shared job command line (``mdt.jobargs.parser``, DATA-CORE) plus ``--job-run-id`` (gdpr-erasure)."""
    from mdt import jobargs

    ap = jobargs.parser((description or "").strip().splitlines()[0] if description else "")
    if "--job-run-id" not in ap._option_string_actions:  # noqa: SLF001 — argparse has no public lookup
        ap.add_argument("--job-run-id", default="")
    ns, _unknown = ap.parse_known_args(list(argv))
    a = Args(root=Path(ns.root).resolve(), catalog=ns.catalog.strip(), schema_prefix=(ns.schema_prefix or "mdt_").strip(),
             warehouse_id=(ns.warehouse_id or "").strip(), lakebase_endpoint=(ns.lakebase_endpoint or "").strip(),
             lakebase_database=(ns.lakebase_database or "databricks_postgres").strip(),
             lakebase_schema=(ns.lakebase_schema or "mdt_ops").strip(), secret_scope=(ns.secret_scope or "").strip(),
             app_name=(ns.app_name or "").strip(), deployer=(ns.deployer or "").strip(),
             experiment_path=(ns.experiment_path or "").strip(), request_id=(ns.request_id or "").strip(),
             job_run_id=(getattr(ns, "job_run_id", "") or "").strip(),
             datasets=tuple(d.strip() for d in (ns.datasets or "").split(",") if d.strip()))
    problems = []
    if not _IDENT.match(a.catalog.replace("-", "_")):
        problems.append(f"catalog {a.catalog!r}")
    if not _PREFIX.match(a.schema_prefix):
        problems.append(f"schema_prefix {a.schema_prefix!r} (lowercase, ends with '_')")
    if not a.root.is_dir():
        problems.append(f"root {a.root} is not a directory")
    if problems:
        raise TaskError("invalid task parameters: " + "; ".join(problems))
    return a


# ── quoting ──────────────────────────────────────────────────────────────────────────────────────────────────
def ident(name: str) -> str:
    if not _IDENT.match(name or ""):
        raise TaskError(f"invalid SQL identifier {name!r}")
    return name


def q(name: str) -> str:
    """Back-quoted Spark identifier."""
    if not name or "`" in name:
        raise TaskError(f"invalid identifier {name!r}")
    return f"`{name}`"


def lit(value: object) -> str:
    """Spark SQL string literal: backslash escapes (a doubled quote ``''`` silently loses the quote in Spark)."""
    s = " ".join(str(value if value is not None else "").split())
    return "'" + s.replace("\\", "\\\\").replace("'", "\\'") + "'"


# ── contract ─────────────────────────────────────────────────────────────────────────────────────────────────
def load_contract(root: Path) -> dict[str, Any]:
    path = root / CONTRACT_JSON
    if not path.exists():
        raise TaskError(f"{path} is missing — the app contract is part of the bundle")
    return json.loads(path.read_text())


def dataset(contract: dict[str, Any], name: str) -> dict[str, Any]:
    for d in contract.get("datasets", []):
        if d.get("name") == name:
            return d
    raise TaskError(f"contract has no dataset {name!r}")


def column_names(ds: dict[str, Any]) -> list[str]:
    return [c["name"] for c in ds["columns"]]


def spark_type(t: str) -> str:
    u = re.sub(r"\s+", "", str(t)).upper()
    if u not in _TYPES and not re.match(r"^DECIMAL\(\d+,\d+\)$", u):
        raise TaskError(f"unsupported contract type {t!r}")
    return u


def create_table_sql(fq: str, ds: dict[str, Any]) -> str:
    """``CREATE TABLE IF NOT EXISTS`` with the contract's columns (order, types, comments); PK columns NOT NULL."""
    pk = set(ds.get("primary_key") or [])
    cols = []
    for c in ds["columns"]:
        nn = " NOT NULL" if c["name"] in pk else ""
        cm = f" COMMENT {lit(c['comment'])}" if c.get("comment") else ""
        cols.append(f"  {q(ident(c['name']))} {spark_type(c['type'])}{nn}{cm}")
    comment = f"\nCOMMENT {lit(ds['comment'])}" if ds.get("comment") else ""
    return f"CREATE TABLE IF NOT EXISTS {fq} (\n" + ",\n".join(cols) + f"\n) USING DELTA{comment}"


def ensure_table(spark: Any, a: Args, contract: dict[str, Any], name: str) -> str:
    """Create the job-written table of contract dataset ``name`` when missing; returns its back-quoted name and
    fails when an existing table lacks contract columns."""
    ds = dataset(contract, name)
    if ds.get("kind") != "job":
        raise TaskError(f"dataset {name} is not job-written")
    fq = f"{q(a.catalog)}.{q(a.physical_schema(ds['schema']))}.{q(ident(ds['table']))}"
    spark.sql(create_table_sql(fq, ds))
    have = set(spark.table(fq).columns)
    missing = [c for c in column_names(ds) if c not in have]
    if missing:
        raise TaskError(f"{fq} exists without contract columns {missing} — drop it so this task recreates it")
    return fq


def overwrite_rows(spark: Any, fq: str, ds: dict[str, Any], rows: Iterable[Sequence[Any]]) -> int:
    """Replace the table contents with ``rows`` (contract column order) in one Delta commit; returns the count."""
    schema = ", ".join(f"{q(c['name'])} {spark_type(c['type'])}" for c in ds["columns"])
    df = spark.createDataFrame(list(rows), schema=schema)
    return overwrite_df(spark, fq, ds, df)


def overwrite_df(spark: Any, fq: str, ds: dict[str, Any], df: Any) -> int:
    view = "mdt_adv_" + re.sub(r"[^a-z0-9]+", "_", fq.lower()).strip("_")
    df.createOrReplaceTempView(view)
    cols = ", ".join(q(c) for c in column_names(ds))
    casts = ", ".join(f"CAST({q(c['name'])} AS {spark_type(c['type'])}) AS {q(c['name'])}" for c in ds["columns"])
    spark.sql(f"INSERT OVERWRITE {fq} ({cols}) SELECT {casts} FROM {view}")
    return int(spark.sql(f"SELECT count(*) AS n FROM {fq}").collect()[0]["n"])


# ── runtime adapters ─────────────────────────────────────────────────────────────────────────────────────────
def spark_session() -> Any:
    """The job's Spark session (serverless), or — when a task is run from a laptop with Databricks Connect
    installed — a serverless Databricks Connect session for the configured CLI profile."""
    from pyspark.sql import SparkSession

    s = SparkSession.getActiveSession()
    if s is None:
        try:
            s = SparkSession.builder.getOrCreate()
        except RuntimeError:
            from databricks.connect import DatabricksSession

            s = DatabricksSession.builder.serverless().getOrCreate()
    s.conf.set("spark.sql.session.timeZone", "UTC")
    return s


def workspace_client() -> Any:
    from databricks.sdk import WorkspaceClient

    return WorkspaceClient()


def app_service_principal(w: Any, app_name: str) -> str | None:
    """The app's service principal application (client) id, or None when the app does not exist (yet)."""
    from databricks.sdk.errors import NotFound, ResourceDoesNotExist

    if not app_name:
        return None
    try:
        app = w.apps.get(app_name)
    except (NotFound, ResourceDoesNotExist):
        return None
    sp = getattr(app, "service_principal_client_id", None)
    return str(sp) if sp else None


def make_logger(task: str):
    def log(msg: str) -> None:
        print(f"[{time.strftime('%H:%M:%S', time.gmtime())}] {task}: {msg}", flush=True)

    return log


def table_report(rows: list[tuple[Any, ...]], header: tuple[str, ...]) -> str:
    cells = [tuple(str(c) for c in header)] + [tuple(str(c) for c in r) for r in rows]
    widths = [max(len(r[i]) for r in cells) for i in range(len(header))]
    lines = ["  ".join(c.ljust(w) for c, w in zip(r, widths)) for r in cells]
    lines.insert(1, "  ".join("-" * w for w in widths))
    return "\n".join(lines)
