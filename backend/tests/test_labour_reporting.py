"""Labour productivity and unit cost. These minutes are not an OEE figure."""

import csv
import io
import uuid
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

import pytest
from django.contrib.auth.models import Group
from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.accounts.roles import ALL_ROLES
from apps.calendar.models import Shift
from apps.events.models import ProductionEvent
from apps.jobs.models import ProductionJob
from apps.masterdata.models import Operation, Product, ProductFamily, Station
from apps.participation.models import ParticipationInterval
from apps.quality.policy import GOOD_BY_DEFAULT, GOOD_BY_DEFAULT_VERSION, ensure_original_policy
from apps.reporting.labour import labour_report

from .test_api_auth import assert_error

URL = "/api/v1/reporting/labour/"
CSV_URL = "/api/v1/reporting/labour/export.csv"
DAY = [1, 2, 3, 4, 5, 6, 7]
OPEN = date(2026, 1, 1)
AT = datetime(2026, 1, 13, 10, 0, tzinfo=UTC)


def _ensure_roles():
    for role in ALL_ROLES:
        Group.objects.get_or_create(name=role.value)


def _shift(site):
    return Shift.objects.create(
        site=site, name="Days", local_start=time(6, 0), local_end=time(14, 0),
        effective_from=OPEN, working_days=DAY)


def _station(site, code, rate=None):
    return Station.objects.create(
        site=site, code=code, name=code, labour_cost_per_hour=rate)


def _job(site, number, product, operation, policy=None):
    fields = {
        "site": site, "job_number": number, "product": product, "operation": operation,
        "quantity_mode": "BATCH", "planned_quantity": 10,
    }
    if policy is not None:
        fields["quality_policy"] = policy
    return ProductionJob.objects.create(**fields)


def _interval(operator, shift, station, job, start, end, quality="CONFIRMED"):
    return ParticipationInterval.objects.create(
        operator=operator, scheduled_shift=shift, workstation=station, job=job,
        started_at=start, ended_at=end, data_quality=quality)


def _quantity(site, job, station, category, quantity, at):
    event_type = {
        "PROCESSED": "QUANTITY_RECORDED",
        "FIRST_PASS_GOOD": "FIRST_PASS_ACCEPTED",
        "FIRST_PASS_SCRAP": "SCRAP_RECORDED",
        "REWORK_SCRAP": "SCRAP_RECORDED",
        "REWORK_REQUIRED": "REWORK_RECORDED",
        "REWORK_ACCEPTED": "REWORK_RECORDED",
    }[category]
    return ProductionEvent.objects.create(
        idempotency_key=uuid.uuid4().hex,
        request_fingerprint="a" * 64,
        event_type=event_type,
        occurred_at=at,
        source="OPERATOR_UI",
        site=site,
        station=station,
        job=job,
        product=job.product,
        operation=job.operation,
        quantity=quantity,
        quantity_category=category,
        payload={},
    )


def _summary(api_client, **params):
    response = api_client.get(URL, params)
    assert response.status_code == 200, response.content
    return response.json()


@pytest.fixture
def ready(site, make_user):
    _ensure_roles()
    explicit = ensure_original_policy()
    family = ProductFamily.objects.create(site=site, code="FAM", name="Widgets")
    other_family = ProductFamily.objects.create(site=site, code="OTHER", name="Other")
    product = Product.objects.create(
        site=site, code="P1", name="Product 1", family=family, unit_cost=Decimal("2.5000"))
    other = Product.objects.create(
        site=site, code="P2", name="Product 2", family=other_family, unit_cost=Decimal("9.0000"))
    operation = Operation.objects.create(site=site, code="OP10", name="Op 10")
    other_operation = Operation.objects.create(site=site, code="OP20", name="Op 20")
    bench = _station(site, "ST-01", Decimal("36"))
    other_bench = _station(site, "ST-02")
    shift = _shift(site)
    job = _job(site, "J1", product, operation, explicit)
    other_job = _job(site, "J2", other, other_operation, explicit)
    alice = make_user("alice", "operator")
    bob = make_user("bob", "operator")
    return {
        "explicit": explicit,
        "family": family,
        "product": product,
        "other": other,
        "operation": operation,
        "bench": bench,
        "other_bench": other_bench,
        "shift": shift,
        "job": job,
        "other_job": other_job,
        "alice": alice,
        "bob": bob,
    }


@pytest.mark.django_db
def test_two_operators_good_units_and_unit_cost(api_client, site, ready, make_user):
    start = AT
    end = AT + timedelta(minutes=30)
    _interval(ready["alice"], ready["shift"], ready["bench"], ready["job"], start, end)
    _interval(ready["bob"], ready["shift"], ready["bench"], ready["job"], start, end)
    _quantity(site, ready["job"], ready["bench"], "PROCESSED", 10, start + timedelta(minutes=10))
    _quantity(site, ready["job"], ready["bench"], "FIRST_PASS_GOOD", 8,
              start + timedelta(minutes=11))
    _quantity(site, ready["job"], ready["bench"], "FIRST_PASS_SCRAP", 1,
              start + timedelta(minutes=12))
    _quantity(site, ready["job"], ready["bench"], "REWORK_REQUIRED", 1,
              start + timedelta(minutes=13))
    _quantity(site, ready["job"], ready["bench"], "REWORK_ACCEPTED", 1,
              start + timedelta(minutes=14))
    api_client.force_login(make_user("sup", "supervisor"))
    body = _summary(api_client, **{"from": "2026-01-13T10:00:00Z", "to": "2026-01-13T10:30:00Z"})
    summary = body["summary"]
    assert summary["labour_minutes"] == "60.0000"
    assert summary["elapsed_minutes"] == "30.0000"
    assert summary["good_units"] == 9
    assert summary["scrap_units"] == 1
    assert summary["rework_units"] == 1
    assert summary["scrap_rework_units"] == 2
    assert summary["units_per_labour_hour"]["value"] == "9.0000"
    assert summary["labour_minutes_per_good_unit"]["value"] == "6.6667"
    assert summary["labour_cost"]["amount"] == "36.0000"
    assert summary["material_cost"]["amount"] == "22.5000"
    assert summary["labour_unit_cost"]["amount"] == "4.0000"
    assert summary["material_unit_cost"]["amount"] == "2.5000"
    assert summary["total_unit_cost"]["amount"] == "6.5000"
    assert body["by_workstation"][0]["workstation"]["code"] == "ST-01"
    assert body["by_product_operation"][0]["product"]["code"] == "P1"
    assert body["by_product_operation"][0]["operation"]["code"] == "OP10"
    assert body["by_job"][0]["job"]["job_number"] == "J1"
    assert "oee" not in str(body["definition"]).lower()
    text = str(body["notes"]).lower()
    assert "not an oee figure" in text


@pytest.mark.django_db
def test_one_operator_overlap_counts_once_in_the_summary(api_client, site, ready, make_user):
    start = AT
    end = AT + timedelta(minutes=30)
    _interval(ready["alice"], ready["shift"], ready["bench"], ready["job"], start, end)
    _interval(ready["alice"], ready["shift"], ready["other_bench"], ready["other_job"], start, end)
    api_client.force_login(make_user("sup-overlap", "supervisor"))
    body = _summary(api_client, **{"from": "2026-01-13", "to": "2026-01-13"})
    assert body["summary"]["labour_minutes"] == "30.0000"
    assert body["summary"]["elapsed_minutes"] == "30.0000"
    by_job = {row["job"]["job_number"]: row["metrics"]["labour_minutes"] for row in body["by_job"]}
    assert by_job == {"J1": "30.0000", "J2": "30.0000"}


@pytest.mark.django_db
def test_window_clips_participation_and_ignores_shift_time_without_a_job(
        api_client, site, ready, make_user):
    _interval(ready["alice"], ready["shift"], ready["bench"], ready["job"],
              AT, AT + timedelta(hours=2))
    _interval(ready["bob"], ready["shift"], ready["bench"], None,
              AT, AT + timedelta(hours=2))
    api_client.force_login(make_user("sup-clip", "supervisor"))
    body = _summary(
        api_client, **{"from": "2026-01-13T11:00:00Z", "to": "2026-01-13T12:00:00Z"})
    assert body["summary"]["labour_minutes"] == "60.0000"
    assert body["window"]["from"].startswith("2026-01-13T11:00:00")
    assert body["window"]["to"].startswith("2026-01-13T12:00:00")


@pytest.mark.django_db
def test_open_interval_is_clipped_to_now(site, ready):
    now = datetime(2026, 1, 13, 10, 30, tzinfo=UTC)
    _interval(ready["alice"], ready["shift"], ready["bench"], ready["job"], AT, None)
    body = labour_report(site=site, start=AT, end=now + timedelta(hours=1), now=now)
    assert body["summary"]["labour_minutes"] == "30.0000"
    assert body["summary"]["open_intervals"] == 1


@pytest.mark.django_db
def test_good_by_default_and_missing_rate_or_catalogue_cost(api_client, site, ready, make_user):
    from apps.quality.models import QualityPolicy

    policy = QualityPolicy.objects.create(
        code=GOOD_BY_DEFAULT, version=GOOD_BY_DEFAULT_VERSION,
        effective_at=datetime(2026, 6, 1, tzinfo=UTC))
    job = _job(site, "J-GBD", ready["product"], ready["operation"], policy)
    ready["product"].unit_cost = None
    ready["product"].save(update_fields=["unit_cost"])
    ready["bench"].labour_cost_per_hour = None
    ready["bench"].save(update_fields=["labour_cost_per_hour"])
    start = AT
    _interval(ready["alice"], ready["shift"], ready["bench"], job,
              start, start + timedelta(hours=1))
    _quantity(site, job, ready["bench"], "PROCESSED", 10, start + timedelta(minutes=5))
    _quantity(site, job, ready["bench"], "FIRST_PASS_SCRAP", 2, start + timedelta(minutes=6))
    api_client.force_login(make_user("sup-gbd", "supervisor"))
    body = _summary(api_client, **{"from": "2026-01-13T10:00:00Z", "to": "2026-01-13T12:00:00Z"})
    summary = body["summary"]
    assert summary["good_units"] == 8
    assert summary["scrap_units"] == 2
    assert summary["rework_units"] == 0
    assert summary["labour_minutes"] == "60.0000"
    assert summary["units_per_labour_hour"]["value"] == "8.0000"
    assert summary["labour_minutes_per_good_unit"]["value"] == "7.5000"
    assert summary["labour_cost"]["available"] is False
    assert summary["labour_cost"]["amount"] is None
    assert summary["labour_cost"]["reason"] == "no_cost_set"
    assert summary["material_cost"]["reason"] == "no_cost_set"
    assert summary["total_unit_cost"]["amount"] is None
    assert summary["total_unit_cost"]["reason"] == "no_cost_set"


@pytest.mark.django_db
def test_catalogue_cost_without_a_labour_rate_still_prices_material(
        api_client, site, ready, make_user):
    ready["bench"].labour_cost_per_hour = None
    ready["bench"].save(update_fields=["labour_cost_per_hour"])
    site.labour_cost_per_hour = None
    site.save(update_fields=["labour_cost_per_hour"])
    start = AT
    _interval(ready["alice"], ready["shift"], ready["bench"], ready["job"],
              start, start + timedelta(minutes=30))
    _quantity(site, ready["job"], ready["bench"], "PROCESSED", 4, start)
    _quantity(site, ready["job"], ready["bench"], "FIRST_PASS_GOOD", 4, start)
    api_client.force_login(make_user("sup-price", "administrator"))
    body = _summary(api_client, **{"from": "2026-01-13", "to": "2026-01-13"})
    assert body["summary"]["material_cost"]["amount"] == "10.0000"
    assert body["summary"]["material_unit_cost"]["amount"] == "2.5000"
    assert body["summary"]["labour_cost"]["reason"] == "no_cost_set"
    assert body["summary"]["labour_unit_cost"]["amount"] is None
    assert body["summary"]["total_unit_cost"]["reason"] == "no_cost_set"


@pytest.mark.django_db
def test_unbalanced_quality_does_not_invent_good_units(api_client, site, ready, make_user):
    start = AT
    _interval(ready["alice"], ready["shift"], ready["bench"], ready["job"],
              start, start + timedelta(minutes=30))
    _quantity(site, ready["job"], ready["bench"], "FIRST_PASS_SCRAP", 5, start)
    api_client.force_login(make_user("sup-bad", "supervisor"))
    body = _summary(api_client, **{"from": "2026-01-13", "to": "2026-01-13"})
    assert body["summary"]["good_units"] is None
    assert body["summary"]["good_units_reason"] == "quality_incomplete"
    assert body["summary"]["scrap_units"] == 5
    assert body["summary"]["units_per_labour_hour"]["reason"] == "quality_incomplete"
    assert body["summary"]["material_cost"]["amount"] is None


@pytest.mark.django_db
def test_unclassified_explicit_units_are_not_good(api_client, site, ready, make_user):
    start = AT
    _interval(ready["alice"], ready["shift"], ready["bench"], ready["job"],
              start, start + timedelta(hours=1))
    _quantity(site, ready["job"], ready["bench"], "PROCESSED", 4, start)
    api_client.force_login(make_user("sup-plain", "supervisor"))
    body = _summary(api_client, **{"from": "2026-01-13", "to": "2026-01-13"})
    assert body["summary"]["good_units"] == 0
    assert body["summary"]["units_per_labour_hour"]["value"] == "0.0000"
    assert body["summary"]["labour_minutes_per_good_unit"]["reason"] == "no_good_units"


@pytest.mark.django_db
def test_filters_narrow_workstation_product_family_operation_and_operator(
        api_client, site, ready, make_user):
    morning = AT
    afternoon = AT + timedelta(hours=2)
    _interval(ready["alice"], ready["shift"], ready["bench"], ready["job"],
              morning, morning + timedelta(minutes=30))
    _interval(ready["bob"], ready["shift"], ready["other_bench"], ready["other_job"],
              afternoon, afternoon + timedelta(minutes=30))
    _quantity(site, ready["job"], ready["bench"], "FIRST_PASS_GOOD", 3,
              morning + timedelta(minutes=5))
    _quantity(site, ready["job"], ready["bench"], "PROCESSED", 3, morning + timedelta(minutes=5))
    _quantity(site, ready["other_job"], ready["other_bench"], "FIRST_PASS_GOOD", 7,
              afternoon + timedelta(minutes=5))
    _quantity(site, ready["other_job"], ready["other_bench"], "PROCESSED", 7,
              afternoon + timedelta(minutes=5))
    api_client.force_login(make_user("sup-filter", "supervisor"))
    window = {"from": "2026-01-13", "to": "2026-01-13"}
    by_station = _summary(api_client, workstation_id=ready["bench"].id, **window)
    assert by_station["summary"]["labour_minutes"] == "30.0000"
    assert by_station["summary"]["good_units"] == 3
    assert [row["workstation"]["code"] for row in by_station["by_workstation"]] == ["ST-01"]

    by_family = _summary(api_client, product_family_id=ready["family"].id, **window)
    assert by_family["summary"]["good_units"] == 3
    assert [row["product"]["code"] for row in by_family["by_product_operation"]] == ["P1"]

    by_product = _summary(api_client, product_id=ready["other"].id, **window)
    assert by_product["summary"]["good_units"] == 7

    by_operation = _summary(api_client, operation_id=ready["operation"].id, **window)
    assert by_operation["summary"]["good_units"] == 3

    by_alice = _summary(api_client, operator_id=ready["alice"].id, **window)
    assert by_alice["summary"]["labour_minutes"] == "30.0000"
    assert by_alice["summary"]["good_units"] == 3
    by_bob = _summary(api_client, operator_id=ready["bob"].id, **window)
    assert by_bob["summary"]["good_units"] == 7

    by_site = _summary(api_client, site_id=site.id, **window)
    assert by_site["summary"]["labour_minutes"] == "60.0000"
    assert by_site["summary"]["good_units"] == 10


@pytest.mark.django_db
def test_empty_range_is_zero_labour_and_not_a_fake_rate(api_client, site, make_user):
    _ensure_roles()
    api_client.force_login(make_user("sup-empty", "supervisor"))
    body = _summary(api_client, **{"from": "2026-02-01", "to": "2026-02-01"})
    summary = body["summary"]
    assert summary["labour_minutes"] == "0.0000"
    assert summary["good_units"] == 0
    assert summary["scrap_units"] == 0
    assert summary["rework_units"] == 0
    assert summary["units_per_labour_hour"]["reason"] == "no_labour"
    assert summary["units_per_labour_hour"]["value"] is None
    assert summary["labour_cost"]["reason"] == "no_cost_set"
    assert body["by_workstation"] == []
    assert body["by_product_operation"] == []
    assert body["by_job"] == []
    assert body["scope_reason"] is None


@pytest.mark.django_db
def test_bad_window_unknown_filters_and_unknown_ids(api_client, site, make_user):
    _ensure_roles()
    api_client.force_login(make_user("sup-valid", "supervisor"))
    assert_error(
        api_client.get(URL, {"from": "2026-02-02", "to": "2026-02-01"}), 400, "validation_error")
    assert_error(api_client.get(URL, {"format": "xml"}), 400, "validation_error")
    assert_error(api_client.get(URL, {"workstation": "nope"}), 400, "validation_error")
    assert_error(api_client.get(URL, {"workstation_id": "not-a-uuid"}), 400, "validation_error")
    missing = _summary(api_client, workstation_id=uuid.uuid4())
    assert missing["scope_reason"] == "unknown_workstation"
    assert missing["summary"]["labour_minutes"] == "0.0000"
    assert missing["by_workstation"] == []
    assert_error(api_client.post(URL, {}, format="json"), 405, "method_not_allowed")


@pytest.mark.django_db
def test_csv_export_matches_the_json_read(api_client, site, ready, make_user):
    start = AT
    _interval(ready["alice"], ready["shift"], ready["bench"], ready["job"],
              start, start + timedelta(minutes=30))
    _quantity(site, ready["job"], ready["bench"], "PROCESSED", 2, start)
    _quantity(site, ready["job"], ready["bench"], "FIRST_PASS_GOOD", 2, start)
    api_client.force_login(make_user("sup-csv", "reporting"))
    params = {"from": "2026-01-13", "to": "2026-01-13"}
    exported = api_client.get(URL, {**params, "format": "csv"})
    assert exported.status_code == 200, exported.content
    assert exported["Content-Type"].startswith("text/csv")
    assert "shoestring-oee-labour.csv" in exported["Content-Disposition"]
    rows = list(csv.DictReader(io.StringIO(exported.content.decode("utf-8"))))
    summary = next(row for row in rows if row["section"] == "summary")
    assert summary["labour_minutes"] == "30.0000"
    assert summary["good_units"] == "2"
    assert summary["material_cost"] == "5.0000"
    station = next(row for row in rows if row["section"] == "workstation")
    assert station["workstation_code"] == "ST-01"
    path = api_client.get(CSV_URL, params)
    assert path.status_code == 200
    assert path.content == exported.content


@pytest.mark.django_db
def test_roles_match_the_reporting_readers(api_client, site, make_user):
    _ensure_roles()
    assert_error(api_client.get(URL), 401, "not_authenticated")
    api_client.force_login(make_user("plain", ))
    assert_error(api_client.get(URL), 403, "permission_denied")
    api_client.force_login(make_user("reader-operator", "operator"))
    for path in (URL, CSV_URL, f"{URL}?format=csv"):
        assert_error(api_client.get(path), 403, "permission_denied")
    for role in ("supervisor", "administrator", "reporting"):
        api_client.force_login(make_user(f"reader-{role}", role))
        response = api_client.get(URL, {"from": "2026-01-13", "to": "2026-01-13"})
        assert response.status_code == 200, (role, response.content)
        assert response.json()["dataset"] == "labour"
        assert api_client.get(CSV_URL).status_code == 200


@pytest.mark.django_db
def test_report_query_count_stays_flat(site, ready):
    start = AT
    for index in range(6):
        moment = start + timedelta(minutes=index)
        _interval(ready["alice"], ready["shift"], ready["bench"], ready["job"],
                  moment, moment + timedelta(minutes=1))
        _quantity(site, ready["job"], ready["bench"], "PROCESSED", 1, moment)
    with CaptureQueriesContext(connection) as captured:
        labour_report(
            site=site, start=start, end=start + timedelta(hours=2), now=start + timedelta(hours=3),
            workstation_id=ready["bench"].id)
    assert len(captured) <= 8, [query["sql"] for query in captured]
