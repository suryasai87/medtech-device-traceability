"""The governed-write store — Lakebase schema ``MDT_LAKEBASE_SCHEMA`` (default ``mdt_ops``, CONTRACT §8).

The DDL is applied by the setup job's ``lakebase_schema`` task (``src/sql/lakebase_schema.sql``); the app never
creates tables. Write tables: ``alert_triage``, ``recall_investigation``, ``recall_investigation_device``,
``recall_signature`` (+ partial UNIQUE: one APPROVED signature per investigation), ``gdpr_request`` (+ partial UNIQUE:
one open request per subject), ``app_admin``, ``audit_log``; ``live_device_alerts`` is written by the streaming job and
read here. Nothing is ever written back to SAP / Salesforce / MES / QMS.

Design: the services (``triage``, ``investigations``, ``gdpr``, ``admins``) hold the RULES; this module holds only
SQL primitives. :meth:`PostgresStore.transaction` yields a :class:`PgTx` — every governed write and its audit row
run in ONE transaction. Tests swap in an in-memory store with the same primitives (``set_store``), so the rule code
under test is the shipped code.

Availability: :meth:`PostgresStore.require` raises :class:`StoreUnavailable` (→ 503) when Lakebase is not configured
or not reachable, or a table / one of the partial UNIQUE indexes is missing ("run the setup job"). The check is
cached for ``MDT_BREAKER_RETRY_S`` and re-run after any failed write. SQLSTATE class 42 (``42P01`` undefined table,
``42501`` insufficient privilege) during a write → 503 "run the setup job"; class 23 constraint violations that the
validation did not catch → 400.
"""
from __future__ import annotations

import datetime as dt
import logging
import threading
import time
import uuid
from contextlib import contextmanager
from typing import Any, Callable, Iterator, Protocol

from mdt.core.config import settings
from mdt.core.errors import AppError, BadRequest, Unavailable

log = logging.getLogger("mdt.store")

WRITE_TABLES = ("alert_triage", "recall_investigation", "recall_investigation_device", "recall_signature",
                "gdpr_request", "app_admin", "audit_log")
LIVE_TABLE = "live_device_alerts"
TABLES = (*WRITE_TABLES, LIVE_TABLE)
#: partial UNIQUE indexes the write rules rely on, recognised by definition (the DDL names them)
UNIQUE_RULES: dict[str, tuple[str, tuple[str, ...]]] = {
    "one APPROVED signature per investigation": ("recall_signature", ("UNIQUE", "INVESTIGATION_ID", "APPROVED")),
    "one open GDPR request per subject": ("gdpr_request", ("UNIQUE", "SUBJECT_ID", "REQUESTED")),
}
#: app-owned demo writes a presenter reset clears, in FK-safe order (NEVER app_admin or audit_log)
DEMO_TABLES = ("recall_signature", "recall_investigation_device", "recall_investigation", "alert_triage",
               "gdpr_request")
INVESTIGATION_COLS = ("investigation_id", "title", "trigger_lot_ids", "hazard_class", "rationale", "status", "scope",
                      "scope_hash", "created_by", "created_at", "updated_at", "version")
DEVICE_COLS = ("investigation_id", "serial_number", "product_code", "finished_lot_id", "lifecycle_status",
               "customer_id", "country_code", "patient_token")
SIGNATURE_COLS = ("signature_id", "investigation_id", "signer", "meaning", "reason", "scope_hash", "two_person_rule",
                  "signed_at")
TRIAGE_COLS = ("triage_id", "alert_id", "decision", "note", "actor", "at")
GDPR_COLS = ("request_id", "subject_type", "subject_id", "request_type", "reason", "status", "requested_by",
             "requested_at", "applied_by", "applied_at", "job_run_id", "evidence")
ALERT_COLS = ("alert_id", "serial_number", "product_code", "finished_lot_id", "country_code", "rule_code", "severity",
              "window_start", "window_end", "metric_value", "threshold", "event_count", "first_event_ts",
              "last_event_ts", "detected_at", "batch_id")


class StoreUnavailable(Unavailable):
    code = "store_unavailable"


class DuplicateApproval(Exception):
    """A second APPROVED signature on an investigation (partial UNIQUE index). ``existing`` = the recorded one."""

    def __init__(self, existing: dict[str, Any] | None):
        super().__init__("investigation already has an approval signature")
        self.existing = existing


class DuplicateRequest(Exception):
    """A second open GDPR request for a subject (partial UNIQUE index). ``existing`` = the open request."""

    def __init__(self, existing: dict[str, Any] | None):
        super().__init__("subject already has an open request")
        self.existing = existing


def new_id() -> uuid.UUID:
    return uuid.uuid4()


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def _missing_message(schema: str, missing: list[str]) -> str:
    return f"Lakebase schema {schema} is missing {', '.join(missing)} — run the setup job"


# ── interface ────────────────────────────────────────────────────────────────────────────────────────────────
class Tx(Protocol):
    """Primitives available inside one write transaction (both implementations honour the same semantics)."""

    def audit(self, actor: str, action: str, target: str | None, detail: dict[str, Any]) -> None: ...

    def lock(self, key: str) -> None: ...

    def alert(self, alert_id: str) -> dict[str, Any] | None: ...

    def latest_triage(self, alert_id: str) -> dict[str, Any] | None: ...

    def insert_triage(self, alert_id: str, decision: str, note: str | None, actor: str) -> dict[str, Any]: ...

    def insert_investigation(self, row: dict[str, Any]) -> dict[str, Any]: ...

    def insert_devices(self, investigation_id: uuid.UUID, devices: list[dict[str, Any]]) -> int: ...

    def delete_devices(self, investigation_id: uuid.UUID) -> int: ...

    def investigation(self, investigation_id: uuid.UUID, for_update: bool = False) -> dict[str, Any] | None: ...

    def update_investigation(self, investigation_id: uuid.UUID, fields: dict[str, Any]) -> dict[str, Any]: ...

    def approval(self, investigation_id: uuid.UUID) -> dict[str, Any] | None: ...

    def insert_signature(self, row: dict[str, Any]) -> dict[str, Any]: ...

    def insert_gdpr(self, row: dict[str, Any]) -> dict[str, Any]: ...

    def gdpr(self, request_id: uuid.UUID, for_update: bool = False) -> dict[str, Any] | None: ...

    def update_gdpr(self, request_id: uuid.UUID, fields: dict[str, Any]) -> dict[str, Any]: ...

    def delete_all(self, table: str) -> int: ...


class Store(Protocol):
    name: str

    def status(self) -> dict[str, Any]: ...

    def prepare(self, force: bool = False) -> dict[str, Any]: ...

    def require(self) -> None: ...

    def transaction(self) -> Any: ...

    # reads
    def active_admins(self) -> list[dict[str, Any]]: ...

    def list_audit(self, limit: int, target: str | None = None) -> list[dict[str, Any]]: ...

    def latest_triage_map(self, alert_ids: list[str]) -> dict[str, dict[str, Any]]: ...

    def list_investigations(self, limit: int) -> list[dict[str, Any]]: ...

    def get_investigation(self, investigation_id: uuid.UUID) -> dict[str, Any] | None: ...

    def signatures(self, investigation_id: uuid.UUID) -> list[dict[str, Any]]: ...

    def investigation_devices(self, investigation_id: uuid.UUID, limit: int | None) -> list[dict[str, Any]]: ...

    def list_gdpr(self, limit: int) -> list[dict[str, Any]]: ...

    # admin writes (own transaction + audit)
    def grant_admin(self, email: str, granted_by: str, reason: str) -> dict[str, Any]: ...

    def revoke_admin(self, email: str, revoked_by: str, reason: str) -> dict[str, Any] | None: ...

    def audit(self, actor: str, action: str, target: str | None, detail: dict[str, Any]) -> None: ...


# ── Lakebase implementation ──────────────────────────────────────────────────────────────────────────────────
def classify_pg(e: BaseException) -> Exception:
    """A psycopg / pool error raised by a write → the HTTP error it means."""
    state = str(getattr(e, "sqlstate", "") or "")
    first = " ".join(((str(e).strip().splitlines() or [""])[0]).split())[:200]
    if state.startswith("42"):
        what = "insufficient privilege" if state == "42501" else "a table or column is missing"
        return StoreUnavailable(f"The operational store (Lakebase) is not set up for this write ({what}: "
                                f"{type(e).__name__}: {first}) — run the setup job", sqlstate=state)
    if state.startswith("23") or state.startswith("22"):
        return BadRequest(f"rejected by a database constraint: {first}", code="constraint_violation", sqlstate=state)
    if isinstance(e, Unavailable):
        return StoreUnavailable(f"The operational store (Lakebase) is unavailable: {e.detail}")
    return StoreUnavailable(f"Lakebase write failed: {type(e).__name__}: {first}")


class PgTx:
    """Primitives over one psycopg cursor inside ``conn.transaction()`` (dict rows)."""

    def __init__(self, store: "PostgresStore", cur: Any) -> None:
        self.s = store
        self.cur = cur

    def _t(self, table: str) -> Any:
        return self.s._t(table)

    def _one(self, statement: Any, params: Any = None) -> dict[str, Any] | None:
        self.cur.execute(statement, params)
        row = self.cur.fetchone()
        return dict(row) if row else None

    def audit(self, actor: str, action: str, target: str | None, detail: dict[str, Any]) -> None:
        from psycopg import sql
        from psycopg.types.json import Jsonb

        from mdt.core.envelope import clean

        self.cur.execute(sql.SQL("INSERT INTO {} (actor, action, target, detail) VALUES (%s, %s, %s, %s)")
                         .format(self._t("audit_log")), [actor, action, target, Jsonb(clean(detail))])

    def lock(self, key: str) -> None:
        self.cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", [key])

    # triage
    def alert(self, alert_id: str) -> dict[str, Any] | None:
        from psycopg import sql

        return self._one(sql.SQL("SELECT {} FROM {} WHERE alert_id = %s").format(
            sql.SQL(", ").join(sql.Identifier(c) for c in ALERT_COLS), self._t(LIVE_TABLE)), [alert_id])

    def latest_triage(self, alert_id: str) -> dict[str, Any] | None:
        from psycopg import sql

        return self._one(sql.SQL(f"SELECT {', '.join(TRIAGE_COLS)} FROM {{}} WHERE alert_id = %s "
                                 "ORDER BY at DESC, triage_id LIMIT 1").format(self._t("alert_triage")), [alert_id])

    def insert_triage(self, alert_id: str, decision: str, note: str | None, actor: str) -> dict[str, Any]:
        from psycopg import sql

        row = self._one(sql.SQL(
            f"INSERT INTO {{}} (triage_id, alert_id, decision, note, actor, at) VALUES (%s, %s, %s, %s, %s, %s) "
            f"RETURNING {', '.join(TRIAGE_COLS)}").format(self._t("alert_triage")),
            [new_id(), alert_id, decision, note, actor, utcnow()])
        assert row is not None
        return row

    # investigations
    def insert_investigation(self, row: dict[str, Any]) -> dict[str, Any]:
        from psycopg import sql
        from psycopg.types.json import Jsonb

        cols = [c for c in INVESTIGATION_COLS if c in row]
        vals = [Jsonb(row[c]) if c == "scope" else row[c] for c in cols]
        out = self._one(sql.SQL("INSERT INTO {} ({}) VALUES ({}) RETURNING {}").format(
            self._t("recall_investigation"), sql.SQL(", ").join(sql.Identifier(c) for c in cols),
            sql.SQL(", ").join(sql.Placeholder() for _ in cols),
            sql.SQL(", ").join(sql.Identifier(c) for c in INVESTIGATION_COLS)), vals)
        assert out is not None
        return out

    def insert_devices(self, investigation_id: uuid.UUID, devices: list[dict[str, Any]]) -> int:
        from psycopg import sql

        stmt = sql.SQL("COPY {} ({}) FROM STDIN").format(
            self._t("recall_investigation_device"), sql.SQL(", ").join(sql.Identifier(c) for c in DEVICE_COLS))
        with self.cur.copy(stmt) as cp:
            for d in devices:
                cp.write_row([investigation_id, *[d.get(c) for c in DEVICE_COLS[1:]]])
        return len(devices)

    def delete_devices(self, investigation_id: uuid.UUID) -> int:
        from psycopg import sql

        self.cur.execute(sql.SQL("DELETE FROM {} WHERE investigation_id = %s")
                         .format(self._t("recall_investigation_device")), [investigation_id])
        return int(self.cur.rowcount or 0)

    def investigation(self, investigation_id: uuid.UUID, for_update: bool = False) -> dict[str, Any] | None:
        from psycopg import sql

        return self._one(sql.SQL(f"SELECT {', '.join(INVESTIGATION_COLS)} FROM {{}} WHERE investigation_id = %s"
                                 + (" FOR UPDATE" if for_update else "")).format(self._t("recall_investigation")),
                         [investigation_id])

    def update_investigation(self, investigation_id: uuid.UUID, fields: dict[str, Any]) -> dict[str, Any]:
        from psycopg import sql
        from psycopg.types.json import Jsonb

        sets = [sql.SQL("{} = %s").format(sql.Identifier(k)) for k in fields]
        vals = [Jsonb(v) if k == "scope" else v for k, v in fields.items()]
        out = self._one(sql.SQL("UPDATE {} SET {}, updated_at = now(), version = version + 1 "
                                "WHERE investigation_id = %s RETURNING {}").format(
            self._t("recall_investigation"), sql.SQL(", ").join(sets),
            sql.SQL(", ").join(sql.Identifier(c) for c in INVESTIGATION_COLS)), [*vals, investigation_id])
        assert out is not None
        return out

    def approval(self, investigation_id: uuid.UUID) -> dict[str, Any] | None:
        from psycopg import sql

        return self._one(sql.SQL(f"SELECT {', '.join(SIGNATURE_COLS)} FROM {{}} WHERE investigation_id = %s "
                                 "AND meaning = 'APPROVED'").format(self._t("recall_signature")), [investigation_id])

    def insert_signature(self, row: dict[str, Any]) -> dict[str, Any]:
        from psycopg import errors, sql

        try:
            with self.cur.connection.transaction():          # savepoint: a unique violation keeps the tx usable
                out = self._one(sql.SQL(
                    f"INSERT INTO {{}} ({', '.join(SIGNATURE_COLS)}) VALUES ({', '.join(['%s'] * len(SIGNATURE_COLS))}) "
                    f"RETURNING {', '.join(SIGNATURE_COLS)}").format(self._t("recall_signature")),
                    [row[c] for c in SIGNATURE_COLS])
        except errors.UniqueViolation:
            raise DuplicateApproval(self.approval(row["investigation_id"]))
        assert out is not None
        return out

    # gdpr
    def insert_gdpr(self, row: dict[str, Any]) -> dict[str, Any]:
        from psycopg import errors, sql

        cols = [c for c in GDPR_COLS if c in row]
        try:
            with self.cur.connection.transaction():
                out = self._one(sql.SQL("INSERT INTO {} ({}) VALUES ({}) RETURNING {}").format(
                    self._t("gdpr_request"), sql.SQL(", ").join(sql.Identifier(c) for c in cols),
                    sql.SQL(", ").join(sql.Placeholder() for _ in cols),
                    sql.SQL(", ").join(sql.Identifier(c) for c in GDPR_COLS)), [row[c] for c in cols])
        except errors.UniqueViolation:
            existing = self._one(sql.SQL(f"SELECT {', '.join(GDPR_COLS)} FROM {{}} WHERE subject_id = %s AND "
                                         "status IN ('REQUESTED', 'APPLYING')").format(self._t("gdpr_request")),
                                 [row["subject_id"]])
            raise DuplicateRequest(existing)
        assert out is not None
        return out

    def gdpr(self, request_id: uuid.UUID, for_update: bool = False) -> dict[str, Any] | None:
        from psycopg import sql

        return self._one(sql.SQL(f"SELECT {', '.join(GDPR_COLS)} FROM {{}} WHERE request_id = %s"
                                 + (" FOR UPDATE" if for_update else "")).format(self._t("gdpr_request")),
                         [request_id])

    def update_gdpr(self, request_id: uuid.UUID, fields: dict[str, Any]) -> dict[str, Any]:
        from psycopg import sql
        from psycopg.types.json import Jsonb

        sets = [sql.SQL("{} = %s").format(sql.Identifier(k)) for k in fields]
        vals = [Jsonb(v) if k == "evidence" else v for k, v in fields.items()]
        out = self._one(sql.SQL("UPDATE {} SET {} WHERE request_id = %s RETURNING {}").format(
            self._t("gdpr_request"), sql.SQL(", ").join(sets),
            sql.SQL(", ").join(sql.Identifier(c) for c in GDPR_COLS)), [*vals, request_id])
        assert out is not None
        return out

    def delete_all(self, table: str) -> int:
        from psycopg import sql

        if table not in DEMO_TABLES:
            raise ValueError(f"{table} is not a demo table")
        self.cur.execute(sql.SQL("DELETE FROM {}").format(self._t(table)))
        return int(self.cur.rowcount or 0)


class PostgresStore:
    name = "lakebase"

    def __init__(self, lb: Any = None) -> None:
        self._lb = lb
        self._lock = threading.Lock()
        self._checked_at = 0.0
        self._ok = False
        self._reason: str | None = "not checked yet"
        self._missing: list[str] = []
        self._indexes: dict[str, bool] | None = None

    @property
    def lb(self) -> Any:
        if self._lb is None:
            from mdt.core import lakebase

            return lakebase.get()
        return self._lb

    @property
    def schema(self) -> str:
        return self.lb.schema

    def _t(self, table: str) -> Any:
        from mdt.core.lakebase import ident

        return ident(self.schema, table)

    # availability
    def prepare(self, force: bool = False) -> dict[str, Any]:
        """Check reachability + tables + the partial UNIQUE indexes (cached; re-checked after the retry interval)."""
        with self._lock:
            if not force and self._checked_at and time.time() - self._checked_at < settings.breaker_retry_s:
                return self._state()
        ok, why = self.lb.configured()
        missing: list[str] = []
        indexes: dict[str, bool] | None = None
        if ok:
            try:
                rows = self.lb.query(
                    "SELECT t.name, to_regclass(%s || '.' || t.name) IS NOT NULL AS present "
                    "FROM unnest(%s::text[]) AS t(name)", [f'"{self.schema}"', list(TABLES)])
                missing = [r["name"] for r in rows if not r["present"]]
                defs = self.lb.query("SELECT tablename, indexdef FROM pg_indexes WHERE schemaname = %s",
                                     [self.schema])
                indexes = {}
                for rule, (table, needles) in UNIQUE_RULES.items():
                    indexes[rule] = any(r["tablename"] == table and all(n in str(r["indexdef"]).upper()
                                                                       for n in needles) for r in defs)
                missing += [f"partial UNIQUE index ({rule})" for rule, present in indexes.items() if not present]
                if missing:
                    log.warning("Lakebase schema %s is missing %s (governed writes answer 503)", self.schema,
                                ", ".join(missing))
                why = _missing_message(self.schema, missing) if missing else None
                ok = not missing
            except Unavailable as e:
                ok, why = False, e.detail
            except Exception as e:  # noqa: BLE001
                state = str(getattr(e, "sqlstate", "") or "")
                hint = " — run the setup job (schema or grants missing)" if state.startswith("42") else ""
                ok, why = False, f"Lakebase check failed: {type(e).__name__}: {str(e)[:200]}{hint}"
        with self._lock:
            self._ok, self._reason, self._missing, self._checked_at = ok, why, missing, time.time()
            self._indexes = indexes
            return self._state()

    def _state(self) -> dict[str, Any]:
        return {"ok": self._ok, "reason": self._reason, "schema": self.schema, "missing": list(self._missing),
                "unique_indexes": dict(self._indexes) if self._indexes is not None else None,
                "checked_s_ago": round(time.time() - self._checked_at, 1) if self._checked_at else None}

    def status(self) -> dict[str, Any]:
        """The last check (no I/O) — /api/health stays fast; ``prepare`` refreshes it."""
        ok, why = self.lb.configured()
        if not ok:
            return {"ok": False, "reason": why, "schema": self.schema, "missing": [], "unique_indexes": None,
                    "checked_s_ago": None}
        with self._lock:
            return self._state()

    def require(self) -> None:
        st = self.prepare()
        if not st["ok"]:
            reason = st["reason"] or "unavailable"
            raise StoreUnavailable(reason if "setup job" in reason
                                   else f"The operational store (Lakebase) is unavailable: {reason}")

    def _invalidate_check(self) -> None:
        with self._lock:
            self._checked_at = 0.0

    def _rows(self, statement: Any, params: Any = None) -> list[dict[str, Any]]:
        try:
            return self.lb.query(statement, params)
        except Exception as e:  # noqa: BLE001
            self._invalidate_check()
            err = classify_pg(e)
            raise err from e

    @contextmanager
    def transaction(self) -> Iterator[PgTx]:
        from psycopg.rows import dict_row

        try:
            with self.lb.connection() as conn:
                with conn.transaction():
                    with conn.cursor(row_factory=dict_row) as cur:
                        yield PgTx(self, cur)
        except (DuplicateApproval, DuplicateRequest):
            raise
        except AppError as e:
            from mdt.core.lakebase import LakebaseUnavailable

            if isinstance(e, LakebaseUnavailable):      # the connection itself failed
                self._invalidate_check()
                raise StoreUnavailable(f"The operational store (Lakebase) is unavailable: {e.detail}") from e
            raise                                       # a rule refused the write / a dependency answered (4xx/503)
        except Exception as e:  # noqa: BLE001
            self._invalidate_check()
            raise classify_pg(e) from e

    def _write(self, fn: Callable[[PgTx], Any]) -> Any:
        with self.transaction() as tx:
            return fn(tx)

    # reads
    def active_admins(self) -> list[dict[str, Any]]:
        from psycopg import sql

        return self._rows(sql.SQL("SELECT email, granted_by, granted_at, reason FROM {} WHERE revoked_at IS NULL "
                                  "ORDER BY granted_at").format(self._t("app_admin")))

    def list_audit(self, limit: int, target: str | None = None) -> list[dict[str, Any]]:
        from psycopg import sql

        where = sql.SQL(" WHERE target = %s") if target else sql.SQL("")
        return self._rows(sql.SQL("SELECT id, at, actor, action, target, detail FROM {}").format(self._t("audit_log"))
                          + where + sql.SQL(" ORDER BY id DESC LIMIT {}").format(sql.Literal(int(limit))),
                          [target] if target else None)

    def latest_triage_map(self, alert_ids: list[str]) -> dict[str, dict[str, Any]]:
        from psycopg import sql

        if not alert_ids:
            return {}
        rows = self._rows(sql.SQL(
            f"SELECT {', '.join(TRIAGE_COLS)} FROM (SELECT {', '.join(TRIAGE_COLS)}, ROW_NUMBER() OVER "
            "(PARTITION BY alert_id ORDER BY at DESC, triage_id) AS rn FROM {} WHERE alert_id = ANY(%s)) x "
            "WHERE rn = 1").format(self._t("alert_triage")), [list(alert_ids)])
        return {r["alert_id"]: r for r in rows}

    def list_investigations(self, limit: int) -> list[dict[str, Any]]:
        from psycopg import sql

        cols = ", ".join(f"i.{c}" for c in INVESTIGATION_COLS)
        return self._rows(sql.SQL(
            f"SELECT {cols}, (SELECT COUNT(*) FROM {{}} d WHERE d.investigation_id = i.investigation_id) AS devices, "
            "(SELECT COUNT(*) FROM {} s WHERE s.investigation_id = i.investigation_id) AS signatures "
            "FROM {} i ORDER BY i.created_at DESC LIMIT {}").format(
            self._t("recall_investigation_device"), self._t("recall_signature"), self._t("recall_investigation"),
            sql.Literal(int(limit))))

    def get_investigation(self, investigation_id: uuid.UUID) -> dict[str, Any] | None:
        from psycopg import sql

        rows = self._rows(sql.SQL(f"SELECT {', '.join(INVESTIGATION_COLS)} FROM {{}} WHERE investigation_id = %s")
                          .format(self._t("recall_investigation")), [investigation_id])
        return rows[0] if rows else None

    def signatures(self, investigation_id: uuid.UUID) -> list[dict[str, Any]]:
        from psycopg import sql

        return self._rows(sql.SQL(f"SELECT {', '.join(SIGNATURE_COLS)} FROM {{}} WHERE investigation_id = %s "
                                  "ORDER BY signed_at, signature_id").format(self._t("recall_signature")),
                          [investigation_id])

    def investigation_devices(self, investigation_id: uuid.UUID, limit: int | None) -> list[dict[str, Any]]:
        from psycopg import sql

        q = sql.SQL(f"SELECT {', '.join(DEVICE_COLS)} FROM {{}} WHERE investigation_id = %s ORDER BY serial_number") \
            .format(self._t("recall_investigation_device"))
        if limit:
            q = q + sql.SQL(" LIMIT {}").format(sql.Literal(int(limit)))
        return self._rows(q, [investigation_id])

    def list_gdpr(self, limit: int) -> list[dict[str, Any]]:
        from psycopg import sql

        return self._rows(sql.SQL(f"SELECT {', '.join(GDPR_COLS)} FROM {{}} ORDER BY requested_at DESC LIMIT {{}}")
                          .format(self._t("gdpr_request"), sql.Literal(int(limit))))

    # admin writes
    def grant_admin(self, email: str, granted_by: str, reason: str) -> dict[str, Any]:
        from psycopg import sql

        def fn(tx: PgTx) -> dict[str, Any]:
            row = tx._one(sql.SQL(
                "INSERT INTO {} (email, granted_by, granted_at, reason) VALUES (%s, %s, now(), %s) "
                "ON CONFLICT (email) DO UPDATE SET granted_by = EXCLUDED.granted_by, granted_at = EXCLUDED.granted_at, "
                "reason = EXCLUDED.reason, revoked_by = NULL, revoked_at = NULL, revoke_reason = NULL "
                "RETURNING email, granted_by, granted_at, reason").format(self._t("app_admin")),
                [email, granted_by, reason])
            tx.audit(granted_by, "admin.grant", email, {"reason": reason})
            return dict(row or {})
        return self._write(fn)

    def revoke_admin(self, email: str, revoked_by: str, reason: str) -> dict[str, Any] | None:
        from psycopg import sql

        def fn(tx: PgTx) -> dict[str, Any] | None:
            row = tx._one(sql.SQL(
                "UPDATE {} SET revoked_by = %s, revoked_at = now(), revoke_reason = %s "
                "WHERE email = %s AND revoked_at IS NULL "
                "RETURNING email, revoked_by, revoked_at, revoke_reason").format(self._t("app_admin")),
                [revoked_by, reason, email])
            if row is None:
                return None
            tx.audit(revoked_by, "admin.revoke", email, {"reason": reason})
            return row
        return self._write(fn)

    def audit(self, actor: str, action: str, target: str | None, detail: dict[str, Any]) -> None:
        self._write(lambda tx: tx.audit(actor, action, target, detail))


# ── current store ────────────────────────────────────────────────────────────────────────────────────────────
_store: Any = None
_store_lock = threading.Lock()


def get() -> Any:
    global _store
    with _store_lock:
        if _store is None:
            _store = PostgresStore()
        return _store


def set_store(s: Any | None) -> None:
    """Swap the store (tests); ``None`` restores the Lakebase store."""
    global _store
    with _store_lock:
        _store = s


def parse_uuid(value: Any, what: str = "id") -> uuid.UUID:
    try:
        return uuid.UUID(str(value))
    except (TypeError, ValueError) as e:
        raise BadRequest(f"{what} must be a UUID") from e
