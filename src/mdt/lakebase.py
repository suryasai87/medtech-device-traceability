"""Lakebase (autoscale Postgres) access for the bundle's jobs — OAuth only, nothing pinned (CONTRACT §1, §8).

Identity: the job's own identity (``WorkspaceClient().current_user.me().user_name`` — the deployer for bundle jobs,
the application id for a service principal). Password: a short-lived database credential minted with
``w.postgres.generate_database_credential(endpoint=...)`` (1 h lifetime; cached 45 min). Host: the endpoint's
``status.hosts.host``. Every session runs with ``TIME ZONE 'UTC'``.

Public API (small on purpose — DATA-CORE's ``verify`` imports it for the Lakebase parity checks):

    connect(endpoint, database, application_name=..., w=None) -> psycopg.Connection   autocommit off, UTC
    connection_kwargs(endpoint, database, application_name=..., w=None) -> dict        psycopg.connect kwargs
    pool(endpoint, database, application_name=..., w=None, min_size=1, max_size=4) -> psycopg_pool.ConnectionPool
                       (``check=ConnectionPool.check_connection``: a connection dropped by scale-to-zero is replaced)
    count_rows(conn, schema, table) -> int
    table_counts(conn, schema, prefix="serving_") -> {table: rows}
    copy_rows(cur, schema, table, columns, rows) -> rows written (COPY FROM STDIN)
    run_script(conn, sql_text, values) -> statements executed (``${name}`` template variables, one transaction)
    pq(identifier) / plit(value) / pg_type(contract_type) / serving_table(dataset_name)
    branch_of(endpoint) / role_id_for(app_name) / role_exists(cur, role) / ensure_oauth_role(w, branch, client_id, role_id)

Errors: an authentication / authorization failure raises :class:`PermissionError` (fix grants or the OAuth role —
retrying does not help); a connection that cannot be opened after the scale-to-zero wake-up retries raises
:class:`LakebaseUnavailable`.
"""
from __future__ import annotations

import datetime as _dt
import re
import socket
import subprocess
import threading
import time
from typing import Any, Callable, Iterable, Mapping, Sequence

ENDPOINT_RE = re.compile(r"^projects/[a-z][a-z0-9-]{0,62}/branches/[a-z][a-z0-9-]{0,62}/endpoints/[a-z][a-z0-9-]{0,62}$")
ROLE_ID_RE = re.compile(r"^[a-z]([a-z0-9-]{0,61}[a-z0-9])?$")
PG_IDENT_RE = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")
_TEMPLATE_VAR = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
_TOKEN_TTL_S = 45 * 60          # credentials live 60 min; refresh well before expiry
_AUTH_MARKERS = ("password authentication failed", "permission denied", "not authorized", "authentication failed",
                 "role \"", "no pg_hba.conf entry")
_TRANSIENT_MARKERS = ("timeout", "timed out", "connection refused", "could not connect", "server closed",
                      "terminating connection", "starting up", "the database system is", "temporarily unavailable",
                      "could not translate host name", "connection reset", "ssl syscall", "eof detected")


class LakebaseUnavailable(RuntimeError):
    """The Lakebase endpoint could not be reached (after the wake-up retries)."""


# ── identifiers, literals, types ─────────────────────────────────────────────────────────────────────────────
def pq(name: str) -> str:
    """Double-quoted Postgres identifier. ``%`` is refused: psycopg would read it as a parameter marker."""
    if not name or '"' in name or "%" in name or "\x00" in name or len(name) > 63:
        raise ValueError(f"invalid Postgres identifier {name!r}")
    return f'"{name}"'


def plit(value: object) -> str:
    """Postgres string literal (standard doubled quote; NUL bytes dropped)."""
    s = str(value if value is not None else "").replace("\x00", "")
    return "'" + s.replace("'", "''") + "'"


def schema_name(name: str) -> str:
    """Validate a Postgres schema name coming from task parameters (lowercase identifier)."""
    if not PG_IDENT_RE.match(name or ""):
        raise ValueError(f"invalid Lakebase schema {name!r} (lowercase letters, digits, underscore)")
    return name


_PG_TYPES = {"STRING": "text", "INT": "integer", "INTEGER": "integer", "BIGINT": "bigint", "LONG": "bigint",
             "SMALLINT": "smallint", "TINYINT": "smallint", "DOUBLE": "double precision", "FLOAT": "real",
             "BOOLEAN": "boolean", "DATE": "date", "TIMESTAMP": "timestamptz", "TIMESTAMP_NTZ": "timestamp",
             "BINARY": "bytea"}


def pg_type(contract_type: str) -> str:
    """Contract / Spark SQL type → Postgres type (dates stay ``date``, timestamps become ``timestamptz``)."""
    t = re.sub(r"\s+", "", str(contract_type or "")).upper()
    if t in _PG_TYPES:
        return _PG_TYPES[t]
    m = re.match(r"^DECIMAL\((\d+),(\d+)\)$", t)
    if m:
        return f"numeric({m.group(1)},{m.group(2)})"
    if t.startswith(("ARRAY<", "MAP<", "STRUCT<")):
        return "jsonb"
    raise ValueError(f"no Postgres type for contract type {contract_type!r}")


def serving_table(dataset_name: str) -> str:
    return f"serving_{dataset_name}"


def render_sql(template: str, values: Mapping[str, str]) -> str:
    """Replace ``${name}`` template variables; an unknown one is an error (never left in executed SQL)."""
    unknown = sorted({m.group(1) for m in _TEMPLATE_VAR.finditer(template)} - set(values))
    if unknown:
        raise ValueError(f"unknown template variables in SQL: {', '.join(unknown)}")
    return _TEMPLATE_VAR.sub(lambda m: str(values[m.group(1)]), template)


def split_sql(text: str) -> list[str]:
    """Split a SQL script on ``;`` outside quotes, ``$$`` bodies and ``--`` comments; drop comment-only parts."""
    out: list[str] = []
    buf: list[str] = []
    i, n = 0, len(text)
    in_dollar = in_quote = in_comment = False
    quote = ""
    while i < n:
        ch = text[i]
        nxt = text[i + 1] if i + 1 < n else ""
        if in_comment:
            buf.append(ch)
            if ch == "\n":
                in_comment = False
        elif in_dollar:
            buf.append(ch)
            if ch == "$" and nxt == "$":
                buf.append(nxt)
                i += 1
                in_dollar = False
        elif in_quote:
            buf.append(ch)
            if ch == quote:
                in_quote = False
        elif ch == "-" and nxt == "-":
            in_comment = True
            buf.append(ch)
        elif ch == "$" and nxt == "$":
            in_dollar = True
            buf.append("$$")
            i += 1
        elif ch in ("'", '"'):
            in_quote, quote = True, ch
            buf.append(ch)
        elif ch == ";":
            out.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
        i += 1
    out.append("".join(buf))
    stmts = []
    for s in out:
        body = "\n".join(ln for ln in s.splitlines() if not ln.strip().startswith("--")).strip()
        if body:
            stmts.append(body)
    return stmts


# ── endpoint, credential, connection ─────────────────────────────────────────────────────────────────────────
def validate_endpoint(endpoint: str) -> str:
    if not ENDPOINT_RE.match(endpoint or ""):
        raise ValueError(f"invalid Lakebase endpoint {endpoint!r} (projects/<p>/branches/<b>/endpoints/<e>)")
    return endpoint


def branch_of(endpoint: str) -> str:
    """``projects/p/branches/b/endpoints/e`` → ``projects/p/branches/b``."""
    return "/".join(validate_endpoint(endpoint).split("/")[:4])


def _workspace(w: Any = None) -> Any:
    if w is not None:
        return w
    from databricks.sdk import WorkspaceClient

    return WorkspaceClient()


def endpoint_host(w: Any, endpoint: str) -> str:
    ep = w.postgres.get_endpoint(name=validate_endpoint(endpoint))
    host = getattr(getattr(getattr(ep, "status", None), "hosts", None), "host", None)
    if not host:
        raise LakebaseUnavailable(f"Lakebase endpoint {endpoint} reports no host (state "
                                  f"{getattr(getattr(ep, 'status', None), 'current_state', None)})")
    return str(host)


def _hostaddr(host: str) -> str | None:
    """IPv4 for ``host`` when the system resolver fails on long hostnames (macOS); None when it resolves."""
    try:
        socket.getaddrinfo(host, 5432)
        return None
    except socket.gaierror:
        pass
    try:
        out = subprocess.run(["dig", "+short", host], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    ips = [ln.strip() for ln in out.splitlines() if re.match(r"^\d+\.\d+\.\d+\.\d+$", ln.strip())]
    return ips[-1] if ips else None


class _Credentials:
    """Mints and caches the job identity's database credential for one endpoint (thread-safe)."""

    def __init__(self, w: Any, endpoint: str) -> None:
        self.w, self.endpoint = w, validate_endpoint(endpoint)
        self._lock = threading.Lock()
        self._token: str | None = None
        self._minted = 0.0
        self.user = str(w.current_user.me().user_name)
        self.host = endpoint_host(w, endpoint)
        self.hostaddr = _hostaddr(self.host)

    def token(self) -> str:
        with self._lock:
            if self._token is None or time.time() - self._minted > _TOKEN_TTL_S:
                cred = self.w.postgres.generate_database_credential(endpoint=self.endpoint)
                tok = getattr(cred, "token", None)
                if not tok:
                    raise PermissionError(f"Lakebase credential API returned no token for {self.endpoint}")
                self._token, self._minted = str(tok), time.time()
            return self._token

    def kwargs(self, database: str, application_name: str) -> dict[str, Any]:
        kw: dict[str, Any] = {"host": self.host, "port": 5432, "dbname": database, "user": self.user,
                              "sslmode": "require", "connect_timeout": 20, "application_name": application_name[:63]}
        if self.hostaddr:
            kw["hostaddr"] = self.hostaddr
        return kw


def classify_error(exc: BaseException) -> str:
    """``auth`` (PermissionError material), ``transient`` (retry: scale-to-zero wake, network) or ``other``."""
    msg = str(exc).lower()
    if any(m in msg for m in _AUTH_MARKERS):
        return "auth"
    if any(m in msg for m in _TRANSIENT_MARKERS):
        return "transient"
    return "other"


def _open(creds: _Credentials, database: str, application_name: str, attempts: int = 6) -> Any:
    import psycopg

    delay = 2.0
    last: BaseException | None = None
    for attempt in range(1, attempts + 1):
        try:
            conn = psycopg.connect(password=creds.token(), **creds.kwargs(database, application_name))
            with conn.cursor() as cur:
                cur.execute("SET TIME ZONE 'UTC'")
            conn.commit()
            return conn
        except psycopg.OperationalError as e:
            kind = classify_error(e)
            if kind == "auth":
                raise PermissionError(f"Lakebase refused {creds.user} on {creds.endpoint}/{database}: "
                                      f"{str(e).strip()[:300]}") from e
            last = e
            if attempt == attempts:
                break
            time.sleep(delay)
            delay = min(delay * 2, 20.0)
    raise LakebaseUnavailable(f"Lakebase {creds.endpoint}/{database} unreachable after {attempts} attempts: "
                              f"{str(last).strip()[:300]}") from last


def connect(endpoint: str, database: str = "databricks_postgres", application_name: str = "mdt-job",
            w: Any = None) -> Any:
    """A psycopg connection (autocommit off, session time zone UTC) as the job identity."""
    creds = _Credentials(_workspace(w), endpoint)
    return _open(creds, database, application_name)


def connection_kwargs(endpoint: str, database: str = "databricks_postgres", application_name: str = "mdt-job",
                      w: Any = None) -> dict[str, Any]:
    """Plain ``psycopg.connect(**kwargs)`` parameters incl. a freshly minted credential (valid ~1 h) — for code that
    cannot import this module, e.g. a Structured Streaming ``foreachBatch`` function running in a Spark Connect
    server-side worker."""
    creds = _Credentials(_workspace(w), endpoint)
    return {**creds.kwargs(database, application_name), "password": creds.token()}


def pool(endpoint: str, database: str = "databricks_postgres", application_name: str = "mdt-job", w: Any = None,
         min_size: int = 1, max_size: int = 4) -> Any:
    """A ``psycopg_pool.ConnectionPool`` minting a fresh credential per physical connection. ``check`` re-validates
    a connection on checkout (scale-to-zero drops idle connections); ``max_lifetime`` stays under the token life."""
    import psycopg
    from psycopg_pool import ConnectionPool

    creds = _Credentials(_workspace(w), endpoint)

    class _OAuthConnection(psycopg.Connection):  # type: ignore[misc, type-arg]
        @classmethod
        def connect(cls, conninfo: str = "", **kwargs: Any):  # type: ignore[override]
            kwargs["password"] = creds.token()
            return super().connect(conninfo, **kwargs)

    def _configure(conn: Any) -> None:
        conn.execute("SET TIME ZONE 'UTC'")
        conn.commit()

    p = ConnectionPool(kwargs=creds.kwargs(database, application_name), connection_class=_OAuthConnection,
                       min_size=min_size, max_size=max_size, max_lifetime=3000, max_idle=600,
                       check=ConnectionPool.check_connection, configure=_configure, open=False,
                       name=application_name[:40])
    p.open(wait=True, timeout=120)
    return p


def with_retry(fn: Callable[[], Any], attempts: int = 4, delay: float = 3.0) -> Any:
    """Run ``fn`` again after a transient failure (connection dropped by scale-to-zero); auth errors are raised."""
    import psycopg

    for attempt in range(1, attempts + 1):
        try:
            return fn()
        except psycopg.OperationalError as e:
            if classify_error(e) == "auth":
                raise PermissionError(str(e).strip()[:300]) from e
            if attempt == attempts:
                raise
            time.sleep(delay * attempt)
    return None


# ── data helpers ─────────────────────────────────────────────────────────────────────────────────────────────
def count_rows(conn: Any, schema: str, table: str) -> int:
    with conn.cursor() as cur:
        cur.execute(f"SELECT count(*) FROM {pq(schema)}.{pq(table)}")
        n = int(cur.fetchone()[0])
    conn.commit()
    return n


def table_counts(conn: Any, schema: str, prefix: str = "serving_") -> dict[str, int]:
    """Row counts of every table in ``schema`` whose name starts with ``prefix`` ("" = all tables)."""
    with conn.cursor() as cur:
        cur.execute("SELECT tablename FROM pg_tables WHERE schemaname = %s ORDER BY tablename", (schema,))
        names = [r[0] for r in cur.fetchall() if r[0].startswith(prefix)]
    conn.commit()
    return {t: count_rows(conn, schema, t) for t in names}


def to_copy_value(v: Any) -> Any:
    """Python value → COPY value: NaN → NULL, naive datetimes are UTC (Spark session time zone is UTC)."""
    if v is None:
        return None
    if isinstance(v, float) and v != v:
        return None
    if isinstance(v, _dt.datetime) and v.tzinfo is None:
        return v.replace(tzinfo=_dt.timezone.utc)
    return v


def copy_rows(cur: Any, schema: str, table: str, columns: Sequence[str], rows: Iterable[Sequence[Any]]) -> int:
    """COPY ``rows`` (in ``columns`` order) into ``schema.table``; returns the number of rows written."""
    n = 0
    stmt = f"COPY {pq(schema)}.{pq(table)} ({', '.join(pq(c) for c in columns)}) FROM STDIN"
    with cur.copy(stmt) as cp:
        for r in rows:
            cp.write_row(tuple(to_copy_value(v) for v in r))
            n += 1
    return n


def run_script(conn: Any, sql_text: str, values: Mapping[str, str]) -> int:
    """Render ``${name}`` template variables and execute every statement in ONE transaction; returns the count."""
    stmts = split_sql(render_sql(sql_text, values))
    with conn.transaction():
        with conn.cursor() as cur:
            for st in stmts:
                cur.execute(st)
    return len(stmts)


# ── roles (the app service principal) ────────────────────────────────────────────────────────────────────────
def role_id_for(app_name: str) -> str:
    """Branch role resource id for the app SP: ``sp-<app name>`` (``^[a-z]([a-z0-9-]{0,61}[a-z0-9])?$``)."""
    rid = re.sub(r"[^a-z0-9-]+", "-", f"sp-{app_name}".lower()).strip("-")[:63].rstrip("-")
    if not ROLE_ID_RE.match(rid):
        raise ValueError(f"cannot derive a Lakebase role id from app name {app_name!r}")
    return rid


def role_exists(cur: Any, role: str) -> bool:
    cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,))
    return cur.fetchone() is not None


def _roles(w: Any, branch: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    token = None
    while True:
        q = {"page_token": token} if token else None
        resp = w.api_client.do("GET", f"/api/2.0/postgres/{branch}/roles", query=q) or {}
        out += resp.get("roles", [])
        token = resp.get("next_page_token")
        if not token:
            return out


def find_role(roles: list[dict[str, Any]], postgres_role: str) -> dict[str, Any] | None:
    for r in roles:
        names = ((r.get("status") or {}).get("postgres_role"), (r.get("spec") or {}).get("postgres_role"))
        if postgres_role in names:
            return r
    return None


def ensure_oauth_role(w: Any, branch: str, client_id: str, role_id: str, wait_s: int = 180) -> str:
    """Register ``client_id`` (a service principal) as a ``LAKEBASE_OAUTH_V1`` role on ``branch``; idempotent.
    (A SQL ``CREATE ROLE`` makes a password role the SP's OAuth token cannot log in with.)"""
    hit = find_role(_roles(w, branch), client_id)
    if hit:
        auth = (hit.get("status") or {}).get("auth_method") or (hit.get("spec") or {}).get("auth_method")
        return f"exists ({hit.get('name')}, {auth})"
    w.api_client.do("POST", f"/api/2.0/postgres/{branch}/roles", query={"role_id": role_id}, body={"spec": {
        "identity_type": "SERVICE_PRINCIPAL", "postgres_role": client_id, "auth_method": "LAKEBASE_OAUTH_V1"}})
    deadline = time.time() + wait_s
    while time.time() < deadline:
        if find_role(_roles(w, branch), client_id):
            return f"created ({branch}/roles/{role_id})"
        time.sleep(3)
    raise LakebaseUnavailable(f"Lakebase role {role_id} for {client_id} not visible after {wait_s} s")
