"""Job task ``apply_gdpr_erasure`` — apply ONE GDPR Art. 17 erasure request (CONTRACT §8, §9).

1. Reads ``<lakebase_schema>.gdpr_request`` row ``--request-id`` (must be CONTACT / ERASURE, status REQUESTED or
   APPLYING — anything else fails the task) and marks it APPLYING with the job run id.
2. Checks the job identity passes the PII-vault row filter (``<prefix>gov.fn_pii_vault_filter('CONTACT')``): a
   DELETE through a row filter only sees permitted rows, so an identity that cannot see the vault would "succeed"
   while deleting nothing.
3. Deletes the subject from bronze ``bronze_sf_contact`` (``Id``), silver ``silver_contact`` and
   ``silver_pii_vault`` (``pii_class = 'CONTACT'`` by subject id or the subject's contact token). DML on streaming
   tables is allowed for exactly this; the downstream streams read with ``skipChangeCommits`` so the deletes do not
   break them. Rows are physically purged with ``REORG TABLE … APPLY (PURGE)`` where the table supports it (else
   they leave storage with VACUUM after the retention period — recorded in the evidence).
4. Removes the subject's records from the Salesforce contact landing files (the raw copy Auto Loader ingested;
   rewritten in place, which Auto Loader does not re-ingest).
5. Verifies the subject is absent everywhere, writes one ``<prefix>gov.gdpr_erasure_log`` row per table (rows
   deleted + Delta version), and sets the request APPLIED with an evidence jsonb — or FAILED with the error, and the
   task fails. It never reports success without the verification.

Retained on purpose (documented in docs/GOVERNANCE.md): Salesforce cases / QMS complaints keep the contact id link
(complaint files are regulated records — 21 CFR 803, 21 CFR 820.35 (QMSR) / ISO 13485 §8.2.2, EU MDR Art. 87 —
GDPR Art. 17(3)(b)/(c)).
"""
from __future__ import annotations

import datetime as dt
import gzip
import json
import os
import sys
import traceback
from pathlib import Path
from typing import Any

if "--root" in sys.argv:
    _ROOT = Path(sys.argv[sys.argv.index("--root") + 1]).resolve()
    for _p in (_ROOT / "src", _ROOT / "src" / "jobs"):
        if str(_p) not in sys.path:
            sys.path.insert(0, str(_p))

LANDING_DIR = "salesforce/contact"
# (layer, table, candidate subject columns) — the first column present is used
TARGETS = (("bronze", "bronze_sf_contact", ("Id",)),
           ("silver", "silver_contact", ("contact_id", "id", "Id")),
           ("silver", "silver_pii_vault", ("subject_id",)))
SUBJECT_ID = __import__("re").compile(r"^[A-Za-z0-9]{15,18}$")


# ── pure helpers (unit-tested) ───────────────────────────────────────────────────────────────────────────────
def validate_request(row: dict[str, Any] | None, request_id: str) -> None:
    if row is None:
        raise ValueError(f"gdpr_request {request_id} does not exist")
    if row.get("subject_type") != "CONTACT" or row.get("request_type") != "ERASURE":
        raise ValueError(f"gdpr_request {request_id} is {row.get('subject_type')}/{row.get('request_type')}, "
                         "only CONTACT / ERASURE is implemented")
    if row.get("status") not in ("REQUESTED", "APPLYING"):
        raise ValueError(f"gdpr_request {request_id} has status {row.get('status')} (needs REQUESTED or APPLYING)")
    if not SUBJECT_ID.match(str(row.get("subject_id") or "")):
        raise ValueError(f"subject id {row.get('subject_id')!r} is not a Salesforce record id")


def strip_subject(lines: list[str], subject_id: str) -> tuple[list[str], int]:
    """NDJSON lines without the records whose ``Id`` is the subject; returns (kept lines, removed count)."""
    kept, removed = [], 0
    for ln in lines:
        s = ln.strip()
        if not s:
            continue
        try:
            rec = json.loads(s)
        except json.JSONDecodeError:
            kept.append(ln)
            continue
        if isinstance(rec, dict) and str(rec.get("Id")) == subject_id:
            removed += 1
        else:
            kept.append(ln)
    return kept, removed


def delete_sql(fq: str, column: str, subject_lit: str, tokens: list[str], vault: bool) -> str:
    cond = f"`{column}` = {subject_lit}"
    if vault:
        tok = ", ".join(tokens)
        cond = f"pii_class = 'CONTACT' AND ({cond}" + (f" OR token IN ({tok})" if tokens else "") + ")"
    return f"DELETE FROM {fq} WHERE {cond}"


# ── runtime ──────────────────────────────────────────────────────────────────────────────────────────────────
def job_run_id(a: Any, spark: Any) -> int | None:
    """The job run id: ``--job-run-id`` when passed, else the task context (parent multitask run), else None."""
    if a.job_run_id and str(a.job_run_id).isdigit():
        return int(a.job_run_id)
    try:
        from databricks.sdk.runtime import dbutils

        ctx = json.loads(dbutils.notebook.entry_point.getDbutils().notebook().getContext().safeToJson())
        attrs = ctx.get("attributes", ctx)
        for key in ("multitaskParentRunId", "jobRunId", "rootRunId", "currentRunId"):
            v = attrs.get(key)
            if v and str(v).isdigit():
                return int(v)
    except Exception:  # noqa: BLE001 — no notebook context on this compute; fall back to the Spark conf
        pass
    for key in ("spark.databricks.job.parentRunId", "spark.databricks.job.runId"):
        try:
            v = spark.conf.get(key)
        except Exception:  # noqa: BLE001 — not exposed on this compute
            v = None
        if v and str(v).isdigit():
            return int(v)
    return None


def purge_landing(root: str, subject_id: str) -> dict[str, int]:
    files = rewritten = removed = 0
    if not os.path.isdir(root):
        return {"files_scanned": 0, "files_rewritten": 0, "records_removed": 0}
    for dirpath, _dirs, names in os.walk(root):
        for name in sorted(names):
            path = os.path.join(dirpath, name)
            files += 1
            opener = gzip.open if name.endswith(".gz") else open
            with opener(path, "rt", encoding="utf-8") as fh:
                text = fh.read()
            if subject_id not in text:
                continue
            kept, n = strip_subject(text.splitlines(), subject_id)
            if n:
                tmp = path + ".erasure.tmp"
                with opener(tmp, "wt", encoding="utf-8") as fh:
                    fh.write("\n".join(kept) + ("\n" if kept else ""))
                os.replace(tmp, path)
                rewritten += 1
                removed += n
    return {"files_scanned": files, "files_rewritten": rewritten, "records_removed": removed}


def main(argv: list[str]) -> None:
    import adv_common as C
    from mdt import lakebase as lb

    a = C.parse_args(argv, __doc__ or "")
    log = C.make_logger("apply_gdpr_erasure")
    if not a.request_id:
        raise C.TaskError("--request-id is required (job parameter request_id)")
    schema = lb.schema_name(a.lakebase_schema)
    spark = C.spark_session()
    w = C.workspace_client()
    identity = str(w.current_user.me().user_name)
    run_id = job_run_id(a, spark)
    conn = lb.connect(a.lakebase_endpoint, a.lakebase_database, f"{a.app_name}-gdpr-erasure", w=w)
    gdpr = f"{lb.pq(schema)}.gdpr_request"
    try:
        with conn.cursor() as cur:
            cur.execute(f"SELECT request_id::text, subject_type, subject_id, request_type, status, reason, "
                        f"requested_by FROM {gdpr} WHERE request_id::text = %s FOR UPDATE", (a.request_id,))
            r = cur.fetchone()
            row = dict(zip(["request_id", "subject_type", "subject_id", "request_type", "status", "reason",
                            "requested_by"], r)) if r else None
            validate_request(row, a.request_id)
            cur.execute(f"UPDATE {gdpr} SET status = 'APPLYING', job_run_id = coalesce(%s, job_run_id) "
                        f"WHERE request_id::text = %s", (run_id, a.request_id))
        conn.commit()
    except Exception:
        conn.rollback()
        conn.close()
        raise
    subject = row["subject_id"]
    log(f"request {a.request_id}: erase CONTACT {subject} (requested by {row['requested_by']}: {row['reason']!r}); "
        f"job identity {identity}, run {run_id}")
    try:
        evidence = erase(spark, C, a, subject, identity, run_id, log)
        with conn.cursor() as cur:
            cur.execute(f"UPDATE {gdpr} SET status = 'APPLIED', applied_by = %s, applied_at = now(), "
                        f"evidence = %s::jsonb WHERE request_id::text = %s",
                        (identity, json.dumps(evidence, default=str), a.request_id))
        conn.commit()
        log(f"request {a.request_id} APPLIED — {json.dumps(evidence['tables'], default=str)}")
    except Exception as e:
        conn.rollback()
        err = {"error": f"{type(e).__name__}: {str(e).strip()[:1500]}", "job_identity": identity,
               "job_run_id": run_id, "failed_at": dt.datetime.now(dt.timezone.utc).isoformat(),
               "trace": traceback.format_exc()[-2000:]}
        with conn.cursor() as cur:
            cur.execute(f"UPDATE {gdpr} SET status = 'FAILED', applied_by = %s, applied_at = now(), "
                        f"evidence = %s::jsonb WHERE request_id::text = %s",
                        (identity, json.dumps(err), a.request_id))
        conn.commit()
        log(f"request {a.request_id} FAILED: {err['error']}")
        raise
    finally:
        conn.close()


def erase(spark: Any, C: Any, a: Any, subject: str, identity: str, run_id: int | None, log: Any) -> dict[str, Any]:
    contract = C.load_contract(a.root)
    log_fq = C.ensure_table(spark, a, contract, "gdpr_log")
    subject_lit = C.lit(subject)
    gov = C.q(a.schema("gov"))
    visible = spark.sql(f"SELECT {C.q(a.catalog)}.{gov}.fn_pii_vault_filter('CONTACT') AS ok").collect()[0]["ok"]
    if not visible:
        raise C.TaskError(f"job identity {identity} does not pass fn_pii_vault_filter('CONTACT') — add it to "
                          f"{a.schema('gov')}.pii_readers (governance_bootstrap seeds the deployer) before erasing")
    targets = []
    for layer, table, candidates in TARGETS:
        fq = a.fq(layer, table)
        cols = spark.table(fq).columns
        col = next((c for c in candidates if c in cols), None)
        if col is None:
            raise C.TaskError(f"{fq} has none of the subject columns {candidates}")
        targets.append((layer, table, fq, col))
    tokens: list[str] = []
    contact_fq = a.fq("silver", "silver_contact")
    if "contact_token" in spark.table(contact_fq).columns:
        ccol = next(t[3] for t in targets if t[1] == "silver_contact")
        tokens = [C.lit(r["t"]) for r in spark.sql(
            f"SELECT DISTINCT contact_token AS t FROM {contact_fq} WHERE `{ccol}` = {subject_lit} "
            f"AND contact_token IS NOT NULL").collect()]
    present = {}
    for layer, table, fq, col in targets:
        where = delete_sql(fq, col, subject_lit, tokens, table == "silver_pii_vault").split(" WHERE ", 1)[1]
        present[table] = int(spark.sql(f"SELECT count(*) AS n FROM {fq} WHERE {where}").collect()[0]["n"])
    prior = int(spark.sql(f"SELECT count(*) AS n FROM {log_fq} WHERE subject_id = {subject_lit}").collect()[0]["n"])
    log(f"subject rows before: {present}; contact tokens {len(tokens)}; prior erasure log rows {prior}")
    if sum(present.values()) == 0 and prior == 0:
        raise C.TaskError(f"subject {subject} is not present in {', '.join(present)} and was never erased — "
                          "check the subject id")
    now = dt.datetime.now(dt.timezone.utc)
    tables, log_rows = [], []
    for layer, table, fq, col in targets:
        res = spark.sql(delete_sql(fq, col, subject_lit, tokens, table == "silver_pii_vault")).collect()
        deleted = int(res[0]["num_affected_rows"]) if res and "num_affected_rows" in res[0].asDict() else None
        version = int(spark.sql(f"DESCRIBE HISTORY {fq} LIMIT 1").collect()[0]["version"])
        purge = "not needed (0 rows)"
        if deleted:
            try:
                spark.sql(f"REORG TABLE {fq} APPLY (PURGE)")
                purge = "REORG APPLY (PURGE) done"
            except Exception as e:  # noqa: BLE001 — recorded in the evidence; storage purge then waits for VACUUM
                purge = f"REORG not supported here ({type(e).__name__}); rows leave storage with VACUUM"
        remaining = int(spark.sql(
            f"SELECT count(*) AS n FROM {fq} WHERE "
            f"{delete_sql(fq, col, subject_lit, tokens, table == 'silver_pii_vault').split(' WHERE ', 1)[1]}"
        ).collect()[0]["n"])
        if remaining:
            raise C.TaskError(f"{fq}: {remaining} subject rows remain after DELETE")
        if deleted is None:
            deleted = present[table]
        tables.append({"table": a.plain(layer, table), "column": col, "rows_before": present[table],
                       "rows_deleted": deleted, "delta_version": version, "remaining": remaining,
                       "physical_purge": purge})
        log_rows.append((a.request_id, subject, a.plain(layer, table), deleted, version, now))
        log(f"{fq}: deleted {deleted} (version {version}; {purge}); remaining 0")
    landing = purge_landing(f"{a.landing_root}/{LANDING_DIR}", subject)
    log_rows.append((a.request_id, subject, f"{a.landing_root}/{LANDING_DIR}", landing["records_removed"], None, now))
    log(f"landing {LANDING_DIR}: {landing}")
    ds = C.dataset(contract, "gdpr_log")
    schema = ", ".join(f"{C.q(c['name'])} {C.spark_type(c['type'])}" for c in ds["columns"])
    spark.createDataFrame(log_rows, schema=schema).createOrReplaceTempView("mdt_gdpr_log_rows")
    spark.sql(f"MERGE INTO {log_fq} AS t USING mdt_gdpr_log_rows AS s "
              f"ON t.request_id = s.request_id AND t.table_name = s.table_name "
              f"WHEN MATCHED THEN UPDATE SET * WHEN NOT MATCHED THEN INSERT *")
    return {"subject_type": "CONTACT", "subject_id": subject, "job_identity": identity, "job_run_id": run_id,
            "applied_at": now.isoformat(), "tables": tables, "landing": landing, "verified_absent": True,
            "erasure_log": a.plain("gov", "gdpr_erasure_log"), "prior_erasure_rows": prior,
            "retained": ("Salesforce cases and QMS complaints keep the contact id link: complaint files are regulated "
                         "records (21 CFR 803, 21 CFR 820.35 under the QMSR / ISO 13485 8.2.2, EU MDR Art. 87) - "
                         "GDPR Art. 17(3)(b)/(c)."),
            "time_travel": "Deleted rows stay readable in earlier Delta versions until VACUUM (7-day retention)."}


if __name__ == "__main__":
    main(sys.argv[1:])
