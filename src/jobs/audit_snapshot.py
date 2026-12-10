"""Job task ``audit_snapshot`` — Unity Catalog audit evidence for this project → ``<prefix>gov.audit_events``.

Reads ``system.access.audit`` for the last ``--days`` days (default 14, CONTRACT §6), keeps the Unity Catalog events
whose request names a securable in this deployment's schemas (``<catalog>.<prefix>{bronze,silver,gold,gov}`` — the
schema itself or anything inside it: tables, volumes, functions, the registered model), and overwrites
``audit_events(event_time, user_identity, service_name, action_name, securable, status_code, source_ip)``.

UC events are account-level rows (``workspace_id = '0'``) — the securable name, not the workspace id, is the filter.
The securable is taken from the first request parameter that names one of our objects (``full_name_arg``,
``securable_full_name``, ``table_full_name``, ``volume_full_name``, … or ``catalog_name`` + ``schema_name`` + ``name``
for creates). An empty result is reported, never padded.
"""
from __future__ import annotations

import argparse
import re
import sys
import time
from pathlib import Path

if "--root" in sys.argv:
    _ROOT = Path(sys.argv[sys.argv.index("--root") + 1]).resolve()
    for _p in (_ROOT / "src", _ROOT / "src" / "jobs"):
        if str(_p) not in sys.path:
            sys.path.insert(0, str(_p))

LAYERS = ("bronze", "silver", "gold", "gov")
TABLE = "audit_events"
_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_PREFIX = re.compile(r"^[a-z][a-z0-9_]*_$")


def parse_args(argv: list[str]) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=(__doc__ or "").strip().splitlines()[0])
    ap.add_argument("--root", required=True)
    ap.add_argument("--catalog", required=True)
    ap.add_argument("--schema-prefix", default="mdt_")
    ap.add_argument("--days", type=int, default=14)
    return ap.parse_known_args(argv)[0]


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S', time.gmtime())}] audit_snapshot: {msg}", flush=True)


def securable_regex(catalog: str, prefix: str) -> str:
    """Java regex matching ``catalog.<prefix>layer`` or anything below it (case-insensitive)."""
    if not _IDENT.match(catalog) or not _PREFIX.match(prefix):
        raise ValueError(f"invalid catalog / schema prefix {catalog!r} / {prefix!r}")
    return f"(?i)^{re.escape(catalog)}\\.{re.escape(prefix)}({'|'.join(LAYERS)})(\\..+)?$"


def audit_query(catalog: str, prefix: str, days: int) -> str:
    """The snapshot SELECT (pure: rendered from validated identifiers only)."""
    if not 1 <= int(days) <= 90:
        raise ValueError("days must be within 1..90")
    rx = securable_regex(catalog, prefix).replace("\\", "\\\\").replace("'", "\\'")
    schemas = ", ".join(f"'{prefix}{layer}'" for layer in LAYERS)
    created = ("concat_ws('.', request_params['catalog_name'], request_params['schema_name'], "
               "request_params['name'])")
    return f"""
WITH ev AS (
  SELECT event_time, user_identity.email AS user_identity, service_name, action_name,
         filter(map_values(request_params), v -> v RLIKE '{rx}') AS hits,
         CASE WHEN lower(request_params['catalog_name']) = lower('{catalog}')
               AND lower(request_params['schema_name']) IN ({schemas}) THEN {created} END AS created_name,
         CAST(response.status_code AS INT) AS status_code, source_ip_address AS source_ip
  FROM system.access.audit
  WHERE event_date >= date_sub(current_date(), {int(days)})
    AND service_name = 'unityCatalog'
    AND (exists(map_values(request_params), v -> v RLIKE '{rx}')
         OR (lower(request_params['catalog_name']) = lower('{catalog}')
             AND lower(request_params['schema_name']) IN ({schemas})))
)
SELECT event_time, user_identity, service_name, action_name, securable, status_code, source_ip
FROM (
  SELECT CAST(event_time AS TIMESTAMP) AS event_time, user_identity, service_name, action_name,
         coalesce(get(hits, 0), created_name) AS securable, status_code, source_ip,
         row_number() OVER (PARTITION BY event_time, user_identity, action_name, coalesce(get(hits, 0), created_name)
                            ORDER BY status_code DESC, source_ip) AS rn
  FROM ev
  WHERE user_identity IS NOT NULL
)
WHERE rn = 1 AND securable IS NOT NULL
""".strip()


def main(argv: list[str]) -> None:
    import adv_common as C

    a = C.parse_args(argv, __doc__ or "")
    log = C.make_logger("audit_snapshot")
    spark = C.spark_session()
    contract = C.load_contract(a.root)
    ds = C.dataset(contract, "uc_audit")
    fq = C.ensure_table(spark, a, contract, "uc_audit")
    days = parse_args(argv).days
    t0 = time.time()
    df = spark.sql(audit_query(a.catalog, a.schema_prefix, days))
    n = C.overwrite_df(spark, fq, ds, df)
    stats = spark.sql(f"SELECT count(DISTINCT user_identity) AS users, count(DISTINCT securable) AS securables, "
                      f"sum(CASE WHEN status_code >= 400 THEN 1 ELSE 0 END) AS denied, min(event_time) AS first, "
                      f"max(event_time) AS last FROM {fq}").collect()[0]
    log(f"{fq}: {n:,} events ({stats['users']} identities, {stats['securables']} securables, "
        f"{stats['denied'] or 0} denied) from {stats['first']} to {stats['last']} in {time.time() - t0:.0f} s")
    if n == 0:
        log("no UC audit events on this project's schemas in the window yet (audit delivery lags minutes to hours)")
    for r in spark.sql(f"SELECT action_name, count(*) AS n FROM {fq} GROUP BY 1 ORDER BY n DESC LIMIT 8").collect():
        print(f"  {r['action_name']:<45} {r['n']:>8,}", flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
