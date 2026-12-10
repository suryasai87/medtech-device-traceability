"""Pipeline-side helpers: the ``mdt.*`` configuration and the gold schemas generated from the contract.

``conf(spark)`` reads the pipeline configuration (resources/mdt.pipeline.yml): ``mdt.catalog``, ``mdt.bronze``,
``mdt.silver``, ``mdt.gold``, ``mdt.gov``, ``mdt.landing``, ``mdt.secret_scope``. Datasets are published by fully
qualified names (``Conf.bronze_t("bronze_sap_mara")`` ...).

``contract_ddl(name)`` renders a contract dataset's columns as the explicit ``schema=`` of its materialized view
(names, types and comments exactly as in ``app/mdt/data/contract.json``) and ``conform(df, name)`` selects and
casts a DataFrame to those columns in contract order — so the published gold tables are the contract.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

CONTRACT_PATH = Path(__file__).resolve().parents[2] / "app" / "mdt" / "data" / "contract.json"
CDF = {"delta.enableChangeDataFeed": "true"}


@dataclass(frozen=True)
class Conf:
    catalog: str
    bronze: str
    silver: str
    gold: str
    gov: str
    landing: str
    secret_scope: str

    def t(self, schema: str, table: str) -> str:
        return f"{self.catalog}.{schema}.{table}"

    def bronze_t(self, table: str) -> str:
        return self.t(self.bronze, table)

    def silver_t(self, table: str) -> str:
        return self.t(self.silver, table)

    def gold_t(self, table: str) -> str:
        return self.t(self.gold, table)

    def gov_fn(self, fn: str) -> str:
        return self.t(self.gov, fn)


def conf(spark) -> Conf:
    g = spark.conf.get
    return Conf(catalog=g("mdt.catalog"), bronze=g("mdt.bronze"), silver=g("mdt.silver"), gold=g("mdt.gold"),
                gov=g("mdt.gov"), landing=g("mdt.landing").rstrip("/"), secret_scope=g("mdt.secret_scope"))


@lru_cache(maxsize=1)
def contract() -> dict:
    return json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))


def dataset(name: str) -> dict:
    for d in contract()["datasets"]:
        if d["name"] == name:
            return d
    raise KeyError(f"{name} is not a contract dataset")


def columns(name: str) -> list[tuple[str, str]]:
    return [(c["name"], c["type"]) for c in dataset(name)["columns"]]


def _q(s: str) -> str:
    return s.replace("\\", "\\\\").replace("'", "\\'")


def contract_ddl(name: str, masks: dict[str, str] | None = None) -> str:
    masks = masks or {}
    parts = []
    for c in dataset(name)["columns"]:
        m = f" MASK {masks[c['name']]}" if c["name"] in masks else ""
        parts.append(f"`{c['name']}` {c['type']} COMMENT '{_q(c['comment'])}'{m}")
    return ", ".join(parts)


def comment(name: str) -> str:
    return dataset(name)["comment"]


def conform(df, name: str):
    from pyspark.sql import functions as F

    missing = [c for c, _t in columns(name) if c not in df.columns]
    if missing:
        raise ValueError(f"{name}: query lacks contract columns {missing}")
    return df.select(*[F.col(c).cast(t).alias(c) for c, t in columns(name)])


# ----------------------------------------------------------------------------------------------- SDP helpers
def expect(dp, entity: str):
    """Decorator applying the entity's dq rules: drop rules -> expect_all_or_drop; flag / warn -> expect_all."""
    from mdt import dq

    drop = dq.expectations(entity, ("drop",))
    keep = dq.expectations(entity, ("flag", "warn"))

    def wrap(fn):
        if keep:
            fn = dp.expect_all(keep)(fn)
        if drop:
            fn = dp.expect_all_or_drop(drop)(fn)
        return fn
    return wrap


def quarantine_flow(dp, spark, c: Conf, entity: str, source_table: str, prep, skip_change_commits: bool = False):
    """Append flow: the bronze rows failing the entity's drop / flag rules -> silver_quarantine."""
    from mdt import dq

    rules = dq.quarantine_rules(entity)
    if not rules:
        return

    @dp.append_flow(target=c.silver_t("silver_quarantine"), name=f"quarantine_{entity}")
    def _q():
        r = spark.readStream
        if skip_change_commits:
            r = r.option("skipChangeCommits", "true")
        return dq.quarantine_rows(prep(r.table(c.bronze_t(source_table))), rules, source_table)


def latest(df, keys: list[str], order_cols: list[str]):
    """Latest row per key (SCD1 conformance of re-delivered extracts)."""
    from pyspark.sql import Window
    from pyspark.sql import functions as F

    w = Window.partitionBy(*keys).orderBy(*[F.col(c).desc_nulls_last() for c in order_cols])
    return df.withColumn("__rn", F.row_number().over(w)).where("__rn = 1").drop("__rn")


def country_sql(col_sql: str) -> str:
    """Conform a free-text country to ISO alpha-2 (aliases in calibration, then upper-case)."""
    from synthetic import calibration as cal

    u = f"upper(trim({col_sql}))"
    whens = " ".join(f"WHEN '{k}' THEN '{v}'" for k, v in cal.COUNTRY_ALIASES.items())
    return f"CASE {u} {whens} ELSE {u} END"
