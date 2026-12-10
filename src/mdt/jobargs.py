"""Shared command line of every job task (CONTRACT §9) + small runtime helpers.

Each task is a ``spark_python_task`` that receives ``--root ${workspace.file_path}`` plus the job parameters as
``--kebab-case`` arguments. A task script bootstraps the import path itself (``__file__`` is not reliable on
serverless) and then parses::

    import sys
    ROOT = sys.argv[sys.argv.index("--root") + 1]
    sys.path.insert(0, ROOT + "/src")
    from mdt import jobargs
    args = jobargs.parse(sys.argv[1:])

``parse`` also puts ``<root>/src`` on ``sys.path`` (idempotent) so library modules resolve from the bundle copy.
"""
from __future__ import annotations

import argparse
import os
import sys
from dataclasses import dataclass

ARGS = ("--root", "--catalog", "--schema-prefix", "--warehouse-id", "--lakebase-endpoint", "--lakebase-database",
        "--lakebase-schema", "--secret-scope", "--app-name", "--deployer", "--experiment-path")
OPTIONAL = ("--datasets", "--request-id")


@dataclass(frozen=True)
class JobArgs:
    root: str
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
    datasets: tuple[str, ...]
    request_id: str

    def schema(self, layer: str) -> str:
        """``bronze`` -> ``<prefix>bronze``."""
        return f"{self.schema_prefix}{layer}"

    def fq(self, layer: str, table: str) -> str:
        return f"`{self.catalog}`.`{self.schema(layer)}`.`{table}`"

    def plain(self, layer: str, table: str) -> str:
        return f"{self.catalog}.{self.schema(layer)}.{table}"

    @property
    def landing(self) -> str:
        return f"/Volumes/{self.catalog}/{self.schema('bronze')}/landing"

    @property
    def checkpoints(self) -> str:
        return f"/Volumes/{self.catalog}/{self.schema('bronze')}/checkpoints"

    def physical_schema(self, contract_schema: str) -> str:
        """Contract schemas are written with the default prefix ``mdt_``; map them to this deployment's prefix."""
        return self.schema_prefix + contract_schema[len("mdt_"):] if contract_schema.startswith("mdt_") \
            else contract_schema


def parser(description: str = "") -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=description)
    for a in ARGS:
        ap.add_argument(a, required=a in ("--root", "--catalog"), default="")
    ap.add_argument("--datasets", default="", help="comma-separated contract dataset names (empty = all)")
    ap.add_argument("--request-id", default="")
    return ap


def parse(argv: list[str] | None = None, description: str = "") -> JobArgs:
    ns, _unknown = parser(description).parse_known_args(sys.argv[1:] if argv is None else argv)
    root = ns.root.rstrip("/")
    src = os.path.join(root, "src")
    if src not in sys.path:
        sys.path.insert(0, src)
    return JobArgs(root=root, catalog=ns.catalog, schema_prefix=ns.schema_prefix or "mdt_",
                   warehouse_id=ns.warehouse_id, lakebase_endpoint=ns.lakebase_endpoint,
                   lakebase_database=ns.lakebase_database, lakebase_schema=ns.lakebase_schema,
                   secret_scope=ns.secret_scope, app_name=ns.app_name, deployer=ns.deployer,
                   experiment_path=ns.experiment_path,
                   datasets=tuple(d.strip() for d in ns.datasets.split(",") if d.strip()),
                   request_id=ns.request_id)


def log(msg: str) -> None:
    print(msg, flush=True)


def spark_session():
    from pyspark.sql import SparkSession

    return SparkSession.builder.getOrCreate()


def workspace_client():
    from databricks.sdk import WorkspaceClient

    return WorkspaceClient()


def app_service_principal(w, app_name: str) -> str | None:
    """Application (client) id of the app's service principal, or None when the app does not exist yet."""
    if not app_name:
        return None
    try:
        app = w.apps.get(app_name)
    except Exception as e:  # noqa: BLE001 - NotFound / permission: the app is optional at setup time
        log(f"app {app_name!r} not found ({type(e).__name__}); app grants skipped")
        return None
    return getattr(app, "service_principal_client_id", None) or None
