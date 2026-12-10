"""Who is calling.

On Databricks Apps the proxy forwards the signed-in user as ``X-Forwarded-Email`` (plus ``X-Forwarded-User``, the
user id, and ``X-Forwarded-Preferred-Username``) and, when user authorization is granted (``user_api_scopes: sql``),
the user's OAuth token as ``X-Forwarded-Access-Token``. The token is kept only on the request's :class:`Actor`
(excluded from repr, never logged, never cached) and is used only for the Governance live policy check.

Locally there is no proxy: the identity is ``MDT_LOCAL_USER`` when set, else the CLI profile's user
(``current_user.me()`` through ``MDT_PROFILE``). On Apps a request without identity headers is anonymous and may not
write (403). No email is ever defaulted in code.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from fastapi import Request

from mdt.core.config import settings
from mdt.core.errors import Forbidden

HDR_EMAIL = "x-forwarded-email"
HDR_USER = "x-forwarded-user"
HDR_PREFERRED = "x-forwarded-preferred-username"
HDR_TOKEN = "x-forwarded-access-token"
ANONYMOUS = "anonymous"


@dataclass(frozen=True)
class Actor:
    email: str
    display_name: str
    signed_in: bool
    origin: str          # "proxy" | "local" | "anonymous"
    user_id: str | None = None
    token: str | None = field(default=None, repr=False, compare=False)


def display_name(email: str, preferred: str | None = None) -> str:
    if preferred and "@" not in preferred:
        return preferred
    local = email.split("@", 1)[0]
    return " ".join(p.capitalize() for p in re.split(r"[._\-+]+", local) if p) or email


def _local_identity() -> str | None:
    if settings.local_user:
        return settings.local_user
    from mdt.core import workspace

    return workspace.current_user_email()          # None when the profile / workspace is unavailable


def actor(request: Request) -> Actor:
    email = (request.headers.get(HDR_EMAIL) or "").strip()
    preferred = (request.headers.get(HDR_PREFERRED) or "").strip() or None
    user_id = (request.headers.get(HDR_USER) or "").strip() or None
    token = (request.headers.get(HDR_TOKEN) or "").strip() or None
    if not email and preferred and "@" in preferred:
        email = preferred
    if not email and user_id and "@" in user_id and not user_id.split("@", 1)[1].isdigit():
        email = user_id                    # some proxies forward the user name here; "<id>@<workspace id>" is not one
    if email:
        return Actor(email=email.lower(), display_name=display_name(email, preferred), signed_in=True, origin="proxy",
                     user_id=user_id, token=token)
    if settings.on_databricks_apps:
        return Actor(email=ANONYMOUS, display_name="Anonymous", signed_in=False, origin="anonymous", user_id=user_id)
    dev = _local_identity()
    if not dev:
        return Actor(email=ANONYMOUS, display_name="Anonymous (set MDT_LOCAL_USER or MDT_PROFILE)", signed_in=False,
                     origin="anonymous")
    return Actor(email=dev, display_name=display_name(dev), signed_in=True, origin="local", token=token)


def require_signed_in(a: Actor) -> None:
    if not a.signed_in:
        raise Forbidden("Sign in through Databricks Apps to make changes (no forwarded identity on this request).")
