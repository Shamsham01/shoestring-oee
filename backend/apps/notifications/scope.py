"""Who owns which workstations: Area Supervisors and Department Managers."""

from __future__ import annotations

from django.contrib.auth import get_user_model
from django.db.models import Q

from apps.accounts.roles import Role, has_role
from apps.masterdata.models import AssemblyCell, Station


def can_supervise(user) -> bool:
    return bool(user and user.is_active and has_role(user, Role.SUPERVISOR, Role.ADMINISTRATOR))


def eligible_users():
    """Active users who hold the supervisor or administrator role (or are superusers)."""

    return (get_user_model().objects.filter(is_active=True)
            .filter(Q(is_superuser=True)
                    | Q(groups__name__in=[Role.SUPERVISOR.value, Role.ADMINISTRATOR.value]))
            .distinct().order_by("username"))


def owned_station_ids(user) -> set:
    """Stations in areas the user supervises plus every area in departments they manage."""

    cells = AssemblyCell.objects.filter(
        Q(supervisors=user) | Q(department__manager=user)).values_list("id", flat=True)
    return set(Station.objects.filter(cell_id__in=list(cells)).values_list("id", flat=True))


def has_assignments(user) -> bool:
    return (AssemblyCell.objects.filter(supervisors=user).exists()
            or user.managed_departments.exists())


def queue_scope(user, requested: str | None) -> tuple[set | None, dict]:
    """Station ids the unexplained queue shows, or None for every station.

    A supervisor sees "mine" by default. Administrators and supervisors with no
    assignments see everything; the latter get a hint to be assigned.
    """

    admin = has_role(user, Role.ADMINISTRATOR)
    assigned = has_assignments(user)
    wanted = "all" if requested == "all" else "mine"
    info = {"requested": wanted, "assigned": assigned, "administrator": admin,
            "applied": "all", "hint": None}
    if wanted == "all" or admin:
        return None, info
    if not assigned:
        info["hint"] = ("You are not assigned to any area or department, so every "
                        "workstation is shown. Ask an administrator to assign you.")
        return None, info
    info["applied"] = "mine"
    return owned_station_ids(user), info
