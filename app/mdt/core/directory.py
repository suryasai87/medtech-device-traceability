"""Workspace user lookup for the Admin page's "grant admin" picker (``GET /api/directory/workspace-users?q=``).

SCIM ``w.users.list(filter='userName co "<q>" or displayName co "<q>"', attributes="userName,displayName,active",
count=20)`` as the app service principal. ``"`` and ``\\`` are stripped from ``q`` so it cannot break out of the SCIM
filter string. Never raises: an unavailable directory answers ``([], reason)``.
"""
from __future__ import annotations

from typing import Any

MAX_USERS = 20


def clean_query(q: Any) -> str:
    return str(q or "").replace('"', "").replace("\\", "").strip()[:100]


def search(q: Any) -> tuple[list[dict[str, Any]], str | None]:
    text = clean_query(q)
    if len(text) < 2:
        return [], "type at least 2 characters"
    try:
        from mdt.core import workspace

        it = workspace.client().users.list(filter=f'userName co "{text}" or displayName co "{text}"',
                                           attributes="userName,displayName,active", count=MAX_USERS)
        out: list[dict[str, Any]] = []
        for u in it:
            email = str(getattr(u, "user_name", "") or "").lower()
            if not email or getattr(u, "active", True) is False:
                continue
            out.append({"email": email, "display_name": getattr(u, "display_name", None) or email})
            if len(out) >= MAX_USERS:
                break
        return out, None if out else "no matching active workspace users"
    except Exception as e:  # noqa: BLE001 - the picker degrades to free-text entry
        from mdt.core import workspace

        if workspace.is_auth_error(e):
            return [], f"The app's service principal may not list workspace users ({type(e).__name__})"
        return [], f"Workspace directory unavailable: {getattr(e, 'detail', None) or type(e).__name__}"
