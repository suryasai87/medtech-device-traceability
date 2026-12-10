"""Lakebase (autoscale Postgres) connection pool — workspace-portable, OAuth only.

- Password = a short-lived OAuth database credential minted through the SDK
  (``w.postgres.generate_database_credential(endpoint=…)``), refreshed 5 min before it expires. The pool resolves
  ``kwargs`` per new connection (psycopg_pool ≥ 3.3), so a fresh connection always gets a valid token; pooled
  connections are retired after ``max_lifetime = 3000 s`` so none outlives the ~1 h credential.
- Host = ``MDT_LAKEBASE_HOST`` / ``PGHOST`` if pinned, else resolved at runtime from the endpoint
  (``GET /api/2.0/postgres/<endpoint>`` → ``status.hosts.host``). Never hard-coded.
- User = ``PGUSER`` → ``DATABRICKS_CLIENT_ID`` (the app service principal on Apps) → the current workspace user.
- Every failure surfaces as :class:`LakebaseUnavailable`; nothing here runs at import time, so the app starts when
  Lakebase is down.
"""
from __future__ import annotations

import logging
import os
import threading
import time
from contextlib import contextmanager
from typing import Any, Iterator

from mdt.core.config import settings
from mdt.core.errors import Unavailable

log = logging.getLogger("mdt.lakebase")

REFRESH_CUSHION_S = 300
DEFAULT_TTL_S = 3300
MAX_LIFETIME_S = 3000
CONNECT_TIMEOUT_S = 10


class LakebaseUnavailable(Unavailable):
    code = "lakebase_unavailable"


def ident(*parts: str) -> Any:
    """A composed identifier with ``%`` escaped as ``%%``: psycopg parses placeholders in the whole query text,
    identifiers included, so a ``%`` in a name would otherwise be read as a parameter."""
    from psycopg import sql

    return sql.Identifier(*(p.replace("%", "%%") for p in parts))


def _expiry_seconds(expire_time: Any) -> float:
    """SDK ``Timestamp`` (protobuf), datetime or ISO string → epoch seconds; unknown → now + 55 min."""
    try:
        if expire_time is None:
            raise ValueError("no expiry")
        if hasattr(expire_time, "seconds"):
            return float(expire_time.seconds)
        if hasattr(expire_time, "timestamp"):
            return float(expire_time.timestamp())
        import datetime as dt

        return dt.datetime.fromisoformat(str(expire_time).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError, AttributeError):
        return time.time() + DEFAULT_TTL_S


class Lakebase:
    def __init__(self, endpoint: str | None = None, database: str | None = None, schema: str | None = None,
                 application_name: str | None = None, pool_max: int | None = None) -> None:
        self._endpoint = endpoint
        self._database = database
        self._schema = schema
        self._app_name = application_name
        self._pool_max = pool_max
        self._lock = threading.Lock()
        self._pool: Any = None
        self._token: str | None = None
        self._token_exp = 0.0
        self._host: str | None = None
        self._user: str | None = None

    # ── configuration ────────────────────────────────────────────────────────────────────────────────────────
    @property
    def endpoint(self) -> str | None:
        return self._endpoint or settings.lakebase_endpoint

    @property
    def database(self) -> str:
        return self._database or settings.lakebase_database

    @property
    def schema(self) -> str:
        return self._schema or settings.lakebase_schema

    def configured(self) -> tuple[bool, str | None]:
        if settings.offline:
            return False, "offline mode (MDT_OFFLINE=1)"
        if not self.endpoint:
            return False, "MDT_LAKEBASE_ENDPOINT not set"
        return True, None

    # ── credentials ──────────────────────────────────────────────────────────────────────────────────────────
    def _w(self) -> Any:
        from mdt.core import workspace

        return workspace.client()

    def host(self) -> str:
        if self._host is None:
            pinned = settings.lakebase_host
            if pinned:
                self._host = pinned
            else:
                ep = self._w().postgres.get_endpoint(name=self.endpoint)
                hosts = getattr(getattr(ep, "status", None), "hosts", None)
                h = getattr(hosts, "host", None)
                if not h:
                    raise LakebaseUnavailable(f"endpoint {self.endpoint} reports no host (is it running?)")
                self._host = str(h)
        return self._host

    def user(self) -> str:
        if self._user is None:
            for var in ("PGUSER", "DATABRICKS_CLIENT_ID"):
                v = (os.environ.get(var) or "").strip()
                if v:
                    self._user = v
                    break
            else:
                self._user = str(self._w().current_user.me().user_name)
        return self._user

    def token(self) -> str:
        with self._lock:
            if self._token is None or time.time() > self._token_exp - REFRESH_CUSHION_S:
                cred = self._w().postgres.generate_database_credential(endpoint=self.endpoint)
                if not getattr(cred, "token", None):
                    raise LakebaseUnavailable("Lakebase credential API returned no token")
                self._token = str(cred.token)
                self._token_exp = _expiry_seconds(getattr(cred, "expire_time", None))
            return self._token

    def _kwargs(self) -> dict[str, Any]:
        return {"password": self.token()}

    def conninfo(self) -> str:
        return (f"host={self.host()} port=5432 dbname={self.database} user={self.user()} sslmode=require "
                f"connect_timeout={CONNECT_TIMEOUT_S} application_name={self._app_name or settings.app_name}")

    # ── pool ─────────────────────────────────────────────────────────────────────────────────────────────────
    def _ensure_pool(self) -> Any:
        ok, why = self.configured()
        if not ok:
            raise LakebaseUnavailable(f"Lakebase unavailable: {why}")
        if self._pool is not None:
            return self._pool
        try:
            from psycopg_pool import ConnectionPool

            pool = ConnectionPool(
                self.conninfo(), kwargs=self._kwargs, min_size=0, max_size=self._pool_max or settings.lakebase_pool_max,
                max_lifetime=MAX_LIFETIME_S, max_idle=300, timeout=15, reconnect_timeout=30,
                # an endpoint that scaled to zero drops idle connections: test each one before handing it out
                check=ConnectionPool.check_connection, open=False, name="mdt-lakebase")
            pool.open(wait=False)
            self._pool = pool
            return pool
        except LakebaseUnavailable:
            raise
        except Exception as e:  # noqa: BLE001
            raise LakebaseUnavailable(f"Lakebase pool failed: {type(e).__name__}: {str(e)[:200]}") from e

    @contextmanager
    def connection(self) -> Iterator[Any]:
        try:
            pool = self._ensure_pool()
            cm = pool.connection()
            conn = cm.__enter__()
        except LakebaseUnavailable:
            raise
        except Exception as e:  # noqa: BLE001 - connect / auth / pool timeout
            raise LakebaseUnavailable(f"Lakebase connection failed: {type(e).__name__}: {str(e)[:200]}") from e
        exc_info: tuple[Any, Any, Any] = (None, None, None)
        try:
            yield conn
        except BaseException as e:
            exc_info = (type(e), e, e.__traceback__)
            raise
        finally:
            cm.__exit__(*exc_info)

    def query(self, statement: Any, params: Any = None) -> list[dict[str, Any]]:
        with self.connection() as conn, conn.cursor() as cur:
            cur.execute(statement, params)
            if cur.description is None:
                return []
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]

    def probe(self) -> tuple[bool, str | None]:
        """``SELECT 1`` — (ok, reason). Never raises."""
        try:
            self.query("SELECT 1 AS ok")
            return True, None
        except Unavailable as e:
            return False, e.detail
        except Exception as e:  # noqa: BLE001
            return False, f"{type(e).__name__}: {str(e)[:200]}"

    def close(self) -> None:
        with self._lock:
            pool, self._pool = self._pool, None
        if pool is not None:
            try:
                pool.close()
            except Exception:  # noqa: BLE001
                pass


_lb: Lakebase | None = None
_lb_lock = threading.Lock()


def get() -> Lakebase:
    global _lb
    with _lb_lock:
        if _lb is None:
            _lb = Lakebase()
        return _lb


def close() -> None:
    global _lb
    with _lb_lock:
        lb, _lb = _lb, None
    if lb is not None:
        lb.close()
