"""Home and overview filters: product, family, operation, and a free date range.

Figures still come from the OEE engine. A filter only chooses which sessions
and events are included. An unknown catalogue id is an empty result with a
reason. A value that is not an id, or a date the server cannot read, is a
validation error.
"""

import uuid
from datetime import UTC, datetime
from unittest import mock

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.jobs.actor import Actor
from apps.jobs.models import ProductionJob
from apps.jobs.services import pause_job
from apps.masterdata.models import Operation, Product, ProductFamily, Station

from .test_api_auth import assert_error
from .test_learning import key
from .test_oee_api import AS_OF, _run
from .test_production_api import login

HOME = "/api/v1/dashboards/home/"
CHARTS = "/api/v1/dashboards/charts/"
LIVE = "/api/v1/dashboards/live/"
OVERVIEW = "/api/v1/dashboards/overview/"
OPTIONS = "/api/v1/dashboards/filter-options/"
QUALITY = "/api/v1/quality/summary/"
INTERRUPTIONS = "/api/v1/interruptions/summary/"
EXPORT = "/api/v1/export/home/"
PAUSE_AT = datetime(2026, 6, 2, 10, 22, tzinfo=UTC)


def _open(client, path, params=None):
    with (
        mock.patch("apps.oee.dashboard.timezone.now", return_value=AS_OF),
        mock.patch("apps.oee.overview.timezone.now", return_value=AS_OF),
        mock.patch("apps.oee.assemble.timezone.now", return_value=AS_OF),
    ):
        return client.get(path, params or {})


def _output(body):
    return body["totals"]["counts"]["output"]


@pytest.fixture
def operator(make_user):
    return Actor(make_user("filter-op", "operator"))


@pytest.fixture
def world(job, operator):
    """Two running jobs on two workstations, ten units and four units."""

    site = job.site
    family = ProductFamily.objects.create(site=site, code="FAM", name="Widgets")
    other = ProductFamily.objects.create(site=site, code="OTHER", name="Unused")
    job.product.family = family
    job.product.save(update_fields=["family"])
    product_b = Product.objects.create(
        site=site, code="P2", name="Product 2", family=family)
    operation_b = Operation.objects.create(site=site, code="OP20", name="Op 20")
    Product.objects.create(
        site=site, code="HIDDEN", name="Hidden", family=other, is_active=False)
    job_b = ProductionJob.objects.create(
        site=site, job_number="J2", product=product_b, operation=operation_b,
        cell=job.cell, quantity_mode="BATCH", planned_quantity=4)
    station_a = Station.objects.create(site=site, code="ST-A", name="Bench A")
    station_b = Station.objects.create(site=site, code="ST-B", name="Bench B")
    session_a = _run(operator, job, station_a, quantity=10, accept=10)
    _run(operator, job_b, station_b, quantity=4, accept=4)
    pause_job(
        actor=operator, idempotency_key=key(), session_id=session_a.id,
        occurred_at=PAUSE_AT, now=AS_OF)
    return {
        "family": family,
        "other": other,
        "product_a": job.product,
        "product_b": product_b,
        "operation_a": job.operation,
        "operation_b": operation_b,
        "job_a": job,
        "job_b": job_b,
    }


@pytest.mark.django_db
def test_each_filter_and_the_combination(api_client, make_user, world):
    login(api_client, make_user("filter-sup", "supervisor"))
    product_a = str(world["product_a"].id)
    product_b = str(world["product_b"].id)
    family = str(world["family"].id)
    other = str(world["other"].id)
    operation_b = str(world["operation_b"].id)

    assert _output(_open(api_client, HOME).json()) == 14

    only_a = _open(api_client, HOME, {"product_id": product_a}).json()
    assert _output(only_a) == 10
    assert only_a["filters"]["product_id"] == product_a
    assert only_a["empty_reason"] is None

    only_b = _open(api_client, HOME, {"product_id": product_b}).json()
    assert _output(only_b) == 4

    both = _open(api_client, HOME, {"product_family_id": family}).json()
    assert _output(both) == 14
    assert both["filters"]["product_family_id"] == family

    neither = _open(api_client, HOME, {"product_family_id": other}).json()
    assert _output(neither) == 0
    assert neither["empty_reason"] is None
    assert neither["totals"] is not None

    by_operation = _open(api_client, HOME, {"operation_id": operation_b}).json()
    assert _output(by_operation) == 4

    mismatch = _open(api_client, HOME, {
        "product_id": product_a, "operation_id": operation_b,
    }).json()
    assert _output(mismatch) == 0
    assert mismatch["empty_reason"] is None

    included = _open(api_client, HOME, {
        "date_from": "2026-06-02", "date_to": "2026-06-02",
    }).json()
    assert included["period"]["key"] == "custom"
    assert _output(included) == 14

    outside = _open(api_client, HOME, {
        "period": "today", "start": "2026-05-01", "end": "2026-05-02",
    }).json()
    assert outside["period"]["key"] == "custom"
    assert _output(outside) == 0

    month = _open(api_client, HOME, {"period": "last_30_days"}).json()
    assert month["period"]["key"] == "last_30_days"
    assert _output(month) == 14

    charts = _open(api_client, CHARTS, {"product_id": product_a}).json()
    assert charts["filters"]["product_id"] == product_a
    assert charts["empty_reason"] is None

    exported = api_client.get(EXPORT, {"format": "csv", "product_id": product_a})
    assert exported.status_code == 200, exported.content
    assert "text/csv" in exported["Content-Type"]


@pytest.mark.django_db
def test_invalid_ids_and_dates_are_rejected(api_client, make_user, world):
    login(api_client, make_user("filter-sup2", "supervisor"))
    missing = str(uuid.uuid4())

    assert_error(_open(api_client, HOME, {"product_id": "nope"}), 400, "validation_error")
    assert_error(
        _open(api_client, HOME, {"product_family_id": "nope"}), 400, "validation_error")
    assert_error(_open(api_client, HOME, {"operation_id": "nope"}), 400, "validation_error")
    assert_error(
        _open(api_client, HOME, {"date_from": "nope", "date_to": "2026-06-02"}),
        400, "validation_error")
    assert_error(
        _open(api_client, HOME, {"start": "2026-06-03", "end": "2026-06-01"}),
        400, "validation_error")
    assert_error(
        _open(api_client, HOME, {"start": "2026-06-01", "date_from": "2026-06-01",
                                 "end": "2026-06-02", "date_to": "2026-06-02"}),
        400, "validation_error")
    assert_error(_open(api_client, HOME, {"period": "custom"}), 400, "validation_error")
    assert_error(_open(api_client, OVERVIEW, {"start": "2026-06-02"}), 400, "validation_error")

    unknown = _open(api_client, HOME, {"product_id": missing}).json()
    assert unknown["empty_reason"] == "unknown_product"
    assert unknown["rows"] == []
    assert unknown["totals"] is None

    unknown_family = _open(api_client, HOME, {"product_family_id": missing}).json()
    assert unknown_family["empty_reason"] == "unknown_product_family"
    unknown_operation = _open(api_client, CHARTS, {"operation_id": missing}).json()
    assert unknown_operation["empty_reason"] == "unknown_operation"
    assert unknown_operation["trend"] == [] or all(
        point["oee"]["numerator"] is None for point in unknown_operation["trend"])

    overview = _open(api_client, OVERVIEW, {"product_id": missing, "period": "today"}).json()
    assert overview["empty_reason"] == "unknown_product"
    assert overview["site"]["counts"]["processed"] is None


@pytest.mark.django_db
def test_overview_live_quality_and_interruptions_follow_the_filter(
        api_client, make_user, world):
    product_a = str(world["product_a"].id)
    product_b = str(world["product_b"].id)

    login(api_client, make_user("filter-sup3", "supervisor"))
    overview = _open(api_client, OVERVIEW, {
        "period": "today", "product_id": product_a,
    }).json()
    assert overview["site"]["counts"]["processed"] == 10
    assert overview["filters"]["product_id"] == product_a
    assert overview["empty_reason"] is None

    live = _open(api_client, LIVE, {"product_id": product_b}).json()
    numbers = {row["job_number"] for row in live["rows"]}
    assert "J2" in numbers
    assert "J1" not in numbers

    quality_a = api_client.get(QUALITY, {"product_id": product_a}).json()
    quality_b = api_client.get(QUALITY, {"product_id": product_b}).json()
    assert quality_a["processed"] == 10
    assert quality_b["processed"] == 4
    family = api_client.get(QUALITY, {"product_family_id": str(world["family"].id)}).json()
    assert family["processed"] == 14

    pauses_a = api_client.get(INTERRUPTIONS, {"product_id": product_a}).json()
    pauses_b = api_client.get(INTERRUPTIONS, {"product_id": product_b}).json()
    assert pauses_a["interruption_seconds"] > 0
    assert pauses_b["interruption_seconds"] == 0

    dated = api_client.get(QUALITY, {
        "product_id": product_a, "date_from": "2026-06-02", "date_to": "2026-06-02",
    }).json()
    assert dated["processed"] == 10
    missed = api_client.get(QUALITY, {
        "date_from": "2026-05-01", "date_to": "2026-05-01",
    }).json()
    assert missed["processed"] == 0
    assert_error(
        api_client.get(QUALITY, {"from": "2026-06-02T00:00:00Z", "date_from": "2026-06-01"}),
        400, "validation_error")


@pytest.mark.django_db
def test_filter_options_are_three_lookups_for_dashboard_readers(
        api_client, make_user, world):
    assert_error(api_client.get(OPTIONS), 401, "not_authenticated")
    login(api_client, make_user("filter-op2", "operator"))
    assert_error(api_client.get(OPTIONS), 403, "permission_denied")
    login(api_client, make_user("filter-reporting", "reporting"))

    def listed():
        with CaptureQueriesContext(connection) as captured:
            response = api_client.get(OPTIONS)
        assert response.status_code == 200, response.content
        return response.json(), len(captured)

    body, queries = listed()
    codes = {row["code"] for row in body["product_families"]}
    assert codes == {"FAM", "OTHER"}
    products = {row["code"]: row["product_family_id"] for row in body["products"]}
    assert products["P1"] == str(world["family"].id)
    assert products["P2"] == str(world["family"].id)
    assert "HIDDEN" not in products
    assert {row["code"] for row in body["operations"]} >= {"OP10", "OP20"}

    Product.objects.create(
        site=world["product_a"].site, code="P3", name="Product 3", family=world["family"])
    again, again_queries = listed()
    assert {row["code"] for row in again["products"]} >= {"P1", "P2", "P3"}
    assert again_queries == queries
    assert queries <= 12
