"""Application roles, stored as Django auth groups.

Superusers are treated as holding every role so that the bootstrap admin
created with ``createsuperuser`` can configure the system.
"""

from enum import StrEnum


class Role(StrEnum):
    OPERATOR = "operator"
    SUPERVISOR = "supervisor"
    ADMINISTRATOR = "administrator"
    REPORTING = "reporting"


ALL_ROLES = tuple(Role)


def user_roles(user):
    if not user or not user.is_authenticated:
        return []
    if user.is_superuser:
        return [role.value for role in ALL_ROLES]
    names = set(user.groups.values_list("name", flat=True))
    return [role.value for role in ALL_ROLES if role.value in names]


def has_role(user, *roles):
    held = set(user_roles(user))
    return any(Role(role).value in held for role in roles)
