"""Test doubles that BEHAVE like the real backends (offline).

* :class:`SqliteLakebase` — the ``Lakebase`` surface the tiers use (``schema``, ``configured``, ``query``) backed by an
  in-memory SQLite database with an attached ``mdt_ops`` schema: ``serving_<dataset>`` tables loaded from the fixture
  rows, ``live_device_alerts`` (= the fixture health alerts) and ``alert_triage``. It EXECUTES the Postgres text the
  app renders (``psycopg.sql`` objects via ``as_string``; ``%s`` → ``?``; ``x = ANY(%s)`` → ``x IN (SELECT value FROM
  json_each(?))``), and raises ``psycopg.errors.UndefinedTable`` (SQLSTATE 42P01) for a missing table or
  ``LakebaseUnavailable`` when ``down``.
* :class:`SqliteWarehouse` — a ``warehouse.query`` replacement executing the Databricks SQL the app renders (catalog
  part of 3-part names dropped, ``:pN`` named parameters) over the same rows; every value comes back as a STRING like
  the Statement Execution API; ``WarehouseError`` (TABLE_OR_VIEW_NOT_FOUND) for missing tables, ``WarehouseUnavailable``
  when ``down``.
* :class:`FakeStore` — the operational store with the real semantics (partial UNIQUE indexes, rollback on error, an
  audit row per write) behind the same transaction primitives as ``PostgresStore``.
* :class:`FakeWorkspace` — the SDK surface the app calls (jobs, current user, registry, lineage REST, pipelines).
"""
from __future__ import annotations

import copy
import datetime as dt
import json
import re
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from types import SimpleNamespace
from typing import Any, Iterator

import psycopg.errors

from mdt.core import store as store_mod
from mdt.core import warehouse
from mdt.core.lakebase import LakebaseUnavailable

SQLITE_TYPE = {"STRING": "TEXT", "INT": "INTEGER", "BIGINT": "INTEGER", "DOUBLE": "REAL", "BOOLEAN": "INTEGER",
               "DATE": "TEXT", "TIMESTAMP": "TEXT"}


def _create(conn: sqlite3.Connection, schema: str, table: str, columns: list[dict[str, Any]],
            rows: list[dict[str, Any]]) -> None:
    cols = ", ".join(f'"{c["name"]}" {SQLITE_TYPE.get(c["type"].upper(), "TEXT")}' for c in columns)
    conn.execute(f'CREATE TABLE "{schema}"."{table}" ({cols})')
    names = [c["name"] for c in columns]
    if rows:
        conn.executemany(f'INSERT INTO "{schema}"."{table}" VALUES ({", ".join("?" for _ in names)})',
                         [[r.get(n) for n in names] for r in rows])


class SqliteLakebase:
    schema = "mdt_ops"

    def __init__(self, contract: dict[str, Any], rows: dict[str, list[dict[str, Any]]], *,
                 served: set[str] | None = None, live: bool = True, down: bool = False) -> None:
        self.down = down
        self.calls: list[tuple[str, list[Any]]] = []
        self.lock = threading.Lock()
        self.conn = sqlite3.connect(":memory:", check_same_thread=False)
        self.conn.execute("ATTACH DATABASE ':memory:' AS mdt_ops")
        by_name = {d["name"]: d for d in contract["datasets"]}
        for name, ds in by_name.items():
            if ds.get("serve_lakebase") and (served is None or name in served):
                _create(self.conn, "mdt_ops", f"serving_{name}", ds["columns"], rows.get(name, []))
        if live:
            _create(self.conn, "mdt_ops", "live_device_alerts", by_name["health_alerts"]["columns"],
                    rows.get("health_alerts", []))
        self.conn.execute('CREATE TABLE "mdt_ops"."alert_triage" (triage_id TEXT, alert_id TEXT, decision TEXT, '
                          'note TEXT, actor TEXT, at TEXT)')

    def configured(self) -> tuple[bool, str | None]:
        return True, None

    @staticmethod
    def translate(text: str, params: list[Any]) -> tuple[str, list[Any]]:
        out_params = []
        idx = 0

        def repl(m: re.Match[str]) -> str:
            return f"{m.group(1)} IN (SELECT value FROM json_each(?))"
        any_positions = [m.start() for m in re.finditer(r"= ANY\(%s\)", text)]
        placeholders = [m.start() for m in re.finditer(r"%s", text)]
        for pos in placeholders:
            v = params[idx]
            idx += 1
            out_params.append(json.dumps(v) if (pos - 6) in any_positions else v)
        text = re.sub(r"(\S+) = ANY\(%s\)", repl, text)
        text = text.replace("%s", "?").replace("%%", "%")
        return text, out_params

    def query(self, statement: Any, params: Any = None) -> list[dict[str, Any]]:
        text = statement.as_string(None) if hasattr(statement, "as_string") else str(statement)
        self.calls.append((text, list(params or [])))
        if self.down:
            raise LakebaseUnavailable("Lakebase connection failed: PoolTimeout: couldn't get a connection after 15 sec")
        sql, args = self.translate(text, list(params or []))
        with self.lock:
            try:
                cur = self.conn.execute(sql, args)
            except sqlite3.OperationalError as e:
                if "no such table" in str(e):
                    raise psycopg.errors.UndefinedTable(f"relation does not exist ({e})") from None
                raise
            cols = [d[0] for d in cur.description] if cur.description else []
            return [dict(zip(cols, r)) for r in cur.fetchall()]

    def add_triage(self, row: dict[str, Any]) -> None:
        with self.lock:
            self.conn.execute('INSERT INTO "mdt_ops"."alert_triage" VALUES (?, ?, ?, ?, ?, ?)',
                              [str(row["triage_id"]), row["alert_id"], row["decision"], row.get("note"), row["actor"],
                               row["at"].astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")])

    def clear_triage(self) -> None:
        with self.lock:
            self.conn.execute('DELETE FROM "mdt_ops"."alert_triage"')


class ExplodingDb(SqliteLakebase):
    def query(self, statement: Any, params: Any = None) -> list[dict[str, Any]]:
        raise RuntimeError("driver bug")


class SqliteWarehouse:
    def __init__(self, contract: dict[str, Any], rows: dict[str, list[dict[str, Any]]], *,
                 missing: set[str] | None = None, down: bool = False) -> None:
        self.down = down
        self.calls: list[tuple[str, list[Any]]] = []
        self.lock = threading.Lock()
        self.conn = sqlite3.connect(":memory:", check_same_thread=False)
        schemas = sorted({d["schema"] for d in contract["datasets"]})
        for s in schemas:
            self.conn.execute(f"ATTACH DATABASE ':memory:' AS {s}")
        for ds in contract["datasets"]:
            if ds["table"] in (missing or set()):
                continue
            _create(self.conn, ds["schema"], ds["table"], ds["columns"], rows.get(ds["name"], []))

    def __call__(self, sql: str, params: list[Any] | None = None, **_: Any) -> tuple[list[tuple[str, str]],
                                                                                   list[list[Any]]]:
        self.calls.append((sql, list(params or [])))
        if self.down:
            raise warehouse.WarehouseUnavailable("warehouse call failed: ConnectionError: warehouse is stopped")
        text = re.sub(r"`[^`]+`\.(`[^`]+`\.`[^`]+`)", r"\1", sql)
        bind = {p.name: p.value for p in params or []}
        with self.lock:
            try:
                cur = self.conn.execute(text, bind)
            except sqlite3.OperationalError as e:
                if "no such table" in str(e):
                    raise warehouse.WarehouseError(f"statement FAILED: [TABLE_OR_VIEW_NOT_FOUND] {e}") from None
                raise
            cols = [d[0] for d in cur.description] if cur.description else []
            rows = [[None if v is None else str(v) for v in r] for r in cur.fetchall()]
        return [(c, "STRING") for c in cols], rows


# ── operational store ────────────────────────────────────────────────────────────────────────────────────────
class _Tx:
    def __init__(self, s: "FakeStore") -> None:
        self.s = s

    def audit(self, actor: str, action: str, target: str | None, detail: dict[str, Any]) -> None:
        self.s._audit(actor, action, target, detail)

    def lock(self, key: str) -> None:
        self.s.locks.append(key)

    def alert(self, alert_id: str) -> dict[str, Any] | None:
        hit = self.s.live_alerts.get(alert_id)
        return copy.deepcopy(hit) if hit else None

    def latest_triage(self, alert_id: str) -> dict[str, Any] | None:
        rows = [r for r in self.s.triage if r["alert_id"] == alert_id]
        return copy.deepcopy(max(rows, key=lambda r: r["at"])) if rows else None

    def insert_triage(self, alert_id: str, decision: str, note: str | None, actor: str) -> dict[str, Any]:
        row = {"triage_id": uuid.uuid4(), "alert_id": alert_id, "decision": decision, "note": note, "actor": actor,
               "at": self.s.now()}
        self.s.triage.append(row)
        self.s.pending_mirror.append(row)
        return copy.deepcopy(row)

    def insert_investigation(self, row: dict[str, Any]) -> dict[str, Any]:
        rec = {c: copy.deepcopy(row.get(c)) for c in store_mod.INVESTIGATION_COLS}
        self.s.investigations[row["investigation_id"]] = rec
        return copy.deepcopy(rec)

    def insert_devices(self, investigation_id: uuid.UUID, devices: list[dict[str, Any]]) -> int:
        keys = {(d["investigation_id"], d["serial_number"]) for d in self.s.devices}
        for d in devices:
            k = (investigation_id, d["serial_number"])
            if k in keys:
                raise store_mod.StoreUnavailable("duplicate key")            # the primary key
            keys.add(k)
            self.s.devices.append({"investigation_id": investigation_id, **copy.deepcopy(d)})
        return len(devices)

    def delete_devices(self, investigation_id: uuid.UUID) -> int:
        before = len(self.s.devices)
        self.s.devices = [d for d in self.s.devices if d["investigation_id"] != investigation_id]
        return before - len(self.s.devices)

    def investigation(self, investigation_id: uuid.UUID, for_update: bool = False) -> dict[str, Any] | None:
        hit = self.s.investigations.get(investigation_id)
        return copy.deepcopy(hit) if hit else None

    def update_investigation(self, investigation_id: uuid.UUID, fields: dict[str, Any]) -> dict[str, Any]:
        rec = self.s.investigations[investigation_id]
        rec.update(copy.deepcopy(fields))
        rec["updated_at"] = self.s.now()
        rec["version"] = int(rec.get("version") or 1) + 1
        return copy.deepcopy(rec)

    def approval(self, investigation_id: uuid.UUID) -> dict[str, Any] | None:
        hit = next((r for r in self.s.sigs if r["investigation_id"] == investigation_id
                    and r["meaning"] == "APPROVED"), None)
        return copy.deepcopy(hit) if hit else None

    def insert_signature(self, row: dict[str, Any]) -> dict[str, Any]:
        if row["meaning"] == "APPROVED":                                   # the partial UNIQUE index
            existing = next((r for r in self.s.sigs if r["investigation_id"] == row["investigation_id"]
                             and r["meaning"] == "APPROVED"), None)
            if existing:
                raise store_mod.DuplicateApproval(copy.deepcopy(existing))
        rec = copy.deepcopy(row)
        self.s.sigs.append(rec)
        return copy.deepcopy(rec)

    def insert_gdpr(self, row: dict[str, Any]) -> dict[str, Any]:
        open_ = next((r for r in self.s.gdpr.values() if r["subject_id"] == row["subject_id"]
                      and r["status"] in ("REQUESTED", "APPLYING")), None)
        if open_:
            raise store_mod.DuplicateRequest(copy.deepcopy(open_))
        rec = {c: copy.deepcopy(row.get(c)) for c in store_mod.GDPR_COLS}
        self.s.gdpr[row["request_id"]] = rec
        return copy.deepcopy(rec)

    def gdpr(self, request_id: uuid.UUID, for_update: bool = False) -> dict[str, Any] | None:
        hit = self.s.gdpr.get(request_id)
        return copy.deepcopy(hit) if hit else None

    def update_gdpr(self, request_id: uuid.UUID, fields: dict[str, Any]) -> dict[str, Any]:
        self.s.gdpr[request_id].update(copy.deepcopy(fields))
        return copy.deepcopy(self.s.gdpr[request_id])

    def delete_all(self, table: str) -> int:
        attr = {"recall_signature": "sigs", "recall_investigation_device": "devices", "alert_triage": "triage"}
        if table in attr:
            n = len(getattr(self.s, attr[table]))
            setattr(self.s, attr[table], [])
            if table == "alert_triage":
                self.s.cleared_triage = True
            return n
        if table == "recall_investigation":
            n = len(self.s.investigations)
            self.s.investigations.clear()
            return n
        if table == "gdpr_request":
            n = len(self.s.gdpr)
            self.s.gdpr.clear()
            return n
        raise ValueError(table)


class FakeStore:
    name = "lakebase"
    STATE = ("admins", "audit_rows", "triage", "investigations", "devices", "sigs", "gdpr")

    def __init__(self, live_alerts: list[dict[str, Any]] | None = None, mirror: SqliteLakebase | None = None) -> None:
        self.down = False
        self.missing: list[str] = []
        self.admins: dict[str, dict[str, Any]] = {}
        self.audit_rows: list[dict[str, Any]] = []
        self.triage: list[dict[str, Any]] = []
        self.investigations: dict[uuid.UUID, dict[str, Any]] = {}
        self.devices: list[dict[str, Any]] = []
        self.sigs: list[dict[str, Any]] = []
        self.gdpr: dict[uuid.UUID, dict[str, Any]] = {}
        self.live_alerts = {a["alert_id"]: dict(a) for a in (live_alerts or [])}
        self.mirror = mirror
        self.pending_mirror: list[dict[str, Any]] = []
        self.cleared_triage = False
        self.locks: list[str] = []
        self._lock = threading.RLock()
        self._tick = 0

    def now(self) -> dt.datetime:
        self._tick += 1                                   # strictly increasing timestamps
        return dt.datetime(2026, 12, 8, 9, 0, 0, tzinfo=dt.timezone.utc) + dt.timedelta(milliseconds=self._tick)

    def _check(self) -> None:
        if self.down:
            raise store_mod.StoreUnavailable("The operational store (Lakebase) is unavailable: connection refused")
        if self.missing:
            raise store_mod.StoreUnavailable(store_mod._missing_message("mdt_ops", self.missing))

    def _audit(self, actor: str, action: str, target: str | None, detail: dict[str, Any]) -> None:
        from mdt.core.envelope import clean

        self.audit_rows.append({"id": len(self.audit_rows) + 1, "at": self.now(), "actor": actor, "action": action,
                                "target": target, "detail": clean(detail)})

    def status(self) -> dict[str, Any]:
        return {"ok": not self.down and not self.missing, "reason": "connection refused" if self.down else None,
                "schema": "mdt_ops", "missing": list(self.missing)}

    def prepare(self, force: bool = False) -> dict[str, Any]:
        return self.status()

    def require(self) -> None:
        self._check()

    @contextmanager
    def transaction(self) -> Iterator[_Tx]:
        self._check()
        with self._lock:
            saved = {k: copy.deepcopy(getattr(self, k)) for k in self.STATE}
            self.pending_mirror = []
            self.cleared_triage = False
            try:
                yield _Tx(self)
            except BaseException:
                for k, v in saved.items():
                    setattr(self, k, v)
                raise
            if self.mirror is not None:
                if self.cleared_triage:
                    self.mirror.clear_triage()
                for r in self.pending_mirror:
                    self.mirror.add_triage(r)

    # reads
    def active_admins(self) -> list[dict[str, Any]]:
        self._check()
        return [copy.deepcopy(r) for r in self.admins.values() if r.get("revoked_at") is None]

    def list_audit(self, limit: int, target: str | None = None) -> list[dict[str, Any]]:
        self._check()
        rows = [r for r in reversed(self.audit_rows) if target is None or r["target"] == target]
        return copy.deepcopy(rows[:limit])

    def latest_triage_map(self, alert_ids: list[str]) -> dict[str, dict[str, Any]]:
        self._check()
        out: dict[str, dict[str, Any]] = {}
        for r in self.triage:
            if r["alert_id"] in alert_ids and (r["alert_id"] not in out or r["at"] > out[r["alert_id"]]["at"]):
                out[r["alert_id"]] = copy.deepcopy(r)
        return out

    def list_investigations(self, limit: int) -> list[dict[str, Any]]:
        self._check()
        rows = sorted(self.investigations.values(), key=lambda r: r["created_at"], reverse=True)[:limit]
        return [{**copy.deepcopy(r), "devices": sum(1 for d in self.devices if d["investigation_id"] == r["investigation_id"]),
                 "signatures": sum(1 for s in self.sigs if s["investigation_id"] == r["investigation_id"])}
                for r in rows]

    def get_investigation(self, investigation_id: uuid.UUID) -> dict[str, Any] | None:
        self._check()
        hit = self.investigations.get(investigation_id)
        return copy.deepcopy(hit) if hit else None

    def signatures(self, investigation_id: uuid.UUID) -> list[dict[str, Any]]:
        self._check()
        return [copy.deepcopy(s) for s in self.sigs if s["investigation_id"] == investigation_id]

    def investigation_devices(self, investigation_id: uuid.UUID, limit: int | None) -> list[dict[str, Any]]:
        self._check()
        rows = sorted((d for d in self.devices if d["investigation_id"] == investigation_id),
                      key=lambda d: d["serial_number"])
        return copy.deepcopy(rows[:limit] if limit else rows)

    def list_gdpr(self, limit: int) -> list[dict[str, Any]]:
        self._check()
        return copy.deepcopy(sorted(self.gdpr.values(), key=lambda r: r["requested_at"], reverse=True)[:limit])

    # admin writes
    def grant_admin(self, email: str, granted_by: str, reason: str) -> dict[str, Any]:
        with self.transaction() as tx:
            self.admins[email] = {"email": email, "granted_by": granted_by, "granted_at": self.now(), "reason": reason,
                                  "revoked_by": None, "revoked_at": None, "revoke_reason": None}
            tx.audit(granted_by, "admin.grant", email, {"reason": reason})
        return {k: self.admins[email][k] for k in ("email", "granted_by", "granted_at", "reason")}

    def revoke_admin(self, email: str, revoked_by: str, reason: str) -> dict[str, Any] | None:
        with self.transaction() as tx:
            row = self.admins.get(email)
            if row is None or row.get("revoked_at") is not None:
                return None
            row.update(revoked_by=revoked_by, revoked_at=self.now(), revoke_reason=reason)
            tx.audit(revoked_by, "admin.revoke", email, {"reason": reason})
        return {k: row[k] for k in ("email", "revoked_by", "revoked_at", "revoke_reason")}

    def audit(self, actor: str, action: str, target: str | None, detail: dict[str, Any]) -> None:
        with self.transaction() as tx:
            tx.audit(actor, action, target, detail)


# ── workspace ────────────────────────────────────────────────────────────────────────────────────────────────
class FakeJobs:
    def __init__(self) -> None:
        self.calls: list[tuple[int, dict[str, str] | None]] = []
        self.raise_on_run: Exception | None = None
        self.raise_on_list: Exception | None = None
        self.next_run_id = 9001

    def run_now(self, job_id: int, job_parameters: dict[str, str] | None = None, **_: Any) -> Any:
        if self.raise_on_run is not None:
            raise self.raise_on_run
        self.calls.append((job_id, job_parameters))
        run_id = self.next_run_id
        self.next_run_id += 1
        return SimpleNamespace(response=SimpleNamespace(run_id=run_id))

    def _run(self, job_id: int, run_id: int) -> Any:
        return SimpleNamespace(run_id=run_id, job_id=job_id, run_page_url=None,
                               state=SimpleNamespace(life_cycle_state=SimpleNamespace(value="RUNNING"),
                                                     result_state=None, state_message=""),
                               status=SimpleNamespace(state=SimpleNamespace(value="RUNNING")),
                               start_time=1765180800000, end_time=0, run_duration=0,
                               trigger=SimpleNamespace(value="ONE_TIME"))

    def list_runs(self, job_id: int, limit: int = 5, **_: Any) -> Iterator[Any]:
        if self.raise_on_list is not None:
            raise self.raise_on_list
        return iter([self._run(job_id, 100 + i) for i in range(2)])

    def get_run(self, run_id: int) -> Any:
        return self._run(1, run_id)


class FakeWorkspace:
    def __init__(self, user: str = "dev.user@example.com", host: str = "https://workspace.example") -> None:
        self.jobs = FakeJobs()
        self.config = SimpleNamespace(host=host)
        self.current_user = SimpleNamespace(me=lambda: SimpleNamespace(user_name=user))
        self.lineage: dict[str, Any] | Exception = RuntimeError("lineage not configured")
        self.api_client = SimpleNamespace(do=self._do)
        self.model_versions = SimpleNamespace(get_by_alias=self._alias)
        self.pipelines = SimpleNamespace(get=lambda pipeline_id: SimpleNamespace(
            name="medtech-device-traceability-medallion", state=SimpleNamespace(value="IDLE"),
            latest_updates=[SimpleNamespace(update_id="u2", state=SimpleNamespace(value="COMPLETED"),
                                            creation_time="2026-12-07T19:00:00Z")]))
        self.api_calls: list[tuple[str, str, Any]] = []

    def _do(self, method: str, path: str, query: Any = None, **_: Any) -> Any:
        self.api_calls.append((method, path, query))
        if isinstance(self.lineage, Exception):
            raise self.lineage
        return self.lineage

    def _alias(self, full_name: str, alias: str) -> Any:
        return SimpleNamespace(version=3, run_id="run-3", status=SimpleNamespace(value="READY"))
