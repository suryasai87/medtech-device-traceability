"""Databricks SQL warehouse client (Statement Execution API through the Databricks SDK).

``query(sql, params) -> (columns, rows)``: ``columns`` = ``[(name, type_name)]``; ``rows`` are the raw JSON_ARRAY
values — **strings** (or None) for every column, exactly as the API returns them. Typing happens in
``mdt.core.tiers`` against the contract column types. ``wait_timeout`` must be 5–50 s (the API rejects 60 s): we
ask for 30 s and keep polling a ``CONTINUE``d statement until ``timeout_s``, then cancel it. INLINE results larger
than one chunk are fetched chunk by chunk.

Errors: ``WarehouseUnavailable`` — the warehouse is unusable (not configured, offline, auth, network, timeout) — and
``WarehouseError`` — the statement ran and FAILED (``TABLE_OR_VIEW_NOT_FOUND``, a missing column, no privilege): the
warehouse is fine, only that statement / table is not.
"""
from __future__ import annotations

import logging
import time
from typing import Any

from mdt.core.config import settings
from mdt.core.errors import Unavailable

log = logging.getLogger("mdt.warehouse")

WAIT_TIMEOUT = "30s"           # 5–50 s allowed by the Statement Execution API
POLL_INTERVAL_S = 0.8
DEFAULT_TIMEOUT_S = 50.0
ROW_LIMIT = 100_000


class WarehouseUnavailable(Unavailable):
    code = "warehouse_unavailable"


class WarehouseError(Unavailable):
    code = "warehouse_statement_failed"


class WarehouseAuthError(WarehouseUnavailable):
    """The caller's credentials were rejected (HTTP 401 / 403) — e.g. a user token without the sql scope."""
    code = "warehouse_not_authorized"


def _enum(x: Any) -> str:
    return str(getattr(x, "value", x) or "")


def _short(e: BaseException) -> str:
    return f"{type(e).__name__}: {' '.join(str(e).split())[:240]}"


def configured() -> tuple[bool, str | None]:
    if settings.offline:
        return False, "offline mode (MDT_OFFLINE=1)"
    if not settings.warehouse_id:
        return False, "MDT_WAREHOUSE_ID not set"
    return True, None


def param(name: str, value: Any, spark_type: str = "STRING") -> Any:
    """A typed named parameter (``:name`` in the statement)."""
    from databricks.sdk.service.sql import StatementParameterListItem

    t = (spark_type or "STRING").upper()
    if t.startswith("DECIMAL"):
        t = "DOUBLE"
    if t not in ("STRING", "INT", "BIGINT", "DOUBLE", "FLOAT", "BOOLEAN", "DATE", "TIMESTAMP", "SMALLINT", "TINYINT"):
        t = "STRING"
    if value is None:
        return StatementParameterListItem(name=name, value=None, type=t)
    if isinstance(value, bool):
        return StatementParameterListItem(name=name, value="true" if value else "false", type="BOOLEAN")
    return StatementParameterListItem(name=name, value=str(value), type=t)


def query(sql: str, params: list[Any] | None = None, *, timeout_s: float = DEFAULT_TIMEOUT_S,
          row_limit: int | None = ROW_LIMIT, client: Any = None) -> tuple[list[tuple[str, str]], list[list[Any]]]:
    """``client`` = a per-user client for on-behalf-of-user statements (default: the app service principal)."""
    ok, why = configured()
    if not ok:
        raise WarehouseUnavailable(f"warehouse unavailable: {why}")
    try:
        from databricks.sdk.service.sql import Disposition, ExecuteStatementRequestOnWaitTimeout, Format

        from mdt.core import workspace

        api = (client or workspace.client()).statement_execution
        kwargs: dict[str, Any] = {
            "warehouse_id": settings.warehouse_id, "statement": sql, "wait_timeout": WAIT_TIMEOUT,
            "on_wait_timeout": ExecuteStatementRequestOnWaitTimeout.CONTINUE, "format": Format.JSON_ARRAY,
            "disposition": Disposition.INLINE,
        }
        if row_limit:
            kwargs["row_limit"] = int(row_limit)
        if params:
            kwargs["parameters"] = list(params)
        resp = api.execute_statement(**kwargs)
        deadline = time.monotonic() + max(timeout_s, 5.0)
        while _enum(getattr(resp.status, "state", "")) in ("PENDING", "RUNNING"):
            if time.monotonic() > deadline:
                try:
                    api.cancel_execution(resp.statement_id)
                except Exception:  # noqa: BLE001 - best effort
                    pass
                raise WarehouseUnavailable(f"statement timed out after {timeout_s:g} s (cancelled)")
            time.sleep(POLL_INTERVAL_S)
            resp = api.get_statement(resp.statement_id)
        state = _enum(getattr(resp.status, "state", ""))
        if state != "SUCCEEDED":
            err = getattr(getattr(resp.status, "error", None), "message", None) or state
            raise WarehouseError(f"statement {state}: {' '.join(str(err).split())[:300]}")
        schema = getattr(getattr(resp, "manifest", None), "schema", None)
        cols = [(c.name, _enum(getattr(c, "type_name", "")) or str(getattr(c, "type_text", "") or ""))
                for c in (getattr(schema, "columns", None) or [])]
        result = getattr(resp, "result", None)
        rows: list[list[Any]] = list((getattr(result, "data_array", None) if result else None) or [])
        chunk = getattr(result, "next_chunk_index", None) if result else None
        while chunk is not None:
            part = api.get_statement_result_chunk_n(resp.statement_id, chunk)
            rows.extend(getattr(part, "data_array", None) or [])
            chunk = getattr(part, "next_chunk_index", None)
        return cols, rows
    except (WarehouseUnavailable, WarehouseError):
        raise
    except Unavailable as e:
        raise WarehouseUnavailable(e.detail) from e
    except Exception as e:  # noqa: BLE001 - auth, network, warehouse stopped …
        from mdt.core.workspace import is_auth_error

        if is_auth_error(e):
            raise WarehouseAuthError(f"warehouse call not authorized: {type(e).__name__}") from e
        raise WarehouseUnavailable(f"warehouse call failed: {_short(e)}") from e


def probe(timeout_s: float = 30.0) -> tuple[bool, str | None]:
    """``SELECT 1`` — (ok, reason). Never raises."""
    try:
        query("SELECT 1 AS ok", timeout_s=timeout_s, row_limit=1)
        return True, None
    except Unavailable as e:
        return False, e.detail
    except Exception as e:  # noqa: BLE001
        return False, _short(e)
