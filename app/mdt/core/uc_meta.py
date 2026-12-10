"""Live Unity Catalog metadata for the data-model page (through the SQL warehouse, as the app service principal).

``tables()`` → ``{"<schema>.<table>": {comment, last_altered, table_type, columns: {name: comment},
column_list: [{name, type, comment}]}}`` from ``<catalog>.information_schema`` for the bronze / silver / gold / gov
schemas; cached 300 s, returns ``(value, reason)`` —
the reason is set (and the value empty) when the warehouse cannot answer. Row counts come from the gold
``table_inventory`` (written by ``verify``), not from ad-hoc ``COUNT(*)``. Never raises. Identifiers come from
configuration / the contract only.
"""
from __future__ import annotations

import threading
import time
from typing import Any

from mdt.core.config import LAYER_SCHEMAS, ident, settings

_lock = threading.Lock()
_cache: dict[Any, tuple[float, Any, str | None]] = {}


def _cached(key: Any, fn: Any) -> tuple[Any, str | None]:
    with _lock:
        hit = _cache.get(key)
        if hit:
            ttl = settings.cache_ttl_s if hit[2] is None else settings.breaker_retry_s
            if time.time() - hit[0] < ttl:
                return hit[1], hit[2]
    try:
        val, why = fn()
    except Exception as e:  # noqa: BLE001
        val, why = {}, f"{type(e).__name__}: {str(e)[:200]}"
    with _lock:
        _cache[key] = (time.time(), val, why)
    return val, why


def _schemas_in() -> str:
    return ", ".join(f"'{ident(settings.layer_schema(lay))}'" for lay in LAYER_SCHEMAS)


def tables() -> tuple[dict[str, dict[str, Any]], str | None]:
    def fetch() -> tuple[dict[str, dict[str, Any]], str | None]:
        from mdt.core import warehouse

        ok, why = warehouse.configured()
        if not ok:
            return {}, str(why)
        cat = ident(settings.catalog)
        try:
            _, trows = warehouse.query(
                f"SELECT table_schema, table_name, comment, CAST(last_altered AS STRING) AS last_altered, table_type "
                f"FROM `{cat}`.information_schema.tables WHERE table_schema IN ({_schemas_in()})", timeout_s=40)
            _, crows = warehouse.query(
                f"SELECT table_schema, table_name, column_name, comment, data_type FROM `{cat}`.information_schema.columns "
                f"WHERE table_schema IN ({_schemas_in()}) ORDER BY table_schema, table_name, ordinal_position",
                timeout_s=40)
        except warehouse.WarehouseError as e:
            return {}, e.detail
        except warehouse.WarehouseUnavailable as e:
            return {}, e.detail
        out: dict[str, dict[str, Any]] = {}
        for s, t, comment, altered, ttype in trows:
            out[f"{s}.{t}"] = {"comment": comment or "", "last_altered": altered, "table_type": ttype,
                               "columns": {}, "column_list": []}
        for s, t, col, comment, dtype in crows:
            tid = f"{s}.{t}"
            if tid not in out:
                continue
            if comment:
                out[tid]["columns"][str(col)] = comment
            out[tid]["column_list"].append({"name": str(col), "type": str(dtype or "").upper(),
                                            "comment": comment or ""})
        return out, None
    return _cached("tables", fetch)


def reset() -> None:
    with _lock:
        _cache.clear()
