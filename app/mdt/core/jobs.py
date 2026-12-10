"""The bundle's jobs (CONTRACT §9) as the app service principal: trigger runs and report the latest ones.

Error classification (the SDK's ``PermissionDenied`` is an ``OSError`` subclass, so auth is checked FIRST — a 403 is a
missing grant, not an outage):

* job id not configured (``MDT_*_JOB_ID``) → 503 ``job_not_configured``
* 401 / 403 from the Jobs API → 403 ``job_permission`` (the app SP lacks ``CAN_MANAGE_RUN``; redeploy the bundle)
* 404 → 503 ``job_not_found`` (the bundle was destroyed or another workspace's id is configured)
* anything else (network, 5xx) → 503 ``job_run_failed``

Run listings are cached 10 s and never raise (``(value, note)``).
"""
from __future__ import annotations

import datetime as dt
import threading
import time
from typing import Any

from mdt.core.config import settings
from mdt.core.errors import Forbidden, Unavailable

LABELS = {"setup": "Setup", "stream_cycle": "Stream cycle (+6 h telemetry)", "ml_retrain": "ML retrain",
          "gdpr_erasure": "GDPR erasure"}
ENV = {"setup": "MDT_SETUP_JOB_ID", "stream_cycle": "MDT_STREAM_JOB_ID", "ml_retrain": "MDT_RETRAIN_JOB_ID",
       "gdpr_erasure": "MDT_GDPR_JOB_ID"}
CACHE_TTL_S = 10.0
_cache: dict[Any, tuple[float, Any, str | None]] = {}
_lock = threading.Lock()


def job_id(key: str) -> str | None:
    return settings.jobs().get(key)


def _url(path: str) -> str | None:
    from mdt.core import workspace

    try:
        h = workspace.host()
    except Exception:  # noqa: BLE001
        h = None
    return f"{h}{path}" if h else None


def _enum(v: Any) -> str | None:
    v = getattr(v, "value", v)
    return str(v) if v not in (None, "") else None


def _ms(v: Any) -> str | None:
    try:
        return dt.datetime.fromtimestamp(int(v) / 1000, tz=dt.timezone.utc).isoformat().replace("+00:00", "Z") \
            if v else None
    except (TypeError, ValueError, OverflowError):
        return None


def classify(e: BaseException, what: str) -> Exception:
    from mdt.core import workspace

    if isinstance(e, (Forbidden, Unavailable)):
        return e
    if workspace.is_auth_error(e):
        return Forbidden(f"The app's service principal may not {what} ({type(e).__name__}) — the bundle grants "
                         "CAN_MANAGE_RUN to the app; redeploy it", code="job_permission")
    if workspace.is_not_found(e):
        return Unavailable(f"Cannot {what}: the job does not exist ({type(e).__name__}) — redeploy the bundle",
                           code="job_not_found")
    return Unavailable(f"Cannot {what}: {type(e).__name__}: {' '.join(str(e).split())[:200]}", code="job_run_failed")


def run_now(key: str, params: dict[str, str] | None) -> dict[str, Any]:
    """Trigger ``key``'s job → ``{job, job_id, run_id, run_page_url}``. Raises 503 / 403 (see module doc)."""
    from mdt.core import workspace

    jid = job_id(key)
    if not jid:
        raise Unavailable(f"The {LABELS.get(key, key)} job is not configured ({ENV.get(key, key)}) — "
                          "deploy the bundle", code="job_not_configured")
    try:
        jid_int = int(jid)
    except ValueError as e:
        raise Unavailable(f"job id {jid!r} is not numeric", code="job_not_configured") from e
    what = f"run the {LABELS.get(key, key)} job"
    try:
        w = workspace.client()
        wait = w.jobs.run_now(job_id=jid_int, job_parameters=params or None)
    except Exception as e:  # noqa: BLE001 - classified below
        raise classify(e, what) from e
    resp = getattr(wait, "response", None)
    run_id = getattr(resp, "run_id", None)
    if run_id is None:
        try:
            run_id = wait.bind().get("run_id")
        except Exception:  # noqa: BLE001
            run_id = None
    if run_id is None:
        raise Unavailable(f"Cannot {what}: the Jobs API returned no run id", code="job_run_failed")
    with _lock:
        _cache.pop(("runs", key), None)
    return {"job": key, "job_id": jid_int, "run_id": int(run_id),
            "run_page_url": _url(f"/jobs/{jid_int}/runs/{int(run_id)}")}


def _run_view(r: Any, jid: int) -> dict[str, Any]:
    state = getattr(r, "state", None) or getattr(r, "status", None)
    life = _enum(getattr(state, "life_cycle_state", None))
    result = _enum(getattr(state, "result_state", None))
    status = getattr(r, "status", None)
    run_id = getattr(r, "run_id", None)
    return {"run_id": run_id, "state": _enum(getattr(status, "state", None)) or life, "life_cycle_state": life,
            "result_state": result, "state_message": getattr(state, "state_message", None) or None,
            "started_at": _ms(getattr(r, "start_time", None)), "ended_at": _ms(getattr(r, "end_time", None)),
            "duration_s": round(int(getattr(r, "run_duration", 0) or 0) / 1000, 1) or None,
            "trigger": _enum(getattr(r, "trigger", None)),
            "url": getattr(r, "run_page_url", None) or _url(f"/jobs/{jid}/runs/{run_id}")}


def runs(key: str, limit: int = 5) -> tuple[list[dict[str, Any]], str | None]:
    """Latest runs of one job (newest first) → ``(runs, note)``. Never raises."""
    from mdt.core import workspace

    jid = job_id(key)
    if not jid:
        return [], f"{LABELS.get(key, key)} job not configured ({ENV.get(key, key)})"
    ck = ("runs", key)
    with _lock:
        hit = _cache.get(ck)
        if hit and time.time() - hit[0] < CACHE_TTL_S:
            return list(hit[1]), hit[2]
    try:
        jid_int = int(jid)
        it = workspace.client().jobs.list_runs(job_id=jid_int, limit=limit, expand_tasks=False)
        out = []
        for r in it:
            out.append(_run_view(r, jid_int))
            if len(out) >= limit:
                break
        note = None
    except Exception as e:  # noqa: BLE001 - listing never fails a read
        err = classify(e, f"list runs of the {LABELS.get(key, key)} job")
        out, note = [], getattr(err, "detail", str(err))
    with _lock:
        _cache[ck] = (time.time(), out, note)
    return list(out), note


def latest_run(key: str) -> tuple[dict[str, Any] | None, str | None]:
    rows, note = runs(key, limit=1)
    return (rows[0] if rows else None), note


def get_run(run_id: Any) -> tuple[dict[str, Any] | None, str | None]:
    """One run (GDPR request status) → ``(run, note)``. Never raises."""
    from mdt.core import workspace

    ck = ("run", str(run_id))
    with _lock:
        hit = _cache.get(ck)
        if hit and time.time() - hit[0] < CACHE_TTL_S:
            return hit[1], hit[2]
    try:
        r = workspace.client().jobs.get_run(run_id=int(run_id))
        val, note = _run_view(r, int(getattr(r, "job_id", 0) or 0)), None
    except Exception as e:  # noqa: BLE001
        err = classify(e, f"read run {run_id}")
        val, note = None, getattr(err, "detail", str(err))
    with _lock:
        _cache[ck] = (time.time(), val, note)
    return val, note


def overview() -> tuple[list[dict[str, Any]], list[str]]:
    """Admin › job runs: the 4 bundle jobs with their latest 5 runs."""
    out, notes = [], []
    for key, label in LABELS.items():
        jid = job_id(key)
        rs, note = runs(key, limit=5)
        if note:
            notes.append(note)
        out.append({"job": key, "label": label, "job_id": jid, "name": f"{settings.app_name}-{key.replace('_', '-')}",
                    "url": _url(f"/jobs/{jid}") if jid else None, "runs": rs, "note": note})
    return out, notes


def reset() -> None:
    with _lock:
        _cache.clear()
