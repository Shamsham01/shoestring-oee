"""Health endpoint, error envelope, authentication and role enforcement."""

import json
from unittest import mock

import pytest
from django.db.utils import OperationalError
from django.urls import reverse

from .conftest import TEST_PASSWORD


def assert_error(response, status, code):
    assert response.status_code == status, response.content
    body = json.loads(response.content)
    assert set(body) == {"error"}
    assert body["error"]["code"] == code
    assert isinstance(body["error"]["message"], str)


@pytest.mark.django_db
def test_health_ok(api_client):
    response = api_client.get("/api/v1/health/")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.json()["database"] == "ok"


@pytest.mark.django_db
def test_health_reports_database_outage(api_client):
    with mock.patch("apps.core.views.connection.cursor", side_effect=OperationalError("down")):
        response = api_client.get("/api/v1/health/")
    assert response.status_code == 503
    assert response.json()["database"] == "unavailable"


@pytest.mark.django_db
@pytest.mark.parametrize("path", ["/api/v1/auth/me/", "/api/v1/system/status/",
                                  "/api/v1/schema/"])
def test_protected_endpoints_require_login(api_client, path):
    assert_error(api_client.get(path), 401, "not_authenticated")


@pytest.mark.django_db
def test_api_docs_page_requires_login(api_client):
    # The Swagger page is HTML, so only the status code is meaningful here.
    assert api_client.get("/api/v1/docs/").status_code == 401


@pytest.mark.django_db
def test_unknown_api_path_returns_json_404(api_client):
    response = api_client.get("/api/v1/does-not-exist/")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


def login(client, username, password=TEST_PASSWORD):
    return client.post("/api/v1/auth/login/", {"username": username, "password": password},
                       format="json")


def test_login_rejects_bad_password(api_client, make_user):
    make_user("op1", "operator")
    assert_error(login(api_client, "op1", "wrong"), 401, "invalid_credentials")


def test_login_validation_error_envelope(api_client, db):
    assert_error(api_client.post("/api/v1/auth/login/", {}, format="json"), 400,
                 "validation_error")


def test_login_me_logout_flow(api_client, make_user):
    make_user("op1", "operator")
    response = login(api_client, "op1")
    assert response.status_code == 200
    assert response.json()["roles"] == ["operator"]

    me = api_client.get("/api/v1/auth/me/")
    assert me.status_code == 200
    assert me.json() == {"username": "op1", "display_name": "op1", "roles": ["operator"]}

    assert api_client.post("/api/v1/auth/logout/").status_code == 204
    assert api_client.get("/api/v1/auth/me/").status_code == 401


def test_login_requires_csrf_token(csrf_client, make_user):
    make_user("op1", "operator")
    assert_error(login(csrf_client, "op1"), 403, "permission_denied")

    assert csrf_client.get(reverse("auth-csrf")).status_code == 204
    token = csrf_client.cookies["csrftoken"].value
    response = csrf_client.post("/api/v1/auth/login/",
                                {"username": "op1", "password": TEST_PASSWORD},
                                format="json", HTTP_X_CSRFTOKEN=token)
    assert response.status_code == 200


def test_authenticated_unsafe_request_requires_csrf(csrf_client, make_user):
    user = make_user("op1", "operator")
    csrf_client.force_login(user)
    assert_error(csrf_client.post("/api/v1/auth/logout/"), 403, "permission_denied")


def test_role_boundary_on_admin_endpoint(api_client, make_user):
    api_client.force_login(make_user("op1", "operator"))
    assert_error(api_client.get("/api/v1/system/status/"), 403, "permission_denied")

    api_client.force_login(make_user("admin1", "administrator"))
    response = api_client.get("/api/v1/system/status/")
    assert response.status_code == 200
    assert response.json()["database_vendor"] == "postgresql"


def test_superuser_holds_all_roles(api_client, make_user):
    api_client.force_login(make_user("root", superuser=True))
    assert api_client.get("/api/v1/auth/me/").json()["roles"] == [
        "operator", "supervisor", "administrator", "reporting"]


def test_api_docs_available_to_authenticated_users(api_client, make_user):
    api_client.force_login(make_user("rep", "reporting"))
    schema = api_client.get("/api/v1/schema/")
    assert schema.status_code == 200
    assert b"/api/v1/health/" in schema.content
    assert api_client.get("/api/v1/docs/").status_code == 200


def test_login_is_throttled(api_client, make_user, settings):
    from rest_framework.settings import api_settings

    make_user("op1", "operator")
    with mock.patch.dict(api_settings.DEFAULT_THROTTLE_RATES, {"login": "3/min"}):
        from django.core.cache import cache
        cache.clear()
        statuses = [login(api_client, "op1", "wrong").status_code for _ in range(4)]
    assert statuses == [401, 401, 401, 429]
