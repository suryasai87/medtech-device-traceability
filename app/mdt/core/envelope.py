"""The read envelope ``{data, source, as_of, notes}`` (CONTRACT §6) and JSON-safe conversion.

``source`` ∈ ``lakebase | warehouse | snapshot``. Every read endpoint answers through :func:`respond`; the response
class :class:`SafeJSONResponse` runs :func:`clean` so a stray value (NaN, a Decimal, a date, a numpy scalar coming
from a driver) can never turn a read into a 500 — Starlette's default encoder rejects NaN. ``clean`` does not import
numpy or pandas (they are not app dependencies); array-likes are handled by duck typing (``.item()``/``.tolist()``).
"""
from __future__ import annotations

import datetime as dt
import decimal
import enum
import json
import math
import uuid
from typing import Any, Iterable

from fastapi.responses import JSONResponse

SOURCES = ("lakebase", "warehouse", "snapshot")
_RANK = {"lakebase": 0, "warehouse": 1, "snapshot": 2}


def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _float(f: float) -> float | None:
    return f if math.isfinite(f) else None


def clean(v: Any) -> Any:
    """Recursively convert to plain JSON types (NaN/inf → None, Decimal → float, dates → ISO strings)."""
    if v is None or isinstance(v, (str, bool)):
        return v
    if isinstance(v, int):
        return v
    if isinstance(v, float):
        return _float(v)
    if isinstance(v, dict):
        return {str(k): clean(x) for k, x in v.items()}
    if isinstance(v, (list, tuple, set, frozenset)):
        return [clean(x) for x in v]
    if isinstance(v, dt.datetime):
        if v.tzinfo is None:
            return v.isoformat()
        return v.astimezone(dt.timezone.utc).isoformat().replace("+00:00", "Z")
    if isinstance(v, (dt.date, dt.time)):
        return v.isoformat()
    if isinstance(v, dt.timedelta):
        return v.total_seconds()
    if isinstance(v, decimal.Decimal):
        return _float(float(v)) if v.is_finite() else None
    if isinstance(v, uuid.UUID):
        return str(v)
    if isinstance(v, (bytes, bytearray, memoryview)):
        return bytes(v).decode("utf-8", errors="replace")
    # numpy-like scalars / arrays without importing numpy
    if hasattr(v, "tolist") and callable(v.tolist) and type(v).__module__.startswith("numpy"):
        return clean(v.tolist())
    if hasattr(v, "item") and callable(v.item) and type(v).__module__.startswith("numpy"):
        return clean(v.item())
    if hasattr(v, "as_dict") and callable(v.as_dict):
        return clean(v.as_dict())
    if hasattr(v, "__dataclass_fields__"):
        import dataclasses

        return clean(dataclasses.asdict(v))
    if isinstance(v, enum.Enum):
        return clean(v.value)
    return str(v)


def worst_source(sources: Iterable[str | None], default: str = "snapshot") -> str:
    """The most degraded tier among the inputs (snapshot beats warehouse beats lakebase)."""
    worst: str | None = None
    for s in sources:
        if not s:
            continue
        if worst is None or _RANK.get(s, 2) > _RANK.get(worst, 2):
            worst = s
    return worst or default


def unique_notes(notes: Iterable[Any] | None) -> list[str]:
    out: list[str] = []
    for n in notes or []:
        s = str(n) if n is not None else ""
        if s and s not in out:
            out.append(s)
    return out


def envelope(data: Any, source: str, notes: Iterable[Any] | None = None, as_of: str | None = None) -> dict[str, Any]:
    return {"data": clean(data), "source": source if source in SOURCES else "snapshot", "as_of": as_of or now_iso(),
            "notes": unique_notes(notes)}


class SafeJSONResponse(JSONResponse):
    def render(self, content: Any) -> bytes:
        return json.dumps(clean(content), ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")


def respond(data: Any, source: str, notes: Iterable[Any] | None = None, as_of: str | None = None,
            status_code: int = 200) -> SafeJSONResponse:
    return SafeJSONResponse(envelope(data, source, notes, as_of), status_code=status_code)
