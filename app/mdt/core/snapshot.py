"""The bundled gold snapshot (``app/mdt/data/snapshot/<name>.json.gz``, CONTRACT §5) — the last read tier.

File format: ``{"columns": [...], "rows": [[...], ...]}`` with row arrays in column order (columns may be plain names
or ``{"name": …}`` objects); ``_manifest.json`` lists ``{name, rows, sha256}``. Parsed files are cached by mtime.
"""
from __future__ import annotations

import gzip
import json
import logging
import threading
from pathlib import Path
from typing import Any

from mdt.core.config import settings

log = logging.getLogger("mdt.snapshot")

_lock = threading.Lock()
_cache: dict[str, tuple[float, list[str], list[list[Any]]]] = {}


class SnapshotMissing(Exception):
    """The dataset is not bundled (or the file is unreadable)."""


def directory() -> Path:
    return settings.data_dir / "snapshot"


def file_for(name: str) -> Path:
    return directory() / f"{name}.json.gz"


def load(name: str) -> tuple[list[str], list[list[Any]]]:
    """``(column names, rows)`` of one bundled dataset. Raises :class:`SnapshotMissing`."""
    p = file_for(name)
    try:
        mtime = p.stat().st_mtime
    except OSError as e:
        raise SnapshotMissing(f"{name} is not in the bundled snapshot") from e
    with _lock:
        hit = _cache.get(name)
        if hit and hit[0] == mtime:
            return hit[1], hit[2]
    try:
        with gzip.open(p, "rt", encoding="utf-8") as fh:
            doc = json.load(fh)
        cols = [c if isinstance(c, str) else str((c or {}).get("name")) for c in doc.get("columns") or []]
        rows = [list(r) for r in doc.get("rows") or [] if isinstance(r, (list, tuple))]
    except (OSError, ValueError, AttributeError, TypeError) as e:
        raise SnapshotMissing(f"{name} snapshot unreadable: {type(e).__name__}") from e
    with _lock:
        _cache[name] = (mtime, cols, rows)
    return cols, rows


def version(name: str) -> tuple[str, int, int]:
    """Identity of the bundled file (path, mtime_ns, size) — a cache key that survives process-wide resets."""
    p = file_for(name)
    try:
        st = p.stat()
    except OSError as e:
        raise SnapshotMissing(f"{name} is not in the bundled snapshot") from e
    return str(p), st.st_mtime_ns, st.st_size


def manifest() -> dict[str, dict[str, Any]]:
    """``{name: {rows, sha256}}`` from ``_manifest.json`` (empty when absent). Accepts a list or ``{datasets|tables: …}``."""
    p = directory() / "_manifest.json"
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    items: Any = doc
    if isinstance(doc, dict):
        items = doc.get("datasets") or doc.get("tables") or doc.get("files") or []
        if isinstance(items, dict):
            return {str(k): (v if isinstance(v, dict) else {"rows": v}) for k, v in items.items()}
    out: dict[str, dict[str, Any]] = {}
    for it in items if isinstance(items, list) else []:
        if isinstance(it, dict) and it.get("name"):
            out[str(it["name"])] = it
    return out


def bundled_names() -> list[str]:
    try:
        return sorted(p.name[: -len(".json.gz")] for p in directory().glob("*.json.gz"))
    except OSError:
        return []


def row_count(name: str) -> int | None:
    m = manifest().get(name)
    if m and isinstance(m.get("rows"), int):
        return int(m["rows"])
    try:
        return len(load(name)[1])
    except SnapshotMissing:
        return None


def reset() -> None:
    with _lock:
        _cache.clear()
