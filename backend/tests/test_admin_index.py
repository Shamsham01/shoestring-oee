"""Django admin home layout hooks: app ordering and index render."""

import pytest
from django.contrib.admin.sites import site as admin_site
from django.test import RequestFactory

from apps.core.admin_index import ADMIN_INDEX_APP_ORDER


@pytest.mark.django_db
def test_admin_index_orders_apps_for_manufacturing_setup(make_user):
    request = RequestFactory().get("/django-admin/")
    request.user = make_user("admin-index", superuser=True)
    labels = [app["app_label"] for app in admin_site.get_app_list(request)]
    visible = [label for label in ADMIN_INDEX_APP_ORDER if label in labels]
    assert labels[: len(visible)] == visible


@pytest.mark.django_db
def test_admin_index_renders_for_superuser(client, make_user):
    client.force_login(make_user("admin-index-ui", superuser=True))
    response = client.get("/django-admin/")
    assert response.status_code == 200
    body = response.content.decode()
    assert 'class="ss-header"' in body
    assert 'class="ss-sidebar"' in body
    assert "Administration" in body
    assert "Dashboard" in body
    assert "Recent actions" in body
