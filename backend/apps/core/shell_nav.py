"""Shared administration shell navigation (mirrors frontend/src/shell/adminNav.js)."""

from __future__ import annotations

from dataclasses import dataclass

from apps.accounts.roles import Role, has_role, user_roles

PRIMARY_ROLE_ORDER = ("administrator", "supervisor", "reporting", "operator")
PRIMARY_ROLE_LABELS = {
    "administrator": "Administrator",
    "supervisor": "Supervisor",
    "reporting": "Reporting",
    "operator": "Shift operator",
}

APP_SECTION_LABELS = {
    "masterdata": "Master data",
    "catalogue": "Product catalogue",
    "events": "Production",
    "jobs": "Production",
    "quality": "Production",
    "auth": "Access",
}


def display_name(user) -> str:
    if not user or not user.is_authenticated:
        return ""
    return user.get_full_name() or user.get_username()


def initials(name: str) -> str:
    parts = [part for part in str(name or "").strip().split() if part]
    if not parts:
        return "?"
    if len(parts) == 1:
        return parts[0][:2].upper()
    return f"{parts[0][0]}{parts[-1][0]}".upper()


def primary_role_label(user) -> str:
    held = user_roles(user)
    for role in PRIMARY_ROLE_ORDER:
        if role in held:
            return PRIMARY_ROLE_LABELS[role]
    return "no role"


def admin_entry_path(user) -> str:
    if has_role(user, Role.ADMINISTRATOR):
        return "/admin"
    if has_role(user, Role.SUPERVISOR, Role.ADMINISTRATOR):
        return "/admin/orders"
    if has_role(user, Role.REPORTING):
        return "/reporting/labour"
    return "/admin"


@dataclass(frozen=True)
class NavItem:
    label: str
    icon: str
    href: str | None = None
    path: str | None = None
    roles: tuple[str, ...] | None = None


@dataclass(frozen=True)
class NavGroup:
    id: str
    label: str
    items: tuple[NavItem, ...]
    roles: tuple[str, ...] | None = None


def _item_allowed(user, item: NavItem) -> bool:
    if item.roles is None:
        return True
    return has_role(user, *item.roles)


def _group_allowed(user, group: NavGroup) -> bool:
    if group.roles is None:
        return True
    return has_role(user, *group.roles)


ADMIN_NAV: tuple[NavGroup, ...] = (
    NavGroup(
        id="master-data",
        label="Master data",
        roles=(Role.ADMINISTRATOR,),
        items=(
            NavItem("Site organisation", "building", path="/admin/setup"),
            NavItem("Assembly areas", "grid", href="/django-admin/masterdata/assemblycell/"),
            NavItem("Departments", "building", href="/django-admin/masterdata/department/"),
            NavItem("Operations", "list", href="/django-admin/masterdata/operation/"),
            NavItem("Product families", "layers", href="/django-admin/masterdata/productfamily/"),
            NavItem("Products", "box", href="/django-admin/masterdata/product/"),
            NavItem("Reason codes", "tag", href="/django-admin/masterdata/reasoncode/"),
            NavItem("Sites", "pin", href="/django-admin/masterdata/site/"),
            NavItem("Workstations", "station", href="/django-admin/masterdata/station/"),
        ),
    ),
    NavGroup(
        id="catalogue",
        label="Product catalogue",
        roles=(Role.ADMINISTRATOR,),
        items=(
            NavItem("Catalogue imports", "upload", path="/admin"),
            NavItem("Shift calendar", "calendar", path="/admin/calendar"),
        ),
    ),
    NavGroup(
        id="production",
        label="Production",
        items=(
            NavItem(
                "Production orders",
                "orders",
                path="/admin/orders",
                roles=(Role.SUPERVISOR, Role.ADMINISTRATOR),
            ),
            NavItem(
                "Production events",
                "activity",
                href="/django-admin/events/productionevent/",
                roles=(Role.ADMINISTRATOR,),
            ),
            NavItem(
                "Production jobs",
                "jobs",
                href="/django-admin/jobs/productionjob/",
                roles=(Role.ADMINISTRATOR,),
            ),
            NavItem(
                "Quality policies",
                "shield",
                href="/django-admin/quality/qualitypolicy/",
                roles=(Role.ADMINISTRATOR,),
            ),
        ),
    ),
    NavGroup(
        id="reporting",
        label="Reporting",
        roles=(Role.OPERATOR, Role.SUPERVISOR, Role.ADMINISTRATOR, Role.REPORTING),
        items=(
            NavItem(
                "Labour productivity",
                "activity",
                path="/reporting/labour",
                roles=(Role.OPERATOR, Role.SUPERVISOR, Role.ADMINISTRATOR, Role.REPORTING),
            ),
        ),
    ),
    NavGroup(
        id="access",
        label="Access",
        roles=(Role.ADMINISTRATOR,),
        items=(
            NavItem("Users", "users", href="/django-admin/auth/user/"),
            NavItem("Groups", "groups", href="/django-admin/auth/group/"),
        ),
    ),
)


def filter_admin_nav(user, query: str = "") -> list[NavGroup]:
    needle = query.strip().lower()
    groups: list[NavGroup] = []
    for group in ADMIN_NAV:
        if not _group_allowed(user, group):
            continue
        items = tuple(item for item in group.items if _item_allowed(user, item))
        if not items:
            continue
        if needle:
            group_match = needle in group.label.lower()
            items = tuple(
                item for item in items
                if group_match or needle in item.label.lower()
            )
            if not items:
                continue
        groups.append(NavGroup(group.id, group.label, items, group.roles))
    return groups


def item_href(item: NavItem) -> str:
    return item.href or item.path or "#"


def item_is_current(item: NavItem, request_path: str) -> bool:
    target = item_href(item)
    if not target or target == "#":
        return False
    path = request_path.rstrip("/") or "/"
    target_path = target.rstrip("/") or "/"
    if item.path and item.path.startswith("/admin"):
        return path == target_path or path.startswith(f"{target_path}/")
    return path == target_path or path.startswith(f"{target_path}/")


PRIMARY_AREAS = (
    {
        "label": "Operator",
        "href": "/operator",
        "icon": "operator",
        "roles": (Role.OPERATOR, Role.SUPERVISOR, Role.ADMINISTRATOR),
    },
    {
        "label": "Dashboard",
        "href": "/dashboard",
        "icon": "dashboard",
        "roles": (Role.OPERATOR, Role.SUPERVISOR, Role.ADMINISTRATOR, Role.REPORTING),
    },
    {
        "label": "Andon TV",
        "href": "/tv",
        "icon": "tv",
        "roles": (Role.OPERATOR, Role.SUPERVISOR, Role.ADMINISTRATOR),
    },
    {
        "label": "Administration",
        "href_fn": admin_entry_path,
        "icon": "admin",
        "roles": (Role.ADMINISTRATOR, Role.SUPERVISOR, Role.REPORTING),
        "active": True,
    },
)


def visible_primary_areas(user):
    areas = []
    for area in PRIMARY_AREAS:
        if not has_role(user, *area["roles"]):
            continue
        href = area["href_fn"](user) if "href_fn" in area else area["href"]
        areas.append({**area, "href": href})
    return areas


def section_label_for_app(app_label: str) -> str:
    return APP_SECTION_LABELS.get(app_label, app_label.replace("_", " ").title())


def django_admin_breadcrumbs(
    app_label: str,
    page_title: str,
    *,
    detail: str | None = None,
) -> list[tuple[str, str | None]]:
    """Return (label, url) tuples for slash breadcrumbs; last item is current page."""
    section = section_label_for_app(app_label)
    crumbs = [
        ("Administration", None),
        (section, None),
        (page_title, None),
    ]
    if detail:
        crumbs.append((detail, None))
    return crumbs
