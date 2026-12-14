"""Today's quality when a job is still open from an earlier day.

The workstation TODAY card used to pair every quality event in the window with
only the processed quantity recorded in that same window. Scrap entered today
for units processed yesterday, and a good-by-default rework that stores one
event for two counters, then looked like the records did not add up.
"""

from datetime import UTC, datetime, time
from unittest import mock

import pytest

from apps.events.models import ProductionEvent
from apps.jobs.actor import Actor
from apps.jobs.models import ProductionJob
from apps.jobs.services import record_quantity, start_job
from apps.masterdata.models import ReasonCode, Station
from apps.oee.assemble import workstation_parts
from apps.oee.dashboard import _shared_window
from apps.oee.overview import overview
from apps.quality.models import JobQuality
from apps.quality.policy import EXPLICIT, GOOD_BY_DEFAULT, select_policy
from apps.quality.services import record_disposition

from .test_calendar import _assign, _shift
from .test_learning import key
from .test_oee_api import _plan, _standard

NOW = datetime(2026, 6, 2, 12, 0, tzinfo=UTC)
YESTERDAY_START = datetime(2026, 6, 1, 9, 0, tzinfo=UTC)
YESTERDAY_QTY = datetime(2026, 6, 1, 10, 0, tzinfo=UTC)
TODAY_QTY = datetime(2026, 6, 2, 9, 0, tzinfo=UTC)
TODAY_SCRAP = datetime(2026, 6, 2, 9, 30, tzinfo=UTC)


@pytest.fixture
def station(site):
    return Station.objects.create(site=site, code="ST-WIN", name="Window bench")


@pytest.fixture
def operator(make_user):
    return Actor(make_user("win-op", "operator"))


def _days(site):
    shift = _shift(site, "Days", time(8, 0), time(16, 0))
    _assign(site, shift, "Site days")
    return shift


def _scrap_reason(job):
    return ReasonCode.objects.create(
        site_id=job.site_id, kind=ReasonCode.Kind.SCRAP, code="WIN-SCRAP",
        name="Window scrap", category="Material", operator_selectable=True,
        applies_to=["FIRST_PASS_SCRAP", "REWORK_SCRAP"])


def _rework_reason(job):
    return ReasonCode.objects.create(
        site_id=job.site_id, kind=ReasonCode.Kind.REWORK, code="WIN-REWORK",
        name="Window rework", category="Process", operator_selectable=True,
        applies_to=["REWORK_REQUIRED"])


def _use_policy(job, code):
    policy, _created = select_policy(code)
    job.quality_policy = policy
    job.save(update_fields=["quality_policy"])


def _today(station):
    with mock.patch("apps.oee.assemble.timezone.now", return_value=NOW):
        body = overview(period="today", department=None, area=None, now=NOW)
    return next(row for row in body["workstations"] if row["id"] == str(station.id))


def _parts(station):
    start, end = _shared_window(station.site, "today", NOW)
    with mock.patch("apps.oee.assemble.timezone.now", return_value=NOW):
        return workstation_parts(station.id, start, end)


@pytest.mark.django_db
def test_today_quality_counts_output_when_scrap_belongs_to_earlier_production(
        operator, job, station):
    _days(job.site)
    _use_policy(job, GOOD_BY_DEFAULT)
    _plan(job, 50)
    _standard(job, operator.user, cycle_ms=60_000, effective=YESTERDAY_START)
    session = start_job(
        actor=operator, idempotency_key=key(), job_id=job.id, station_id=station.id,
        occurred_at=YESTERDAY_START, now=NOW).session
    record_quantity(
        actor=operator, idempotency_key=key(), session_id=session.id,
        method="ADDITIONAL", value=20, occurred_at=YESTERDAY_QTY, now=NOW)
    record_quantity(
        actor=operator, idempotency_key=key(), session_id=session.id,
        method="ADDITIONAL", value=14, occurred_at=TODAY_QTY, now=NOW)
    record_disposition(
        command="scrap", actor=operator, idempotency_key=key(), job_id=job.id,
        station_id=station.id, quantity=18, reason_id=_scrap_reason(job).pk,
        occurred_at=TODAY_SCRAP, now=NOW)

    counts = _parts(station)["quality"]
    assert counts.processed == 14
    assert counts.first_pass_scrap == 0
    assert counts.rework_required == 0
    row = _today(station)
    assert row["quality"]["available"] is True
    assert row["quality"]["numerator"] == 1
    assert row["quality"]["denominator"] == 1
    assert row["quality"]["reason"] is None
    assert row["availability"]["available"] is True
    assert row["performance"]["available"] is True
    assert row["oee"]["available"] is True
    assert row["oee"]["reason"] is None


@pytest.mark.django_db
def test_today_quality_reconstructs_good_by_default_rework(operator, job, station):
    _days(job.site)
    _use_policy(job, GOOD_BY_DEFAULT)
    _plan(job, 20)
    session = start_job(
        actor=operator, idempotency_key=key(), job_id=job.id, station_id=station.id,
        occurred_at=TODAY_QTY, now=NOW).session
    record_quantity(
        actor=operator, idempotency_key=key(), session_id=session.id,
        method="ADDITIONAL", value=10, occurred_at=TODAY_QTY, now=NOW)
    record_disposition(
        command="rework_completed", actor=operator, idempotency_key=key(),
        job_id=job.id, station_id=station.id, quantity=2, reason_id=_rework_reason(job).pk,
        occurred_at=TODAY_SCRAP, now=NOW)

    counts = _parts(station)["quality"]
    assert counts.processed == 10
    assert counts.rework_required == 2
    assert counts.rework_accepted == 2
    row = _today(station)
    assert row["quality"]["available"] is True
    assert row["quality"]["numerator"] == 4
    assert row["quality"]["denominator"] == 5
    assert row["quality"]["reason"] != "quality_invalid"


@pytest.mark.django_db
def test_explicit_good_declared_today_does_not_exceed_todays_processed(
        operator, job, station):
    _days(job.site)
    policy, _created = select_policy(EXPLICIT)
    explicit = ProductionJob.objects.create(
        site=job.site, job_number="J-EX", product=job.product, operation=job.operation,
        cell=job.cell, quantity_mode="BATCH", planned_quantity=50, quality_policy=policy)
    session = start_job(
        actor=operator, idempotency_key=key(), job_id=explicit.id, station_id=station.id,
        occurred_at=YESTERDAY_START, now=NOW).session
    record_quantity(
        actor=operator, idempotency_key=key(), session_id=session.id,
        method="ADDITIONAL", value=10, occurred_at=YESTERDAY_QTY, now=NOW)
    record_quantity(
        actor=operator, idempotency_key=key(), session_id=session.id,
        method="ADDITIONAL", value=4, occurred_at=TODAY_QTY, now=NOW)
    record_disposition(
        command="first_pass_accepted", actor=operator, idempotency_key=key(),
        job_id=explicit.id, station_id=station.id, quantity=14,
        occurred_at=TODAY_SCRAP, now=NOW)

    counts = _parts(station)["quality"]
    assert counts.processed == 4
    assert counts.first_pass_good == 4
    row = _today(station)
    assert row["quality"]["available"] is True
    assert row["quality"]["numerator"] == 1
    assert row["quality"]["denominator"] == 1


@pytest.mark.django_db
def test_impossible_quality_names_the_job_and_the_numbers(operator, job, station):
    _days(job.site)
    _plan(job, 20)
    _standard(job, operator.user, cycle_ms=60_000, effective=TODAY_QTY)
    session = start_job(
        actor=operator, idempotency_key=key(), job_id=job.id, station_id=station.id,
        occurred_at=TODAY_QTY, now=NOW).session
    record_quantity(
        actor=operator, idempotency_key=key(), session_id=session.id,
        method="ADDITIONAL", value=10, occurred_at=TODAY_QTY, now=NOW)
    stored = JobQuality.objects.get(job_id=job.id)
    stored.first_pass_good = 12
    stored.save(update_fields=["first_pass_good"])

    row = _today(station)
    note = row["quality"]["reason_label"]
    assert row["quality"]["available"] is False
    assert row["quality"]["reason"] == "quality_invalid"
    assert "Job J1" in note
    assert "10 processed" in note
    assert "12 first-pass good" in note
    assert "Fix the quality records on job J1." in note
    assert row["availability"]["available"] is True
    assert row["performance"]["available"] is True
    assert row["oee"]["available"] is False
    assert row["oee"]["reason_label"] == note


@pytest.mark.django_db
def test_cumulative_quantity_is_stored_as_an_increment(operator, job, station):
    _days(job.site)
    _plan(job, 20)
    _standard(job, operator.user, cycle_ms=60_000, effective=TODAY_QTY)
    session = start_job(
        actor=operator, idempotency_key=key(), job_id=job.id, station_id=station.id,
        occurred_at=TODAY_QTY, now=NOW).session
    record_quantity(
        actor=operator, idempotency_key=key(), session_id=session.id,
        method="CUMULATIVE", value=10, occurred_at=TODAY_QTY, now=NOW)
    record_quantity(
        actor=operator, idempotency_key=key(), session_id=session.id,
        method="CUMULATIVE", value=14, occurred_at=TODAY_SCRAP, now=NOW)

    quantities = list(ProductionEvent.objects.filter(
        job=job, quantity_category="PROCESSED",
    ).order_by("occurred_at").values_list("quantity", flat=True))
    assert quantities == [10, 4]
    row = _today(station)
    assert row["performance"]["available"] is True
    assert row["performance"]["coverage"]["denominator"] == 14
    assert row["performance"]["coverage"]["numerator"] == 14
