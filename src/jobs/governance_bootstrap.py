"""Setup task 1 — governance bootstrap (CONTRACT §6 governance, §9). Idempotent; must run before the pipeline.

Creates the mdt_gov mapping tables ``region_access`` / ``pii_readers`` and the policy functions the pipeline's row
filters and column masks reference (``src/sql/governance/bootstrap.sql``), then seeds both mapping tables with the
deployer and — when the app already exists — the app's service principal (application id), region / class ``ALL``.
Rows are MERGEd on (principal, region | pii_class), so re-runs never duplicate and never remove other grants.
"""
from __future__ import annotations

import sys

if "--root" not in sys.argv:
    raise SystemExit("--root <bundle file path> is required")
sys.path.insert(0, sys.argv[sys.argv.index("--root") + 1].rstrip("/") + "/src")

from mdt import jobargs  # noqa: E402
from mdt.dq import split_sql  # noqa: E402


def seed_rows(deployer: str, app_sp: str | None) -> list[tuple[str, str]]:
    rows = []
    if deployer:
        rows.append((deployer, "deployer (bundle owner) — runs the pipeline and the jobs"))
    if app_sp:
        rows.append((app_sp, "app service principal — serves the governed app reads"))
    return rows


def main() -> None:
    a = jobargs.parse(description=__doc__)
    spark = jobargs.spark_session()
    gov = a.schema("gov")
    with open(f"{a.root}/src/sql/governance/bootstrap.sql", encoding="utf-8") as fh:
        text = fh.read().replace("${catalog}", a.catalog).replace("${gov}", gov)
    stmts = split_sql(text)
    for s in stmts:
        spark.sql(s)
    jobargs.log(f"governance bootstrap: {len(stmts)} statements applied in {a.catalog}.{gov}")
    w = jobargs.workspace_client()
    app_sp = jobargs.app_service_principal(w, a.app_name)
    for principal, reason in seed_rows(a.deployer, app_sp):
        p = principal.replace("'", "''")
        r = reason.replace("'", "''")
        spark.sql(f"""MERGE INTO `{a.catalog}`.`{gov}`.region_access t
                      USING (SELECT '{p}' AS principal, 'ALL' AS region) s
                      ON t.principal = s.principal AND t.region = s.region
                      WHEN NOT MATCHED THEN INSERT (principal, region, granted_by, reason, granted_at)
                      VALUES (s.principal, s.region, 'governance_bootstrap', '{r}', current_timestamp())""")
        spark.sql(f"""MERGE INTO `{a.catalog}`.`{gov}`.pii_readers t
                      USING (SELECT '{p}' AS principal, 'ALL' AS pii_class) s
                      ON t.principal = s.principal AND t.pii_class = s.pii_class
                      WHEN NOT MATCHED THEN INSERT (principal, pii_class, granted_by, reason, granted_at)
                      VALUES (s.principal, s.pii_class, 'governance_bootstrap', '{r}', current_timestamp())""")
    n_r = spark.sql(f"SELECT count(*) AS n FROM `{a.catalog}`.`{gov}`.region_access").first()["n"]
    n_p = spark.sql(f"SELECT count(*) AS n FROM `{a.catalog}`.`{gov}`.pii_readers").first()["n"]
    jobargs.log(f"seeded deployer{' + app SP' if app_sp else ''}: region_access {n_r} rows, pii_readers {n_p} rows")


if __name__ == "__main__":
    main()
