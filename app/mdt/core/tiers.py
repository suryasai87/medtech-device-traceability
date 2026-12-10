"""Analytical reads — the guarded choke point (CONTRACT §0 rule 2).

Three entry points share ONE tier walk (breakers, per-table marks, notes, cache):

* ``read_dataset(name, filters, limit) -> (rows, source, notes)`` — rows of one contract dataset.
* ``count_by(name, group_by, eq) -> (rows, source, notes)`` — ``COUNT(*)`` per group, pushed down to SQL.
* ``run_hot(HotQuery) -> (rows, source, notes, ms)`` — a hot-path statement (joins, IN-lists) written ONCE in the
  common SQL subset and rendered for Postgres (Lakebase ``serving_*``) or Databricks SQL (gold tables) by
  :class:`Sql`; the snapshot tier runs the query's Python equivalent over the bundled rows, so all three tiers return
  the same rows (tests assert this on fixture rows).

Tiers, in ``MDT_TIERS`` order:

1. **Lakebase** ``<MDT_LAKEBASE_SCHEMA>.serving_<name>`` — only for datasets the contract marks ``serve_lakebase``.
2. **SQL warehouse** ``<catalog>.<prefix+layer>.<table>`` (Statement Execution API) — values arrive as strings and
   are cast per the contract column types, so the rows equal the snapshot rows.
3. **Snapshot** ``app/mdt/data/snapshot/<name>.json.gz`` — always the last resort; never raises.

Rules: dataset names, tables and columns come from the contract only (validated identifiers); filter values are bound
parameters and only allowed on the dataset's declared ``filters`` or primary-key columns (else :class:`BadRequest`
→ 400). A tier that is down (connection, auth, timeout) opens a per-tier circuit breaker (re-probe after
``MDT_BREAKER_RETRY_S`` = 60 s); a statement that fails on one table (Postgres SQLSTATE class 42: ``42P01`` undefined
table, ``42501`` insufficient privilege; ``TABLE_OR_VIEW_NOT_FOUND`` / ``PERMISSION_DENIED`` on the warehouse) marks
only that dataset (or hot query) for that tier — a missing grant is not an outage. Live dataset reads are cached for
``MDT_CACHE_TTL_S`` = 300 s per (name, filters, limit). Rows are returned in contract column order with typed JSON
values (INT → int, DOUBLE/DECIMAL → float, BOOLEAN → bool, DATE → ``YYYY-MM-DD``, TIMESTAMP → naive-UTC ISO) and sorted
by the primary key when one is declared, so every tier returns identical content.
"""
from __future__ import annotations

import abc
import datetime as dt
import json
import logging
import math
import re
import threading
import time
from decimal import Decimal
from typing import Any, Callable, Iterable

from mdt.core import contract as contract_mod
from mdt.core import snapshot
from mdt.core.config import settings
from mdt.core.contract import Dataset
from mdt.core.errors import BadRequest, NotFound, Unavailable

log = logging.getLogger("mdt.tiers")

DEFAULT_LIMIT = 2_000           # /api/ds default; it adds a note when a result is cut
MAX_LIMIT = 60_000              # the largest dataset (device_trace ≈ 52k rows) fits in one internal read
#: datasets too large to read whole through /api/ds: a read must carry one of these filters (else 400). A contract
#: dataset may also declare ``"required_filters": [...]`` itself.
REQUIRED_FILTERS: dict[str, tuple[str, ...]] = {}
INT_TYPES = ("INT", "BIGINT", "SMALLINT", "TINYINT", "LONG", "INTEGER", "SHORT", "BYTE")
FLOAT_TYPES = ("DOUBLE", "FLOAT", "REAL")


# ── tier outcomes ────────────────────────────────────────────────────────────────────────────────────────────
class TierSkip(Exception):
    """The tier does not apply (not configured, dataset not served there) — no breaker, no note on its own."""


class TierDown(Exception):
    """The tier is unusable (connection, auth, timeout) — opens its circuit breaker."""


class TableMissing(Exception):
    """This dataset failed on this tier only (missing table / column / privilege) — marks (tier, dataset)."""


# ── typing ───────────────────────────────────────────────────────────────────────────────────────────────────
def _base(t: str) -> str:
    return re.split(r"[(<]", (t or "STRING").upper(), maxsplit=1)[0].strip()


def _to_ts(v: Any) -> str | None:
    if isinstance(v, dt.datetime):
        d = v
    elif isinstance(v, dt.date):
        d = dt.datetime(v.year, v.month, v.day)
    else:
        s = str(v).strip()
        if not s:
            return None
        s = s.replace(" ", "T", 1) if "T" not in s and len(s) > 10 else s
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        try:
            d = dt.datetime.fromisoformat(s)
        except ValueError:
            return str(v)
    if d.tzinfo is not None:
        d = d.astimezone(dt.timezone.utc).replace(tzinfo=None)
    return d.isoformat(timespec="microseconds" if d.microsecond else "seconds")


def _to_date(v: Any) -> str | None:
    if isinstance(v, dt.datetime):
        return v.date().isoformat()
    if isinstance(v, dt.date):
        return v.isoformat()
    s = str(v).strip()
    if not s:
        return None
    try:
        return dt.date.fromisoformat(s[:10]).isoformat()
    except ValueError:
        return s


def _to_bool(v: Any) -> bool | None:
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return bool(v)
    s = str(v).strip().lower()
    if s in ("true", "t", "1", "yes", "y"):
        return True
    if s in ("false", "f", "0", "no", "n"):
        return False
    raise ValueError(f"not a boolean: {v!r}")


def coerce(v: Any, spark_type: str, *, strict: bool = False) -> Any:
    """One value → the JSON type of its contract column type. ``strict`` raises ValueError on a bad value (used for
    filters from the query string); otherwise a bad value becomes None (a read never fails on one cell)."""
    if v is None:
        return None
    t = _base(spark_type)
    try:
        if t in INT_TYPES:
            if isinstance(v, bool):
                return int(v)
            if isinstance(v, int):
                return v
            if isinstance(v, (float, Decimal)):
                f = float(v)
                if not math.isfinite(f):
                    return None
                if strict and f != int(f):
                    raise ValueError(f"not an integer: {v!r}")
                return int(f)
            s = str(v).strip()
            if s == "":
                return None
            try:
                return int(s)
            except ValueError:
                f = float(s)
                if strict and f != int(f):
                    raise
                return int(f)
        if t in FLOAT_TYPES or t == "DECIMAL":
            if isinstance(v, str) and v.strip() == "":
                return None
            f = float(v)
            if not math.isfinite(f):
                if strict:
                    raise ValueError(f"not a finite number: {v!r}")
                return None
            return f
        if t == "BOOLEAN":
            if isinstance(v, str) and v.strip() == "":
                return None
            return _to_bool(v)
        if t == "DATE":
            out = _to_date(v)
            if strict and out is not None:
                dt.date.fromisoformat(out)
            return out
        if t.startswith("TIMESTAMP"):
            out = _to_ts(v)
            if strict and out is not None:
                dt.datetime.fromisoformat(out)
            return out
        if t in ("ARRAY", "MAP", "STRUCT", "VARIANT"):
            if isinstance(v, str):
                try:
                    return json.loads(v)
                except ValueError:
                    return v
            from mdt.core.envelope import clean

            return clean(v)
        if isinstance(v, str):
            return v
        if isinstance(v, (dt.datetime, dt.date)):
            return v.isoformat()
        return str(v)
    except (TypeError, ValueError, ArithmeticError):
        if strict:
            raise ValueError(f"{v!r} is not a valid {t}")
        return None


def conform(row: dict[str, Any], ds: Dataset) -> dict[str, Any]:
    """Contract column order + typed values (columns missing from the row become None)."""
    if not ds.columns:
        from mdt.core.envelope import clean

        return {str(k): clean(v) for k, v in row.items()}
    return {c.name: coerce(row.get(c.name), c.type) for c in ds.columns}


def _fast(t: str) -> Callable[[Any], Any]:
    """A per-type coercer with a fast path for values that already have the right JSON type."""
    base = _base(t)
    if base in INT_TYPES:
        return lambda v: v if type(v) is int or v is None else coerce(v, t)
    if base in FLOAT_TYPES or base == "DECIMAL":
        return lambda v: v if (type(v) is float and math.isfinite(v)) or v is None else coerce(v, t)
    if base == "BOOLEAN":
        return lambda v: v if type(v) is bool or v is None else coerce(v, t)
    if base in ("DATE",) or base.startswith("TIMESTAMP") or base in ("ARRAY", "MAP", "STRUCT", "VARIANT"):
        return lambda v: coerce(v, t)
    return lambda v: v if type(v) is str or v is None else coerce(v, t)


def conform_rows(cols: list[str], raw: list[list[Any]], ds: Dataset) -> list[dict[str, Any]]:
    """Positional rows (snapshot) → conformed dicts; coercers are built once per column (fast for large files)."""
    if not ds.columns:
        return [conform(dict(zip(cols, r)), ds) for r in raw]
    pos = {c: i for i, c in enumerate(cols)}
    plan = [(c.name, pos.get(c.name), _fast(c.type)) for c in ds.columns]
    out = []
    for r in raw:
        n = len(r)
        out.append({name: (fn(r[i]) if i is not None and i < n else None) for name, i, fn in plan})
    return out


def _sort_key(pk: tuple[str, ...]) -> Callable[[dict[str, Any]], tuple]:
    def key(r: dict[str, Any]) -> tuple:
        out = []
        for c in pk:
            v = r.get(c)
            out.append((v is None, "" if v is None else (v if isinstance(v, (int, float, str)) else str(v))))
        return tuple(out)
    return key


def ordered(rows: list[dict[str, Any]], ds: Dataset) -> list[dict[str, Any]]:
    if not ds.primary_key:
        return rows
    try:
        return sorted(rows, key=_sort_key(ds.primary_key))
    except TypeError:
        return rows




def conform_typed(row: dict[str, Any], types: dict[str, str]) -> dict[str, Any]:
    """A hot-query row → typed values for every column named in ``types`` (others cleaned as-is)."""
    from mdt.core.envelope import clean

    return {k: (coerce(v, types[k]) if k in types else clean(v)) for k, v in row.items()}


# ── dialect-neutral SQL ──────────────────────────────────────────────────────────────────────────────────────
class Sql:
    """Renders one hot-path statement for Postgres (Lakebase) or Databricks SQL (warehouse).

    Statement bodies use the common subset only (CTEs, joins, ``GROUP BY``, ``CASE``, ``COUNT(DISTINCT)``,
    ``ROW_NUMBER() OVER``, ``upper(x) LIKE``); table references, placeholders and IN-lists come from here. Identifiers
    are validated (contract / configuration); every value is a bound parameter."""

    def __init__(self, dialect: str, lakebase_schema: str | None = None) -> None:
        if dialect not in ("postgres", "databricks"):
            raise ValueError(dialect)
        self.dialect = dialect
        self.lakebase_schema = lakebase_schema or settings.lakebase_schema
        self.params: list[Any] = []

    def t(self, name: str) -> str:
        """The table of contract dataset ``name`` on this tier."""
        from mdt.core.config import ident

        ds = contract_mod.load().get(name)
        if ds is None:
            raise TableMissing(f"{name} is not in contract.json")
        if self.dialect == "postgres":
            return f'"{ident(self.lakebase_schema)}"."{ident(ds.serving_table)}"'
        return settings.fq(ds.schema, ds.table)

    def ops(self, table: str) -> str:
        """A Lakebase operational table (``live_device_alerts``, ``alert_triage`` …) — Postgres only."""
        from mdt.core.config import ident

        if self.dialect != "postgres":
            raise ValueError("operational tables exist only in Lakebase")
        return f'"{ident(self.lakebase_schema)}"."{ident(table)}"'

    def p(self, value: Any, spark_type: str = "STRING") -> str:
        if self.dialect == "postgres":
            self.params.append(value)
            return "%s"
        from mdt.core import warehouse

        name = f"p{len(self.params)}"
        self.params.append(warehouse.param(name, value, spark_type))
        return f":{name}"

    def isin(self, expr: str, values: Iterable[Any], spark_type: str = "STRING") -> str:
        vals = list(dict.fromkeys(values))
        if not vals:
            return "1 = 0"
        if self.dialect == "postgres":
            self.params.append(vals)
            return f"{expr} = ANY(%s)"
        return f"{expr} IN ({', '.join(self.p(v, spark_type) for v in vals)})"


class HotQuery:
    """One hot-path read.

    * ``sql(q)`` — the statement in the common SQL subset, shared by Lakebase and the warehouse;
    * ``lakebase`` / ``warehouse`` — ``True`` = use ``sql``, a callable = a tier-specific statement, ``"python"``
      (warehouse only) = run ``python`` over rows read from the warehouse, ``None`` = not answered on that tier;
    * ``python(read)`` — the same answer in Python; ``read(dataset, eq)`` returns that tier's typed rows. The snapshot
      tier always answers through it, so every tier returns the same rows;
    * ``types`` — output column types (merged over the column types of ``datasets``);
    * ``notes`` — a query may append notes while it runs (e.g. "triage state unavailable")."""

    def __init__(self, name: str, datasets: Iterable[str], *, sql: Callable[[Sql], str] | None = None,
                 lakebase: Any = True, warehouse: Any = True,
                 python: Callable[[Callable[[str, dict[str, Any] | None], list[dict[str, Any]]]],
                                  list[dict[str, Any]]] | None = None,
                 types: dict[str, str] | None = None, lakebase_datasets: Iterable[str] | None = None) -> None:
        self.name = name
        self.datasets = tuple(datasets)
        self.lakebase_datasets = tuple(self.datasets if lakebase_datasets is None else lakebase_datasets)
        self.lakebase_sql = sql if lakebase is True else (lakebase if callable(lakebase) else None)
        self.warehouse_python = warehouse == "python"
        self.warehouse_sql = sql if warehouse is True else (warehouse if callable(warehouse) else None)
        self.python = python
        self.extra_types = dict(types or {})
        self.notes: list[str] = []

    def types(self) -> dict[str, str]:
        out: dict[str, str] = {}
        for n in self.datasets:
            ds = contract_mod.load().get(n)
            if ds:
                for c in ds.columns:
                    out.setdefault(c.name, c.type)
        out.update(self.extra_types)
        return out


def _typed_eq(ds: Dataset, eq: dict[str, Any] | None) -> dict[str, Any]:
    return {k: coerce(v, ds.column_type(k)) for k, v in (eq or {}).items()}


# ── tiers ────────────────────────────────────────────────────────────────────────────────────────────────────
def _short(e: BaseException) -> str:
    first = (str(e).strip().splitlines() or [""])[0]       # psycopg appends "LINE 1: …" context lines
    return f"{type(e).__name__}: {' '.join(first.split())[:200]}"


class Tier(abc.ABC):
    """One read tier. Methods return conformed rows or raise TierSkip / TierDown / TableMissing."""

    name = "base"

    @abc.abstractmethod
    def fetch(self, ds: Dataset, filters: dict[str, Any], limit: int | None) -> list[dict[str, Any]]: ...

    @abc.abstractmethod
    def count(self, ds: Dataset, filters: dict[str, Any], group_by: tuple[str, ...]) -> list[dict[str, Any]]: ...

    @abc.abstractmethod
    def hot(self, hq: HotQuery) -> list[dict[str, Any]]: ...

    def configured(self) -> tuple[bool, str | None]:
        return True, None


def _count_sql(q: Sql, ds: Dataset, filters: dict[str, Any], group_by: tuple[str, ...]) -> str:
    from mdt.core.config import ident

    quote = (lambda c: f'"{ident(c)}"') if q.dialect == "postgres" else (lambda c: f"`{ident(c)}`")
    cols = ", ".join(quote(c) for c in group_by)
    conds = []
    for col, val in filters.items():
        conds.append(f"{quote(col)} IS NULL" if val is None else f"{quote(col)} = {q.p(val, ds.column_type(col))}")
    text = f"SELECT {cols + ', ' if cols else ''}COUNT(*) AS n FROM {q.t(ds.name)}"
    if conds:
        text += " WHERE " + " AND ".join(conds)
    if cols:
        text += f" GROUP BY {cols} ORDER BY {cols}"
    return text


class LakebaseTier(Tier):
    """``SELECT <contract columns> FROM <schema>.serving_<name> [WHERE col = %s …] [ORDER BY pk] [LIMIT n]``."""

    name = "lakebase"

    def __init__(self, db: Any = None) -> None:
        self._db = db

    @property
    def db(self) -> Any:
        if self._db is None:
            from mdt.core import lakebase

            return lakebase.get()
        return self._db

    def configured(self) -> tuple[bool, str | None]:
        return self.db.configured()

    def statement(self, ds: Dataset, filters: dict[str, Any], limit: int | None) -> tuple[Any, list[Any]]:
        from psycopg import sql

        from mdt.core.lakebase import ident

        cols = sql.SQL(", ").join(ident(c) for c in ds.column_names) if ds.columns else sql.SQL("*")
        parts: list[Any] = [sql.SQL("SELECT {} FROM {}").format(cols, ident(self.db.schema, ds.serving_table))]
        params: list[Any] = []
        if filters:
            conds = []
            for col, val in filters.items():
                if val is None:
                    conds.append(sql.SQL("{} IS NULL").format(ident(col)))
                else:
                    conds.append(sql.SQL("{} = %s").format(ident(col)))
                    params.append(val)
            parts.append(sql.SQL(" WHERE ") + sql.SQL(" AND ").join(conds))
        if ds.primary_key:
            parts.append(sql.SQL(" ORDER BY ") + sql.SQL(", ").join(ident(c) for c in ds.primary_key))
        if limit:
            parts.append(sql.SQL(" LIMIT {}").format(sql.Literal(int(limit))))
        return sql.Composed(parts), params

    def _run(self, what: str, statement: Any, params: Any) -> list[dict[str, Any]]:
        ok, why = self.configured()
        if not ok:
            raise TierSkip(str(why))
        try:
            return self.db.query(statement, params)
        except Unavailable as e:
            raise TierDown(e.detail) from e
        except Exception as e:  # noqa: BLE001
            state = str(getattr(e, "sqlstate", "") or "")
            # class 42 = undefined table / column, insufficient privilege (42501): this table only, not an outage
            if state.startswith("42"):
                raise TableMissing(f"{self.db.schema}.{what}: {_short(e)}") from e
            raise TierDown(f"Lakebase: {_short(e)}") from e

    def _served(self, names: Iterable[str]) -> None:
        for n in names:
            ds = contract_mod.load().get(n)
            if ds is None or not ds.serve_lakebase:
                raise TierSkip(f"{n} is not served from Lakebase")

    def fetch(self, ds: Dataset, filters: dict[str, Any], limit: int | None) -> list[dict[str, Any]]:
        self._served([ds.name])
        stmt, params = self.statement(ds, filters, limit)
        return [conform(r, ds) for r in self._run(ds.serving_table, stmt, params)]

    def count(self, ds: Dataset, filters: dict[str, Any], group_by: tuple[str, ...]) -> list[dict[str, Any]]:
        self._served([ds.name])
        q = Sql("postgres", self.db.schema)
        text = _count_sql(q, ds, filters, group_by)
        types = {c: ds.column_type(c) for c in group_by} | {"n": "BIGINT"}
        return [conform_typed(r, types) for r in self._run(ds.serving_table, text, q.params)]

    def hot(self, hq: HotQuery) -> list[dict[str, Any]]:
        if hq.lakebase_sql is None:
            raise TierSkip(f"{hq.name} is not answered from Lakebase")
        self._served(hq.lakebase_datasets)
        q = Sql("postgres", self.db.schema)
        text = hq.lakebase_sql(q)
        types = hq.types()
        return [conform_typed(r, types) for r in self._run(hq.name, text, q.params)]


class WarehouseTier(Tier):
    """``SELECT <contract columns> FROM <catalog>.<schema>.<table> [WHERE col = :p0 …] [ORDER BY pk] [LIMIT n]``."""

    name = "warehouse"

    def __init__(self, runner: Callable[..., tuple[list[tuple[str, str]], list[list[Any]]]] | None = None,
                 configured: Callable[[], tuple[bool, str | None]] | None = None) -> None:
        self._runner = runner
        self._configured = configured

    def configured(self) -> tuple[bool, str | None]:
        if self._configured is not None:
            return self._configured()
        if self._runner is not None:
            return True, None
        from mdt.core import warehouse

        return warehouse.configured()

    def statement(self, ds: Dataset, filters: dict[str, Any], limit: int | None) -> tuple[str, list[Any]]:
        from mdt.core import warehouse
        from mdt.core.config import ident

        cols = ", ".join(f"`{ident(c)}`" for c in ds.column_names) if ds.columns else "*"
        sql = f"SELECT {cols} FROM {settings.fq(ds.schema, ds.table)}"
        params: list[Any] = []
        conds = []
        for i, (col, val) in enumerate(filters.items()):
            if val is None:
                conds.append(f"`{ident(col)}` IS NULL")
            else:
                conds.append(f"`{ident(col)}` = :p{i}")
                params.append(warehouse.param(f"p{i}", val, ds.column_type(col)))
        if conds:
            sql += " WHERE " + " AND ".join(conds)
        if ds.primary_key:
            sql += " ORDER BY " + ", ".join(f"`{ident(c)}`" for c in ds.primary_key)
        if limit:
            sql += f" LIMIT {int(limit)}"
        return sql, params

    def _run(self, what: str, sql: str, params: list[Any]) -> list[dict[str, Any]]:
        from mdt.core import warehouse

        ok, why = self.configured()
        if not ok:
            raise TierSkip(str(why))
        runner = self._runner or warehouse.query
        try:
            columns, raw = runner(sql, params)
        except warehouse.WarehouseError as e:
            raise TableMissing(f"{what}: {e.detail}") from e
        except Unavailable as e:
            raise TierDown(e.detail) from e
        except Exception as e:  # noqa: BLE001
            raise TierDown(f"warehouse: {_short(e)}") from e
        names = [c[0] if isinstance(c, (tuple, list)) else str(c) for c in columns]
        return [dict(zip(names, r)) for r in raw]

    def fetch(self, ds: Dataset, filters: dict[str, Any], limit: int | None) -> list[dict[str, Any]]:
        sql, params = self.statement(ds, filters, limit)
        return [conform(r, ds) for r in self._run(ds.full_name(), sql, params)]

    def count(self, ds: Dataset, filters: dict[str, Any], group_by: tuple[str, ...]) -> list[dict[str, Any]]:
        q = Sql("databricks")
        text = _count_sql(q, ds, filters, group_by)
        types = {c: ds.column_type(c) for c in group_by} | {"n": "BIGINT"}
        return [conform_typed(r, types) for r in self._run(ds.full_name(), text, q.params)]

    def hot(self, hq: HotQuery) -> list[dict[str, Any]]:
        if hq.warehouse_python and hq.python is not None:
            def read(name: str, eq: dict[str, Any] | None) -> list[dict[str, Any]]:
                ds = contract_mod.load().get(name)
                if ds is None:
                    raise TableMissing(f"{name} is not in contract.json")
                return self.fetch(ds, _typed_eq(ds, eq), None)
            return [dict(r) for r in hq.python(read)]
        if hq.warehouse_sql is None:
            raise TierSkip(f"{hq.name} is not answered by the warehouse")
        q = Sql("databricks")
        text = hq.warehouse_sql(q)
        types = hq.types()
        return [conform_typed(r, types) for r in self._run(hq.name, text, q.params)]


class SnapshotTier(Tier):
    """The bundled ``<name>.json.gz``: rows are conformed + ordered ONCE per file version and cached; equality filters
    use a lazily built per-column index, so a filtered read of a large dataset (device_trace) stays in milliseconds."""

    name = "snapshot"
    _lock = threading.Lock()
    _rows: dict[str, tuple[Any, list[dict[str, Any]]]] = {}
    _index: dict[tuple[str, str], tuple[list[dict[str, Any]], dict[Any, list[int]]]] = {}

    @classmethod
    def clear(cls) -> None:
        with cls._lock:
            cls._rows.clear()
            cls._index.clear()

    def _all(self, ds: Dataset) -> list[dict[str, Any]]:
        try:
            key = (snapshot.version(ds.name), tuple((c.name, c.type) for c in ds.columns), ds.primary_key)
            with self._lock:
                hit = self._rows.get(ds.name)
                if hit and hit[0] == key:
                    return hit[1]
            cols, raw = snapshot.load(ds.name)
        except snapshot.SnapshotMissing as e:
            raise TableMissing(str(e)) from e
        rows = ordered(conform_rows(cols, raw, ds), ds)
        with self._lock:
            self._rows[ds.name] = (key, rows)
            for k in [k for k in self._index if k[0] == ds.name]:
                self._index.pop(k, None)
        return rows

    def _positions(self, ds: Dataset, rows: list[dict[str, Any]], col: str, value: Any) -> list[int]:
        key = (ds.name, col)
        with self._lock:
            hit = self._index.get(key)
        if hit is not None and hit[0] is rows:            # an index belongs to exactly one cached rows list
            return hit[1].get(value, [])
        idx: dict[Any, list[int]] = {}
        for i, r in enumerate(rows):
            idx.setdefault(r.get(col), []).append(i)
        with self._lock:
            self._index[key] = (rows, idx)
        return idx.get(value, [])

    def select(self, name: str, filters: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        """Shared (read-only) cached rows of a bundled dataset, equality-filtered; raises TableMissing."""
        ds = contract_mod.load().get(name)
        if ds is None:
            raise TableMissing(f"{name} is not in contract.json")
        rows = self._all(ds)
        if not filters:
            return rows
        first, *rest = list(filters.items())
        pos = self._positions(ds, rows, first[0], first[1])
        return [rows[i] for i in pos if all(rows[i].get(c) == v for c, v in rest)]

    def fetch(self, ds: Dataset, filters: dict[str, Any], limit: int | None) -> list[dict[str, Any]]:
        out = self.select(ds.name, filters)
        out = out[:limit] if limit else out
        return [dict(r) for r in out]                 # copies: the cached rows must never change

    def count(self, ds: Dataset, filters: dict[str, Any], group_by: tuple[str, ...]) -> list[dict[str, Any]]:
        acc: dict[tuple, int] = {}
        for r in self.select(ds.name, filters):
            k = tuple(r.get(c) for c in group_by)
            acc[k] = acc.get(k, 0) + 1
        out = [dict(zip(group_by, k), n=n) for k, n in acc.items()]
        return sorted(out, key=lambda r: tuple((r[c] is None, "" if r[c] is None else str(r[c])) for c in group_by))

    def hot(self, hq: HotQuery) -> list[dict[str, Any]]:
        if hq.python is None:
            raise TableMissing(f"{hq.name} has no snapshot equivalent")

        def read(name: str, eq: dict[str, Any] | None) -> list[dict[str, Any]]:
            ds = contract_mod.load().get(name)
            if ds is None:
                raise TableMissing(f"{name} is not in contract.json")
            return self.select(name, _typed_eq(ds, eq))
        return [dict(r) for r in hq.python(read)]


TIER_CLASSES: dict[str, type[Tier]] = {"lakebase": LakebaseTier, "warehouse": WarehouseTier, "snapshot": SnapshotTier}


def columns(name: str) -> list[str]:
    """Contract column names of a dataset, for statements built inside a tier call (unknown → TableMissing)."""
    ds = contract_mod.load().get(name)
    if ds is None:
        raise TableMissing(f"{name} is not in contract.json")
    return ds.column_names


# ── breakers, marks, cache ───────────────────────────────────────────────────────────────────────────────────
class Breaker:
    def __init__(self) -> None:
        self.opened_at: float | None = None
        self.reason: str | None = None
        self.last_ok_at: float | None = None
        self.last_error: str | None = None
        self.failures = 0

    def is_open(self) -> bool:
        return self.opened_at is not None and (time.time() - self.opened_at) < settings.breaker_retry_s

    def trip(self, reason: str) -> None:
        self.opened_at, self.reason, self.last_error = time.time(), reason, reason
        self.failures += 1

    def close(self) -> None:
        self.opened_at, self.reason, self.last_ok_at = None, None, time.time()


_lock = threading.RLock()
_override: list[Tier] | None = None
_default: tuple[tuple[str, ...], list[Tier]] | None = None
_breakers: dict[str, Breaker] = {}
_missing: dict[tuple[str, str], tuple[float, str]] = {}
_cache: dict[tuple, tuple[float, list[dict[str, Any]], str, list[str]]] = {}
_key_locks: dict[tuple, threading.Lock] = {}


def set_tiers(tiers: list[Tier] | None) -> None:
    """Pin the tier list (tests, demos). ``None`` restores the configured ``MDT_TIERS`` order. Resets all state."""
    global _override
    with _lock:
        _override = list(tiers) if tiers is not None else None
    reset()


def get_tiers() -> list[Tier]:
    global _default
    with _lock:
        if _override is not None:
            tiers = list(_override)
        else:
            order = tuple(settings.tiers)
            if _default is None or _default[0] != order:
                _default = (order, [TIER_CLASSES[n]() for n in order])
            tiers = list(_default[1])
    if not any(isinstance(t, SnapshotTier) for t in tiers):
        tiers.append(SnapshotTier())
    return tiers


def tier(name: str) -> Tier | None:
    return next((t for t in get_tiers() if t.name == name), None)


def breaker(name: str) -> Breaker:
    with _lock:
        return _breakers.setdefault(name, Breaker())


def reset() -> None:
    """Forget caches, marks and breakers."""
    with _lock:
        _breakers.clear()
        _missing.clear()
        _cache.clear()
        _key_locks.clear()
    snapshot.reset()
    contract_mod.reset()
    SnapshotTier.clear()


def invalidate(name: str | None = None) -> None:
    with _lock:
        for k in [k for k in _cache if name is None or k[0] == name]:
            _cache.pop(k, None)


def _key_lock(key: tuple) -> threading.Lock:
    with _lock:
        return _key_locks.setdefault(key, threading.Lock())


# ── validation ───────────────────────────────────────────────────────────────────────────────────────────────
def dataset(name: str) -> Dataset:
    ds = contract_mod.load().get(str(name or ""))
    if ds is None:
        raise NotFound(f"unknown dataset {str(name)[:80]!r} (not in contract.json)")
    return ds


def filterable(ds: Dataset) -> tuple[str, ...]:
    """Columns an equality filter may use: the declared ``filters`` plus the primary-key columns (indexed in Lakebase
    by ``load_lakebase``)."""
    return tuple(dict.fromkeys([*ds.filters, *ds.primary_key]))


def required_filters(ds: Dataset) -> tuple[str, ...]:
    declared = ds.extra.get("required_filters")
    if isinstance(declared, list) and declared:
        return tuple(str(x) for x in declared)
    return REQUIRED_FILTERS.get(ds.name, ())


def typed_filters(ds: Dataset, filters: dict[str, Any] | None, *, enforce_required: bool = False) -> dict[str, Any]:
    need = required_filters(ds)
    if enforce_required and need and not any(f in (filters or {}) for f in need):
        raise BadRequest(f"{ds.name} is too large to read whole: filter on {' or '.join(need)} "
                         f"(declared filters: {', '.join(ds.filters)})")
    allowed = filterable(ds)
    out: dict[str, Any] = {}
    for col, val in (filters or {}).items():
        if col not in allowed:
            raise BadRequest(f"{ds.name}: filtering on {str(col)[:60]!r} is not allowed "
                             f"(allowed: {', '.join(allowed) or 'none'})")
        try:
            out[col] = coerce(val, ds.column_type(col), strict=True)
        except ValueError as e:
            raise BadRequest(f"{ds.name}.{col}: {e}") from e
    return dict(sorted(out.items()))


def check_limit(limit: Any) -> int | None:
    if limit is None or limit == "":
        return None
    try:
        n = int(limit)
    except (TypeError, ValueError) as e:
        raise BadRequest("limit must be an integer") from e
    if n < 1 or n > MAX_LIMIT:
        raise BadRequest(f"limit must be between 1 and {MAX_LIMIT}")
    return n


# ── the tier walk ────────────────────────────────────────────────────────────────────────────────────────────
def _degraded_note(skipped: list[str], final: str) -> list[str]:
    if final == "snapshot":
        return [f"Synthetic snapshot ({'; '.join(skipped)})" if skipped else "Synthetic snapshot"]
    return [f"Answered by the {'SQL warehouse' if final == 'warehouse' else final} ({'; '.join(skipped)})"] \
        if skipped else []


def _walk(mark: str, call: Callable[[Tier], Any], empty: Any) -> tuple[Any, str, list[str]]:
    """Try each tier in order. ``mark`` keys the per-(tier, table/query) marks. Never raises."""
    skipped: list[str] = []
    for t in get_tiers():
        label = {"lakebase": "Lakebase", "warehouse": "warehouse"}.get(t.name, t.name)
        if t.name != "snapshot":
            br = breaker(t.name)
            if br.is_open():
                skipped.append(f"{label} unavailable: {br.reason}")
                continue
            m = _missing.get((t.name, mark))
            if m and time.time() - m[0] < settings.breaker_retry_s:
                skipped.append(f"{label}: {m[1]}")
                continue
        try:
            out = call(t)
        except TierSkip as e:
            if t.name == "warehouse":
                skipped.append(f"warehouse not used: {e}")
            continue
        except (TableMissing, NotFound) as e:
            if t.name == "snapshot":
                return empty, "snapshot", _degraded_note(skipped, "snapshot") + [str(getattr(e, "detail", e))]
            with _lock:
                _missing[(t.name, mark)] = (time.time(), str(e)[:300])
            skipped.append(f"{label}: {str(e)[:300]}")
            continue
        except TierDown as e:
            breaker(t.name).trip(str(e)[:300])
            log.warning("tier %s down: %s", t.name, e)
            skipped.append(f"{label} unavailable: {str(e)[:300]}")
            continue
        except BadRequest:
            raise
        except Exception as e:  # noqa: BLE001 - an unexpected tier bug degrades, never 500s
            log.exception("tier %s failed on %s", t.name, mark)
            if t.name == "snapshot":
                return empty, "snapshot", _degraded_note(skipped, "snapshot") + [f"{mark}: {type(e).__name__}"]
            breaker(t.name).trip(f"{type(e).__name__}: {str(e)[:200]}")
            skipped.append(f"{label} failed: {type(e).__name__}")
            continue
        if t.name != "snapshot":
            breaker(t.name).close()
            with _lock:
                _missing.pop((t.name, mark), None)
        return out, t.name, _degraded_note(skipped, t.name)
    return empty, "snapshot", _degraded_note(skipped, "snapshot") + [f"{mark}: no tier answered"]


def read_dataset(name: str, filters: dict[str, Any] | None = None, limit: int | None = None, *,
                 fresh: bool = False) -> tuple[list[dict[str, Any]], str, list[str]]:
    """One contract dataset → ``(rows, source, notes)``. Raises only :class:`NotFound` (unknown dataset) and
    :class:`BadRequest` (undeclared filter / bad value / bad limit) — tier failures never escape. ``fresh`` skips the
    cache read (the result still refreshes it)."""
    ds = dataset(name)
    typed = typed_filters(ds, filters)
    lim = check_limit(limit)
    key = (ds.name, tuple(typed.items()), lim)
    hit = None if fresh else _cache.get(key)
    if hit and time.time() - hit[0] < settings.cache_ttl_s:
        return [dict(r) for r in hit[1]], hit[2], list(hit[3])
    with _key_lock(key):
        hit = None if fresh else _cache.get(key)
        if hit and time.time() - hit[0] < settings.cache_ttl_s:
            return [dict(r) for r in hit[1]], hit[2], list(hit[3])
        rows, source, notes = _walk(ds.name, lambda t: t.fetch(ds, typed, lim), [])
        if source != "snapshot":
            with _lock:
                _cache[key] = (time.time(), rows, source, notes)
            rows = [dict(r) for r in rows]
        return rows, source, notes


def select(name: str, eq: dict[str, Any] | None = None, *,
           fresh: bool = False) -> tuple[list[dict[str, Any]], str, list[str]]:
    """Internal equality read: filterable columns are pushed down, any other column is filtered in process."""
    ds = dataset(name)
    eq = {k: v for k, v in (eq or {}).items()}
    allowed = filterable(ds)
    push = {k: v for k, v in eq.items() if k in allowed}
    rest = {k: coerce(v, ds.column_type(k)) for k, v in eq.items() if k not in allowed}
    rows, source, notes = read_dataset(name, push, fresh=fresh)
    if rest:
        rows = [r for r in rows if all(r.get(k) == v for k, v in rest.items())]
    return rows, source, notes


def count_by(name: str, group_by: Iterable[str] = (), eq: dict[str, Any] | None = None) -> tuple[
        list[dict[str, Any]], str, list[str]]:
    """``COUNT(*)`` of a dataset per group (``n``), filtered by equality on any contract column. Cached."""
    ds = dataset(name)
    cols = set(ds.column_names)
    gb = tuple(group_by)
    bad = [c for c in [*gb, *(eq or {})] if c not in cols]
    if bad:
        raise BadRequest(f"{ds.name}: unknown column(s) {', '.join(bad)}")
    typed = {k: coerce(v, ds.column_type(k)) for k, v in sorted((eq or {}).items())}
    key = (f"count:{ds.name}", gb, tuple(typed.items()))
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < settings.cache_ttl_s:
        return [dict(r) for r in hit[1]], hit[2], list(hit[3])
    rows, source, notes = _walk(ds.name, lambda t: t.count(ds, typed, gb), [])
    if source != "snapshot":
        with _lock:
            _cache[key] = (time.time(), rows, source, notes)
    return [dict(r) for r in rows], source, notes


def run_hot(hq: HotQuery) -> tuple[list[dict[str, Any]], str, list[str], float]:
    """A hot-path statement through the tiers → ``(rows, source, notes, ms)`` (``ms`` = wall time of the answering
    tier's statement). Never raises for tier failures."""
    timing: dict[str, float] = {}

    def call(t: Tier) -> list[dict[str, Any]]:
        t0 = time.perf_counter()
        out = t.hot(hq)
        timing["ms"] = (time.perf_counter() - t0) * 1000.0
        return out
    hq.notes = []
    rows, source, notes = _walk(f"hot:{hq.name}", call, [])
    from mdt.core.envelope import unique_notes

    return rows, source, unique_notes([*notes, *hq.notes]), round(timing.get("ms", 0.0), 2)


def compose(*names: str, filters: dict[str, Any] | None = None,
            limit: int | None = None) -> dict[str, Any]:
    """Several datasets for one page → ``{"data": {name: rows}, "source": worst tier, "notes": [...]}``.

    Each filter applies to the datasets that can filter on it; a filter no dataset accepts is a 400."""
    from mdt.core.envelope import unique_notes, worst_source

    filters = {k: v for k, v in (filters or {}).items() if v is not None and v != ""}
    sets = [dataset(n) for n in names]
    for col in filters:
        if not any(col in filterable(ds) for ds in sets):
            raise BadRequest(f"filter {str(col)[:60]!r} is not declared by any of: {', '.join(names)}")
    data: dict[str, list[dict[str, Any]]] = {}
    sources: list[str] = []
    notes: list[str] = []
    for ds in sets:
        own = {k: v for k, v in filters.items() if k in filterable(ds)}
        rows, src, n = read_dataset(ds.name, own, limit)
        data[ds.name] = rows
        sources.append(src)
        notes.extend(f"{ds.name}: {x}" if len(sets) > 1 else x for x in n)
    return {"data": data, "source": worst_source(sources), "notes": unique_notes(notes)}


def as_of(source: str) -> str | None:
    """The snapshot's ``as_of`` (contract) for snapshot reads; None (= now) for live tiers."""
    return contract_mod.load().as_of if source == "snapshot" else None


def live_source() -> str:
    """Best tier currently believed usable (configured, breaker closed) — the pill for non-dataset responses."""
    for t in get_tiers():
        if t.name == "snapshot":
            return "snapshot"
        try:
            ok, _ = t.configured()
        except Exception:  # noqa: BLE001
            ok = False
        if ok and not breaker(t.name).is_open() and breaker(t.name).last_ok_at is not None:
            return t.name
    return "snapshot"


def status() -> dict[str, Any]:
    """Per-tier state for /api/health (no I/O)."""
    out: dict[str, Any] = {}
    now = time.time()
    for t in get_tiers():
        if t.name == "snapshot":
            names = snapshot.bundled_names()
            out["snapshot"] = {"ok": bool(names), "tables": len(names),
                               "reason": None if names else "no bundled snapshot files"}
            continue
        try:
            ok, why = t.configured()
        except Exception as e:  # noqa: BLE001
            ok, why = False, f"{type(e).__name__}"
        br = breaker(t.name)
        missing = {ds: r for (tn, ds), (ts, r) in list(_missing.items())
                   if tn == t.name and now - ts < settings.breaker_retry_s}
        if not ok:
            out[t.name] = {"ok": False, "reason": why, "configured": False}
        elif br.is_open():
            out[t.name] = {"ok": False, "reason": br.reason, "configured": True, "circuit": "open"}
        else:
            out[t.name] = {"ok": br.last_ok_at is not None, "configured": True, "circuit": "closed",
                           "reason": None if br.last_ok_at else (br.last_error or "not probed yet")}
        out[t.name]["missing_tables"] = missing
        out[t.name]["last_ok_s_ago"] = round(now - br.last_ok_at, 1) if br.last_ok_at else None
    return out


def record_probe(name: str, ok: bool, reason: str | None) -> None:
    """Feed a health probe result into the tier's breaker."""
    br = breaker(name)
    if ok:
        br.close()
    elif reason:
        br.trip(reason)


def all_names(layers: Iterable[str] | None = None) -> list[str]:
    c = contract_mod.load()
    return [n for n, d in c.datasets.items() if layers is None or d.layer in set(layers)]
