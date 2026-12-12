"""Export API token auth and dimension lookup extracts."""

import csv
import io
import json
from datetime import UTC, datetime
from io import StringIO

import pytest
from django.core.management import call_command
from django.test import override_settings
from rest_framework.test import APIClient

from apps.masterdata.models import AssemblyCell, Department, Product, ReasonCode, Station

from .test_api_auth import assert_error
from .test_reporting_export import EXPORT_EVENTS, EXPORT_HOME, _csv_rows

EXPORT_STATIONS = "/api/v1/export/stations/"
EXPORT_PRODUCTS = "/api/v1/export/products/"
EXPORT_REASONS = "/api/v1/export/reasons/"
EXPORT_JOBS = "/api/v1/export/jobs/"

TEST_TOKEN = "a" * 64


@pytest.fixture
def export_token_settings():
    with override_settings(EXPORT_API_TOKEN=TEST_TOKEN):
        yield


def _bearer(client, token=TEST_TOKEN):
    return client.get(EXPORT_HOME, HTTP_AUTHORIZATION=f"Bearer {token}")


def _x_token(client, token=TEST_TOKEN):
    return client.get(EXPORT_HOME, HTTP_X_EXPORT_TOKEN=token)


@pytest.mark.django_db
def test_export_token_disabled_when_blank(api_client):
    assert_error(api_client.get(EXPORT_HOME), 401, "not_authenticated")
    assert_error(
        _bearer(api_client, TEST_TOKEN), 401, "not_authenticated",
    )


@pytest.mark.django_db
def test_export_token_accepts_bearer_and_header(api_client, site, export_token_settings):
    for response in (_bearer(api_client), _x_token(api_client)):
        assert response.status_code == 200, response.content
        assert response.json()["contract"] == "versioned_api"
        assert response["Cache-Control"] == "no-store"
        assert "Authorization" in response["Vary"]


@pytest.mark.django_db
def test_export_token_rejects_invalid_and_empty(api_client, export_token_settings):
    assert_error(_bearer(api_client, "wrong"), 401, "not_authenticated")
    assert_error(_bearer(api_client, "   "), 401, "not_authenticated")
    assert_error(api_client.get(EXPORT_HOME, HTTP_X_EXPORT_TOKEN=" "), 401, "not_authenticated")


@pytest.mark.django_db
def test_export_token_does_not_replace_session_roles(
        api_client, make_user, site, export_token_settings):
    api_client.force_login(make_user("tok-op", "operator"))
    assert_error(api_client.get(EXPORT_HOME), 403, "permission_denied")
    api_client.force_login(make_user("tok-sup", "supervisor"))
    assert api_client.get(EXPORT_HOME).status_code == 200


@pytest.mark.django_db
def test_export_token_not_valid_on_other_endpoints(api_client, site, export_token_settings):
    assert_error(
        api_client.get(
            "/api/v1/dashboards/home/", HTTP_AUTHORIZATION=f"Bearer {TEST_TOKEN}"),
        401,
        "not_authenticated",
    )
    assert _bearer(api_client).status_code == 200
    admin = api_client.get("/django-admin/", HTTP_AUTHORIZATION=f"Bearer {TEST_TOKEN}")
    assert admin.status_code in {301, 302, 403}


@pytest.mark.django_db
def test_dimension_exports_json_and_csv(
        api_client, make_user, site, job, export_token_settings):
    department = Department.objects.create(site=site, code="DEPT", name="Dept")
    cell = AssemblyCell.objects.create(
        site=site, code="AREA", name="Assembly", department=department)
    station = Station.objects.create(
        site=site, code="=WK1", name="Bench", cell=cell)
    Product.objects.create(
        site=site, code="P-COST", name="Widget", unit_cost=12.5, selling_price=25)
    ReasonCode.objects.create(
        site=site, code="RC1", name="Breakdown", kind="DOWNTIME", category="machine")
    job.station = station
    job.save(update_fields=["station"])
    state = job.state
    state.first_started_at = datetime(2026, 6, 1, 9, 0, tzinfo=UTC)
    state.save(update_fields=["first_started_at"])

    api_client.force_login(make_user("dim-sup", "supervisor"))
    for path, key in (
        (EXPORT_STATIONS, "stations"),
        (EXPORT_PRODUCTS, "products"),
        (EXPORT_REASONS, "reasons"),
        (EXPORT_JOBS, "jobs"),
    ):
        body = api_client.get(path, {"format": "json"}).json()
        assert body["contract"] == "versioned_api"
        assert body["dataset"] == key
        assert body[key]

    stations = api_client.get(EXPORT_STATIONS).json()["stations"]
    row = next(item for item in stations if item["id"] == str(station.id))
    assert row["department_name"] == "Dept"
    assert row["area_name"] == "Assembly"
    assert row["active"] is True

    sheet = _csv_rows(api_client.get(EXPORT_STATIONS, {"format": "csv"}))
    csv_row = next(item for item in sheet if item["id"] == str(station.id))
    assert csv_row["code"] == "'=WK1"

    products = api_client.get(EXPORT_PRODUCTS).json()["products"]
    cost_row = next(row for row in products if row["code"] == "P-COST")
    assert cost_row["unit_cost"] in (12.5, "12.5000", "12.5")
    reasons = api_client.get(EXPORT_REASONS).json()["reasons"]
    assert any(row["code"] == "RC1" and row["kind"] == "DOWNTIME" for row in reasons)

    anon = APIClient()
    assert anon.get(
        EXPORT_STATIONS, HTTP_X_EXPORT_TOKEN=TEST_TOKEN).status_code == 200


@pytest.mark.django_db
def test_dimension_exports_require_auth(api_client, make_user, export_token_settings):
    api_client.force_login(make_user("dim-op", "operator"))
    for path in (EXPORT_STATIONS, EXPORT_PRODUCTS, EXPORT_REASONS, EXPORT_JOBS, EXPORT_EVENTS):
        assert_error(api_client.get(path), 403, "permission_denied")
    api_client.logout()
    for path in (EXPORT_STATIONS, EXPORT_PRODUCTS, EXPORT_REASONS, EXPORT_JOBS):
        assert_error(api_client.get(path), 401, "not_authenticated")
        assert api_client.get(path, HTTP_AUTHORIZATION=f"Bearer {TEST_TOKEN}").status_code == 200


@pytest.mark.django_db
def test_jobs_export_updated_since(api_client, export_token_settings, site, job):
    response = api_client.get(
        EXPORT_JOBS,
        {"updated_since": "not-a-time", "format": "json"},
        HTTP_AUTHORIZATION=f"Bearer {TEST_TOKEN}",
    )
    assert_error(response, 400, "validation_error")

    token_body = api_client.get(
        EXPORT_JOBS, HTTP_AUTHORIZATION=f"Bearer {TEST_TOKEN}").json()
    assert any(row["id"] == str(job.id) for row in token_body["jobs"])


@pytest.mark.django_db
def test_export_command_dimension_datasets(site, job):
    out = StringIO()
    call_command("export", "--dataset", "stations", "--format", "json", stdout=out)
    body = json.loads(out.getvalue())
    assert body["dataset"] == "stations"
    out = StringIO()
    call_command("export", "--dataset", "products", "--format", "csv", stdout=out)
    assert list(csv.DictReader(io.StringIO(out.getvalue())))
    out = StringIO()
    call_command("export", "--dataset", "reasons", "--format", "json", stdout=out)
    assert json.loads(out.getvalue())["dataset"] == "reasons"
    out = StringIO()
    call_command("export", "--dataset", "jobs", "--format", "json", stdout=out)
    jobs = json.loads(out.getvalue())["jobs"]
    assert jobs[0]["job_number"] == job.job_number
