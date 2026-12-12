"""Read-only token authentication for ``/api/v1/export/*`` only.

A configured ``EXPORT_API_TOKEN`` lets scheduled jobs call the export URLs without
a browser session. The token never grants general API or admin access.
"""

from __future__ import annotations

import hmac

from django.conf import settings
from rest_framework.permissions import BasePermission

from apps.accounts.permissions import IsSupervisor


def export_token_from_request(request) -> str | None:
    """Bearer or X-Export-Token value, or None when absent or whitespace-only."""

    authorization = request.META.get("HTTP_AUTHORIZATION", "")
    if authorization[:7].lower() == "bearer ":
        token = authorization[7:].strip()
        return token or None
    header = request.META.get("HTTP_X_EXPORT_TOKEN", "")
    if not header or not header.strip():
        return None
    return header.strip()


def export_token_is_valid(token: str | None) -> bool:
    secret = settings.EXPORT_API_TOKEN
    if not secret or token is None or not token.strip():
        return False
    provided = token.strip()
    if len(provided) != len(secret):
        return False
    return hmac.compare_digest(provided, secret)


class CanReadExport(BasePermission):
    """Supervisor session, or a valid export token on GET-style reads."""

    def has_permission(self, request, view):
        if request.user and request.user.is_authenticated:
            return IsSupervisor().has_permission(request, view)
        return export_token_is_valid(export_token_from_request(request))


def apply_export_cache_headers(response):
    response["Cache-Control"] = "no-store"
    response["Vary"] = "Authorization, X-Export-Token, Cookie"
    return response
