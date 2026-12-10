#!/usr/bin/env python3
"""Pull the bundled app snapshot from Unity Catalog, or check the contract against the live tables (DATA-CORE).

    python3 scripts/refresh_snapshot.py [--check] [--profile DEFAULT] [--catalog main]
                                        [--schema-prefix mdt_] [--warehouse-id <warehouse-id>] [--datasets a,b]

Default mode: every ``snapshot: true`` dataset of ``app/mdt/data/contract.json`` is read through the SQL warehouse
(Statement Execution API, external links, ``wait_timeout`` 50 s) as ``SELECT <contract columns> FROM <table>
[WHERE <snapshot_filter>] ORDER BY <primary key> [LIMIT <snapshot_limit>]`` and written to
``app/mdt/data/snapshot/<name>.json.gz`` = ``{"columns": [...], "rows": [[...]]}`` (values typed per contract:
INT/BIGINT -> int, DOUBLE -> float, BOOLEAN -> bool, DATE/TIMESTAMP/STRING -> str) plus ``_manifest.json``
(``[{name, table, rows, sha256, pulled_at}]``). The snapshot is a copy of UC — nothing is re-derived here.

``--check``: every contract dataset must exist with exactly the contract's column names and types (via
``w.tables.get``); prints each drift and exits 1 when any is found.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import gzip
import hashlib
import json
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = ROOT / "app" / "mdt" / "data" / "contract.json"
SNAP = ROOT / "app" / "mdt" / "data" / "snapshot"
TYPE_ALIASES = {"INTEGER": "INT", "LONG": "BIGINT", "STRING": "STRING", "INT": "INT", "BIGINT": "BIGINT",
                "DOUBLE": "DOUBLE", "DATE": "DATE", "TIMESTAMP": "TIMESTAMP", "BOOLEAN": "BOOLEAN"}


def physical(schema: str, prefix: str) -> str:
    return prefix + schema[len("mdt_"):] if schema.startswith("mdt_") else schema


def uc_type(col) -> str:
    t = (getattr(col.type_name, "value", None) or str(col.type_name or "")).upper()
    t = {"INT": "INT", "LONG": "BIGINT", "SHORT": "SMALLINT"}.get(t, t)
    return TYPE_ALIASES.get(t, t or (col.type_text or "").upper())


def check(w, c: dict, catalog: str, prefix: str, only: set[str]) -> int:
    drift = 0
    for ds in c["datasets"]:
        if only and ds["name"] not in only:
            continue
        full = f"{catalog}.{physical(ds['schema'], prefix)}.{ds['table']}"
        try:
            t = w.tables.get(full)
        except Exception as e:  # noqa: BLE001 - missing table is drift
            print(f"DRIFT {ds['name']}: {full} not readable ({type(e).__name__})")
            drift += 1
            continue
        got = [(col.name, uc_type(col)) for col in (t.columns or [])]
        want = [(col["name"], col["type"]) for col in ds["columns"]]
        missing = [f"{n} {ty}" for n, ty in want if (n, ty) not in got]
        extra = [f"{n} {ty}" for n, ty in got if (n, ty) not in want]
        if missing or extra:
            drift += 1
            print(f"DRIFT {ds['name']} ({full}): missing {missing} extra {extra}")
        else:
            print(f"ok    {ds['name']:<26} {full} ({len(want)} columns)")
    print(f"--check: {drift} dataset(s) with drift")
    return 1 if drift else 0


def execute(w, warehouse_id: str, sql: str, timeout_s: int = 900) -> tuple[list[str], list[list]]:
    from databricks.sdk.service.sql import Disposition, Format, StatementState

    resp = w.statement_execution.execute_statement(warehouse_id=warehouse_id, statement=sql, wait_timeout="50s",
                                                   disposition=Disposition.EXTERNAL_LINKS, format=Format.JSON_ARRAY)
    deadline = time.time() + timeout_s
    while resp.status.state in (StatementState.PENDING, StatementState.RUNNING):
        if time.time() > deadline:
            w.statement_execution.cancel_execution(resp.statement_id)
            raise TimeoutError(f"statement timed out after {timeout_s} s")
        time.sleep(3)
        resp = w.statement_execution.get_statement(resp.statement_id)
    if resp.status.state != StatementState.SUCCEEDED:
        err = resp.status.error
        raise RuntimeError(f"{resp.status.state}: {getattr(err, 'message', err)}")
    cols = [col.name for col in resp.manifest.schema.columns]
    rows: list[list] = []
    n_chunks = resp.manifest.total_chunk_count or 0
    for i in range(n_chunks):
        res = resp.result if i == 0 and resp.result and resp.result.external_links else \
            w.statement_execution.get_statement_result_chunk_n(resp.statement_id, i)
        for link in res.external_links or []:
            with urllib.request.urlopen(link.external_link, timeout=300) as fh:  # presigned URL, no auth header
                rows.extend(json.loads(fh.read().decode("utf-8")))
    return cols, rows


def typed(v, t: str):
    if v is None:
        return None
    if t in ("INT", "BIGINT"):
        return int(v)
    if t == "DOUBLE":
        x = float(v)
        return None if x != x else x
    if t == "BOOLEAN":
        return v is True or str(v).lower() == "true"
    return v


def pull(w, c: dict, catalog: str, prefix: str, warehouse_id: str, only: set[str]) -> int:
    SNAP.mkdir(parents=True, exist_ok=True)
    man_path = SNAP / "_manifest.json"
    previous = {m["name"]: m for m in json.loads(man_path.read_text())} if man_path.exists() else {}
    manifest = dict(previous) if only else {}
    snap_names = {d["name"] for d in c["datasets"] if d.get("snapshot")}
    for ds in c["datasets"]:
        if not ds.get("snapshot") or (only and ds["name"] not in only):
            continue
        cols = [col["name"] for col in ds["columns"]]
        types = [col["type"] for col in ds["columns"]]
        fq = f"`{catalog}`.`{physical(ds['schema'], prefix)}`.`{ds['table']}`"
        where = f" WHERE {ds['snapshot_filter']}" if ds.get("snapshot_filter") else ""
        order = ", ".join(f"`{k}`" for k in ds["primary_key"])
        limit = f" LIMIT {int(ds['snapshot_limit'])}" if ds.get("snapshot_limit") else ""
        sql = f"SELECT {', '.join(f'`{x}`' for x in cols)} FROM {fq}{where} ORDER BY {order}{limit}"
        t0 = time.time()
        got_cols, rows = execute(w, warehouse_id, sql)
        if got_cols != cols:
            raise RuntimeError(f"{ds['name']}: warehouse returned columns {got_cols}, contract {cols}")
        out = [[typed(v, t) for v, t in zip(r, types)] for r in rows]
        blob = gzip.compress(json.dumps({"columns": cols, "rows": out}, separators=(",", ":"),
                                        ensure_ascii=False).encode("utf-8"), compresslevel=9, mtime=0)
        (SNAP / f"{ds['name']}.json.gz").write_bytes(blob)
        manifest[ds["name"]] = {"name": ds["name"], "table": ds["table"], "rows": len(out),
                                "sha256": hashlib.sha256(blob).hexdigest(),
                                "pulled_at": _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
        print(f"{ds['name']:<26} {len(out):>7} rows  {len(blob) / 1024:8.1f} KiB  {time.time() - t0:5.1f} s")
    for p in SNAP.glob("*.json.gz"):
        if p.name[:-len(".json.gz")] not in snap_names:
            p.unlink()
            print(f"removed stale {p.name}")
    man_path.write_text(json.dumps(sorted(manifest.values(), key=lambda m: m["name"]), indent=1) + "\n")
    print(f"manifest: {len(manifest)} datasets, {sum(m['rows'] for m in manifest.values())} rows")
    return 0


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--check", action="store_true", help="validate contract columns against the live tables")
    ap.add_argument("--profile", default="DEFAULT")
    ap.add_argument("--catalog", default="main")
    ap.add_argument("--schema-prefix", default="mdt_")
    ap.add_argument("--warehouse-id", default="<warehouse-id>")
    ap.add_argument("--datasets", default="", help="comma-separated subset")
    a = ap.parse_args(argv)
    from databricks.sdk import WorkspaceClient

    w = WorkspaceClient(profile=a.profile)
    c = json.loads(CONTRACT.read_text(encoding="utf-8"))
    only = {x.strip() for x in a.datasets.split(",") if x.strip()}
    if a.check:
        return check(w, c, a.catalog, a.schema_prefix, only)
    return pull(w, c, a.catalog, a.schema_prefix, a.warehouse_id, only)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
