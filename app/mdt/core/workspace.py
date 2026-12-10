"""One Databricks ``WorkspaceClient`` per process.

On Databricks Apps the runtime injects ``DATABRICKS_HOST`` + ``DATABRICKS_CLIENT_ID`` / ``DATABRICKS_CLIENT_SECRET`` and
the SDK's default chain authenticates as the app service principal. Locally ``MDT_PROFILE`` names a CLI profile; it is
used ONLY when set and never on Apps (a profile is never defaulted). ``MDT_OFFLINE=1`` forbids any workspace call
(tests inject a fake through :func:`set_client`, which wins over offline mode).
"""
from __future__ import annotations

import logging
import threading
from typing import Any

from mdt.core.config import settings
from mdt.core.errors import Unavailable

log = logging.getLogger("mdt.workspace")

_client: Any = None
_override: Any = None
_me: dict[str, Any] = {}
_lock = threading.Lock()


def set_client(c: Any | None) -> None:
    """Pin the client (tests inject a behaving fake); ``None`` restores the SDK client."""
    global _override, _client
    with _lock:
        _override, _client = c, None
        _me.clear()


def client() -> Any:
    global _client
    if _override is not None:
        return _override
    if settings.offline:
        raise Unavailable("offline mode (MDT_OFFLINE=1): the workspace is not called")
    with _lock:
        if _client is None:
            from databricks.sdk import WorkspaceClient

            profile = settings.profile
            if profile and settings.on_databricks_apps:
                log.warning("MDT_PROFILE is ignored on Databricks Apps; using the app service principal")
                profile = None
            _client = WorkspaceClient(profile=profile) if profile else WorkspaceClient()
        return _client


_user_factory: Any = None


def set_user_client_factory(fn: Any | None) -> None:
    """Tests: ``fn(token) -> client`` replaces the per-user SDK client; ``None`` restores it."""
    global _user_factory
    _user_factory = fn


def user_client(token: str) -> Any:
    """A NEW client acting as the signed-in user (their forwarded OAuth token) — built per request, never cached or
    shared across users, so Unity Catalog row filters and column masks apply to that user."""
    if _user_factory is not None:
        return _user_factory(token)
    if settings.offline:
        raise Unavailable("offline mode (MDT_OFFLINE=1): the workspace is not called")
    h = host()
    if not h:
        raise Unavailable("workspace host unknown (DATABRICKS_HOST): cannot act on behalf of the user")
    from databricks.sdk import WorkspaceClient

    return WorkspaceClient(host=h, token=token, auth_type="pat")


def current_user_email() -> str | None:
    """The authenticated identity's user name (local runs: the CLI profile's user). Cached; None when unknown."""
    with _lock:
        if "email" in _me:
            return _me["email"]
    try:
        me = client().current_user.me()
        email = str(getattr(me, "user_name", "") or "").lower() or None
    except Exception as e:  # noqa: BLE001 - unknown identity is reported, never raised
        log.info("current user unavailable: %s", type(e).__name__)
        email = None
    with _lock:
        _me["email"] = email
    return email


def is_auth_error(e: BaseException) -> bool:
    """401 / 403 from the Databricks API (SDK ``Unauthenticated`` / ``PermissionDenied``)."""
    try:
        from databricks.sdk.errors import PermissionDenied, Unauthenticated

        if isinstance(e, (PermissionDenied, Unauthenticated)):
            return True
    except ImportError:
        pass
    return getattr(e, "status_code", None) in (401, 403) or getattr(getattr(e, "response", None),
                                                                   "status_code", None) in (401, 403)


def is_not_found(e: BaseException) -> bool:
    """404 from the Databricks API (SDK ``NotFound`` / ``ResourceDoesNotExist``)."""
    try:
        from databricks.sdk.errors import NotFound

        if isinstance(e, NotFound):
            return True
    except ImportError:
        pass
    return getattr(e, "status_code", None) == 404


def host() -> str | None:
    """``https://<workspace host>`` — ``DATABRICKS_HOST`` first, else the resolved SDK config (no network call)."""
    h = settings.host_env
    if h:
        return h
    if settings.offline and _override is None:
        return None
    try:
        cfg_host = client().config.host
    except Exception as e:  # noqa: BLE001 - no host means names without links, never an error
        log.info("workspace host unavailable: %s", type(e).__name__)
        return None
    if not cfg_host:
        return None
    cfg_host = str(cfg_host).rstrip("/")
    return cfg_host if cfg_host.startswith(("http://", "https://")) else f"https://{cfg_host}"


def reset() -> None:
    global _client
    with _lock:
        _client = None
        _me.clear()
