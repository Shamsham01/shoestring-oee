"""Administration shell navigation helpers."""

import pytest
from django.test import RequestFactory

from apps.accounts.roles import Role
from apps.core.shell_nav import (
    admin_entry_path,
    django_admin_breadcrumbs,
    filter_admin_nav,
    item_is_current,
    primary_role_label,
)


@pytest.mark.django_db
def test_admin_entry_path_by_role(make_user):
    admin = make_user("shell-admin", Role.ADMINISTRATOR)
    supervisor = make_user("shell-sup", Role.SUPERVISOR)
    reporting = make_user("shell-rep", Role.REPORTING)
    assert admin_entry_path(admin) == "/admin"
    assert admin_entry_path(supervisor) == "/admin/orders"
    assert admin_entry_path(reporting) == "/reporting/labour"


@pytest.mark.django_db
def test_primary_role_label(make_user):
    user = make_user("shell-role", Role.SUPERVISOR, Role.OPERATOR)
    assert primary_role_label(user) == "Supervisor"


def test_item_is_current_matches_django_paths():
    item = type("Item", (), {"href": "/django-admin/masterdata/site/", "path": None})()
    request = RequestFactory().get("/django-admin/masterdata/site/")
    assert item_is_current(item, request.path) is True


def test_django_admin_breadcrumbs_use_slash_sections():
    crumbs = django_admin_breadcrumbs("masterdata", "Sites", detail="Add site")
    assert [label for label, _url in crumbs] == [
        "Administration",
        "Master data",
        "Sites",
        "Add site",
    ]


@pytest.mark.django_db
def test_filter_admin_nav_for_administrator(make_user):
    user = make_user("shell-nav", Role.ADMINISTRATOR)
    groups = filter_admin_nav(user)
    labels = {group.label for group in groups}
    assert "Master data" in labels
    assert "Access" in labels


@pytest.mark.django_db
def test_admin_change_list_renders_unified_shell(client, make_user):
    client.force_login(make_user("shell-ui", superuser=True))
    response = client.get("/django-admin/masterdata/site/")
    assert response.status_code == 200
    html = response.content.decode()
    assert 'class="ss-header"' in html
    assert 'class="ss-sidebar"' in html
    assert 'class="ss-crumbs"' in html
    assert "Administration" in html
    assert "Master data" in html
    assert "Dark theme" in html or "Light theme" in html
