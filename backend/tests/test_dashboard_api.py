"""Home and dashboard reads. Figures come from the OEE engine or from recorded counts."""

import uuid
from datetime import UTC, datetime, time
from decimal import Decimal
from unittest import mock

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from apps.jobs.actor import Actor
from apps.jobs.models import ProductionJob
from apps.masterdata.models import Department, Product, ReasonCode, Site, Station

from .test_api_auth import assert_error
from .test_calendar import _assign, _shift
from .test_learning import key
from .test_oee_api import AS_OF, QUANTITY_AT, _run, _standard
from .test_production_api import login

HOME = "/api/v1/dashboards/home/"
CHARTS = "/api/v1/dashboards/charts/"
LIVE = "/api/v1/dashboards/live/"


@pytest.fixture
def station(site):
    return Station.objects.create(site=site, code="ST-OEE", name="OEE bench")


@pytest.fixture
def operator(make_user):
    return Actor(make_user("dash-actor", "operator"))


def _open(client, path, params=None, as_of=AS_OF):
    with (
        mock.patch("apps.oee.dashboard.timezone.now", return_value=as_of),
        mock.patch("apps.oee.assemble.timezone.now", return_value=as_of),
    ):
        return client.get(path, params or {})


def _calendar(site, station):
    shift = _shift(site, station.code, time(8, 0), time(16, 0))
    _assign(site, shift, station.code, workstation=station)


def _attach(site, job, station, code, name):
    department = Department.objects.create(site=site, code=code, name=name)
    cell = job.cell
    cell.department = department
    cell.code = f"{code}-A"
    cell.name = f"{name} line"
    cell.save()
    station.cell = cell
    station.save()
    return department, cell


def _factors_match(dashboard_factor, engine_factor):
    for field in ("available", "numerator", "denominator", "reason"):
        assert dashboard_factor[field] == engine_factor[field], field


@pytest.mark.django_db
def test_home_is_supervisor_only(api_client, make_user, site):
    assert_error(api_client.get(HOME), 401, "not_authenticated")
    assert_error(api_client.get(CHARTS), 401, "not_authenticated")
    assert_error(api_client.get(LIVE), 401, "not_authenticated")
    login(api_client, make_user("dash-op", "operator"))
    assert_error(api_client.get(HOME), 403, "permission_denied")
    assert_error(api_client.get(CHARTS), 403, "permission_denied")
    assert_error(api_client.get(LIVE), 403, "permission_denied")
    login(api_client, make_user("dash-rep", "reporting"))
    assert_error(api_client.get(HOME), 403, "permission_denied")
    login(api_client, make_user("dash-sup", "supervisor"))
    response = _open(api_client, HOME)
    assert response.status_code == 200, response.content
    assert_error(api_client.post(HOME, {}, format="json"), 405, "method_not_allowed")


@pytest.mark.django_db
def test_unknown_filters_are_empty_and_not_zero_output(api_client, make_user, site):
    login(api_client, make_user("dash-sup2", "supervisor"))
    missing = uuid.uuid4()
    body = _open(api_client, HOME, {"department": str(missing)}).json()
    assert body["empty_reason"] == "unknown_department"
    assert body["rows"] == []
    assert body["totals"] is None
    assert body["summary"] is None
    assert body["hierarchy"] is None
    assert body["hourly"]["points"] == []
    assert "output" not in str(body["rows"])
    area = _open(api_client, HOME, {"area": str(missing)}).json()
    assert area["empty_reason"] == "unknown_area"
    assert area["totals"] is None
    charts = _open(api_client, CHARTS, {"workstation": str(missing)}).json()
    assert charts["empty_reason"] == "unknown_workstation"
    assert charts["trend"] == [] or all(
        point["oee"]["numerator"] is None for point in charts["trend"])
    assert_error(_open(api_client, HOME, {"period": "week"}), 400, "validation_error")
    assert_error(_open(api_client, HOME, {"product": "widget"}), 400, "validation_error")


@pytest.mark.django_db
def test_one_station_matches_the_engine_and_a_gap_does_not_become_zero(
        api_client, make_user, operator, job, station):
    department, cell = _attach(job.site, job, station, "CUT", "Cutting")
    _calendar(job.site, station)
    _standard(job, operator.user, cycle_ms=120_000, effective=datetime(2026, 6, 1, tzinfo=UTC))
    _run(operator, job, station)
    loose = Station.objects.create(site=job.site, code="LOOSE", name="Loose tablet")
    login(api_client, make_user("dash-sup3", "supervisor"))

    body = _open(api_client, HOME).json()
    assert body["level"] == "department"
    names = {row["name"]: row for row in body["rows"]}
    assert set(names) == {"Cutting", "No department"}
    assert names["No department"]["unassigned"] is True
    cutting = names["Cutting"]
    engine = _open(api_client, f"/api/v1/oee/workstations/{station.id}/", {
        "start": body["period"]["start"], "end": body["period"]["end"]}).json()
    for name in ("availability", "performance", "quality", "oee"):
        _factors_match(cutting[name], engine[name])
    assert cutting["counts"]["output"] == 10
    assert engine["progress"]["done"] == 7
    assert engine["progress"]["remaining"] == (
        engine["progress"]["planned"] - engine["progress"]["done"])
    assert cutting["oee"]["available"] is True
    assert cutting["oee"]["numerator"] not in (None, 0)

    none = _open(api_client, HOME, {"department": "none", "area": "none"}).json()
    assert none["level"] == "workstation"
    assert [row["code"] for row in none["rows"]] == ["LOOSE"]
    assert none["rows"][0]["workstation"]["cell"] is None
    assert none["rows"][0]["oee"]["available"] is False
    assert none["rows"][0]["oee"]["numerator"] is None

    drilled = _open(api_client, HOME, {
        "department": str(department.id), "area": str(cell.id)}).json()
    assert drilled["level"] == "workstation"
    bench = drilled["rows"][0]
    for name in ("availability", "performance", "quality", "oee"):
        _factors_match(bench[name], engine[name])
    assert bench["workstation"]["id"] == str(station.id)

    Station.objects.create(site=job.site, code="GAP", name="Gap bench", cell=cell)
    grouped = _open(api_client, HOME, {"department": str(department.id)}).json()
    area = grouped["rows"][0]
    assert area["workstations"] == 2
    assert area["oee"]["available"] is False
    assert area["oee"]["numerator"] is None
    assert area["oee"]["reason"] == "no_planned_production_time"
    assert area["counts"]["output"] == 10
    own = _open(api_client, HOME, {
        "department": str(department.id), "area": str(cell.id)}).json()
    by_code = {row["code"]: row for row in own["rows"]}
    assert by_code["GAP"]["oee"]["available"] is False
    assert by_code[station.code]["oee"]["available"] is True
    _factors_match(by_code[station.code]["oee"], engine["oee"])
    assert loose.code == "LOOSE"


@pytest.mark.django_db
def test_a_missing_standard_has_no_performance_or_oee_percentage(
        api_client, make_user, operator, job, station):
    _attach(job.site, job, station, "FIN", "Finishing")
    _calendar(job.site, station)
    _run(operator, job, station, accept=0)
    login(api_client, make_user("dash-sup4", "supervisor"))
    row = _open(api_client, HOME).json()["rows"][0]
    assert row["performance"]["available"] is False
    assert row["performance"]["reason"] == "no_approved_standard"
    assert row["performance"]["numerator"] is None
    assert row["oee"]["available"] is False
    assert row["oee"]["numerator"] is None
    assert row["counts"]["output"] == 10


@pytest.mark.django_db
def test_costs_are_computed_or_no_cost_set(api_client, make_user, operator, job, station):
    from apps.jobs.services import pause_job, resume_job
    from apps.quality.services import record_disposition

    _attach(job.site, job, station, "COST", "Costing")
    _calendar(job.site, station)
    _standard(job, operator.user, cycle_ms=120_000, effective=datetime(2026, 6, 1, tzinfo=UTC))
    _run(operator, job, station, accept=10)
    scrap = ReasonCode.objects.create(
        site=job.site, kind="SCRAP", code="DMG", name="Damaged",
        operator_selectable=True, applies_to=["FIRST_PASS_SCRAP"])
    record_disposition(
        command="scrap", actor=operator, idempotency_key=key(), job_id=job.id,
        station_id=station.id, quantity=2, reason_id=scrap.id,
        occurred_at=QUANTITY_AT, now=AS_OF)
    login(api_client, make_user("dash-sup5", "supervisor"))

    bare = _open(api_client, HOME).json()["rows"][0]["costs"]
    for name in ("output_value", "scrap_cost", "downtime_cost", "potential_sales"):
        assert bare[name]["available"] is False
        assert bare[name]["reason"] == "no_cost_set"
        assert bare[name]["amount"] is None

    job.product.unit_cost = Decimal("2.5000")
    job.product.selling_price = Decimal("4.0000")
    job.product.save(update_fields=["unit_cost", "selling_price"])
    station.labour_cost_per_hour = Decimal("36.0000")
    station.save(update_fields=["labour_cost_per_hour"])
    priced = _open(api_client, HOME).json()["rows"][0]["costs"]
    assert priced["output_value"]["amount"] == "25.0000"
    assert priced["scrap_cost"]["amount"] == "5.0000"
    assert priced["potential_sales"]["amount"] == "40.0000"
    assert priced["downtime_cost"]["amount"] == "0.0000"

    later = datetime(2026, 6, 2, 10, 40, tzinfo=UTC)
    session_id = job.sessions.get().id
    pause_job(
        actor=operator, idempotency_key=key(), session_id=session_id,
        occurred_at=datetime(2026, 6, 2, 10, 21, tzinfo=UTC), now=later)
    resume_job(
        actor=operator, idempotency_key=key(), session_id=session_id,
        occurred_at=datetime(2026, 6, 2, 10, 31, tzinfo=UTC), now=later)
    paused = _open(api_client, HOME, as_of=later).json()["rows"][0]
    assert paused["costs"]["downtime_cost"]["amount"] == "6.0000"
    assert paused["counts"]["downtime_seconds"] == 600

    station.labour_cost_per_hour = None
    station.save(update_fields=["labour_cost_per_hour"])
    withheld = _open(api_client, HOME, as_of=later).json()["rows"][0]["costs"]["downtime_cost"]
    assert withheld["available"] is False
    assert withheld["reason"] == "no_cost_set"
    assert withheld["amount"] is None

    charts = _open(api_client, CHARTS, {"workstation": str(station.id)}, as_of=later).json()
    engine = _open(api_client, f"/api/v1/oee/workstations/{station.id}/", {
        "start": charts["period"]["start"], "end": charts["period"]["end"]}, as_of=later).json()
    verified = engine["availability"]["verified_loss_minutes"]
    assert charts["losses"]["verified_loss_minutes"] == verified
    assert charts["losses"]["unverified_downtime_minutes"] == engine["unverified_downtime_minutes"]
    assert charts["losses"]["downtime_by_reason"][0]["seconds"] == 600
    assert charts["losses"]["scrap_by_reason"][0]["quantity"] == 2
    quiet = next(point for point in charts["trend"] if point["label"] == "00:00")
    assert quiet["oee"]["available"] is False
    assert quiet["oee"]["numerator"] is None


@pytest.mark.django_db
def test_live_state_has_no_oee(api_client, make_user, operator, job, station):
    _run(operator, job, station)
    login(api_client, make_user("dash-sup6", "supervisor"))
    body = api_client.get(LIVE).json()
    keys = set()

    def walk(value):
        if isinstance(value, dict):
            keys.update(value)
            for child in value.values():
                walk(child)
        elif isinstance(value, list):
            for child in value:
                walk(child)

    walk(body)
    assert "oee" not in keys
    assert "availability" not in keys
    row = body["rows"][0]
    assert row["job_number"] == job.job_number
    assert row["processed"] == 10
    assert row["session_state"] == "ACTIVE"


@pytest.mark.django_db
def test_zero_money_is_rejected_and_blank_is_kept(site, job):
    product = job.product
    product.unit_cost = Decimal("0")
    with pytest.raises(ValidationError):
        product.full_clean()
    product.unit_cost = None
    product.selling_price = Decimal("-1")
    with pytest.raises(ValidationError):
        product.full_clean()
    with pytest.raises(IntegrityError), transaction.atomic():
        Product.objects.create(site=site, code="ZERO", name="Zero", unit_cost=Decimal("0"))
    with pytest.raises(IntegrityError), transaction.atomic():
        Site.objects.filter(pk=site.pk).update(labour_cost_per_hour=Decimal("0"))
    with pytest.raises(IntegrityError), transaction.atomic():
        Station.objects.create(
            site=site, code="ST-ZERO", name="Zero rate", labour_cost_per_hour=Decimal("-2"))
    blank = Product.objects.create(site=site, code="BLANK", name="Blank cost")
    assert blank.unit_cost is None
    assert blank.selling_price is None
    assert site.labour_cost_per_hour is None


@pytest.mark.django_db
def test_catalogue_does_not_expose_costs(api_client, make_user, job):
    job.product.unit_cost = Decimal("2.5000")
    job.product.selling_price = Decimal("9.0000")
    job.product.save(update_fields=["unit_cost", "selling_price"])
    login(api_client, make_user("dash-op2", "operator"))
    response = api_client.get("/api/v1/products/")
    assert response.status_code == 200
    text = response.content.decode()
    assert "unit_cost" not in text
    assert "selling_price" not in text
    assert "2.5000" not in text
    assert "9.0000" not in text


@pytest.mark.django_db
def test_a_second_department_stays_out_of_the_drill(api_client, make_user, site, job, station):
    first, _cell = _attach(site, job, station, "ONE", "One")
    other = Department.objects.create(site=site, code="TWO", name="Two")
    other_cell = job.cell.__class__.objects.create(
        site=site, code="TWO-A", name="Two line", department=other)
    Station.objects.create(site=site, code="ST-TWO", name="Two bench", cell=other_cell)
    ProductionJob.objects.create(
        site=site, job_number="J2", product=job.product, operation=job.operation,
        cell=other_cell, quantity_mode="BATCH", planned_quantity=1)
    login(api_client, make_user("dash-sup7", "supervisor"))
    body = _open(api_client, HOME, {"department": str(first.id)}).json()
    assert [row["name"] for row in body["rows"]] == [f"{first.name} line"]
    assert body["rows"][0]["workstations"] == 1
