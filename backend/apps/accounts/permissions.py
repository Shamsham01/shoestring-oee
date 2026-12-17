from rest_framework.permissions import BasePermission

from .roles import Role, has_role


def require_roles(*roles):
    """Build a DRF permission class granting access to users holding any of ``roles``."""

    role_values = tuple(Role(role) for role in roles)

    class HasAnyRole(BasePermission):
        message = "You do not have a role that permits this action."

        def has_permission(self, request, view):
            return bool(request.user and request.user.is_authenticated
                        and has_role(request.user, *role_values))

    HasAnyRole.__name__ = "HasAnyRole_" + "_".join(r.value for r in role_values)
    return HasAnyRole


IsAdministrator = require_roles(Role.ADMINISTRATOR)
IsSupervisor = require_roles(Role.SUPERVISOR, Role.ADMINISTRATOR)
IsProduction = require_roles(Role.OPERATOR, Role.SUPERVISOR, Role.ADMINISTRATOR)
# Dashboard and labour reporting. Dedicated integration exports keep their own policy.
IsDashboardViewer = require_roles(Role.SUPERVISOR, Role.ADMINISTRATOR, Role.REPORTING)
IsAndonViewer = require_roles(Role.OPERATOR, Role.SUPERVISOR, Role.ADMINISTRATOR)
