"""Read-only OEE for a workstation period and for the current job run.

The figures come from the pure engine. Nothing in these endpoints stores an
OEE value or accepts a write that sets one.
"""

import uuid
from datetime import UTC, datetime, time
from unittest import mock

import pytest

from apps.calendar.services import planned_time
from apps.jobs.actor import Actor
from apps.jobs.services import pause_job, record_quantity, resume_job, set_pause_reason, start_job
from apps.masterdata.models import ReasonCode, Site, Station
from apps.quality.policy import GOOD_BY_DEFAULT
from apps.quality.services import record_disposition
from apps.standards.models import StandardVersion

from .test_api_auth import assert_error
from .test_calendar import _assign, _shift
from .test_learning import key
from .test_production_api import login

AS_OF = datetime(2026, 6, 2, 10, 25, tzinfo=UTC)
START = datetime(2026, 6, 2, 10, 0, tzinfo=UTC)
QUANTITY_AT = datetime(2026, 6, 2, 10, 20, tzinfo=UTC)
SHIFT_START = datetime(2026, 6, 2, 8, 0, tzinfo=UTC)
SHIFT_END = datetime(2026, 6, 2, 16, 0, tzinfo=UTC)


@pytest.fixture
def station(site):
    return Station.objects.create(site=site, code="ST-OEE", name="OEE bench")


@pytest.fixture
def operator(make_user):
    return Actor(make_user("oee-op", "operator"))


def _days(site):
    shift = _shift(site, "Days", time(8, 0), time(16, 0))
    _assign(site, shift, "Site days")
    return shift


def _plan(job, quantity):
    job.planned_quantity = quantity
    job.save(update_fields=["planned_quantity"])


def _standard(job, user, *, cycle_ms, effective, version=1):
    return StandardVersion.objects.create(
        product=job.product, operation=job.operation, cell=job.cell,
        staffing_arrangement="UNSTAFFED", version_number=version,
        cycle_milliseconds=cycle_ms, effective_from=effective,
        approved_by=user, approved_at=effective, approval_key=key())


def _run(operator, job, station, *, quantity=10, accept=7):
    job.refresh_from_db()
    session = start_job(
        actor=operator, idempotency_key=key(), job_id=job.id, station_id=station.id,
        occurred_at=START, now=AS_OF).session
    record_quantity(
        actor=operator, idempotency_key=key(), session_id=session.id,
        method="ADDITIONAL", value=quantity, occurred_at=QUANTITY_AT, now=AS_OF)
    if not accept or accept >= quantity:
        return session
    defect = quantity - accept
    if job.quality_policy.code == GOOD_BY_DEFAULT:
        scrap = ReasonCode.objects.filter(
            site_id=job.site_id, kind=ReasonCode.Kind.SCRAP, is_active=True,
            applies_to__contains=["FIRST_PASS_SCRAP"]).first()
        if scrap is None:
            scrap = ReasonCode.objects.create(
                site_id=job.site_id, kind=ReasonCode.Kind.SCRAP, code="OEE-SCRAP",
                name="OEE scrap", category="Material", operator_selectable=True,
                applies_to=["FIRST_PASS_SCRAP", "REWORK_SCRAP"])
        record_disposition(
            command="scrap", actor=operator, idempotency_key=key(),
            job_id=job.id, station_id=station.id, quantity=defect, reason_id=scrap.pk,
            occurred_at=QUANTITY_AT, now=AS_OF)
    else:
        record_disposition(
            command="first_pass_accepted", actor=operator, idempotency_key=key(),
            job_id=job.id, station_id=station.id, quantity=accept,
            occurred_at=QUANTITY_AT, now=AS_OF)
    return session


def _get(client, path, params=None, as_of=AS_OF):
    with mock.patch("apps.oee.assemble.timezone.now", return_value=as_of):
        return client.get(path, params or {})


@pytest.mark.django_db
def test_anonymous_reporting_and_writes_are_refused(api_client, make_user, job, station):
    job_path = f"/api/v1/oee/jobs/{job.id}/"
    period = f"/api/v1/oee/workstations/{station.id}/"
    assert_error(api_client.get(job_path), 401, "not_authenticated")
    assert_error(api_client.get(period), 401, "not_authenticated")
    login(api_client, make_user("oee-rep", "reporting"))
    assert_error(api_client.get(job_path), 403, "permission_denied")
    assert_error(api_client.get(period), 403, "permission_denied")
    login(api_client, make_user("oee-writer", "operator"))
    assert_error(api_client.post(job_path, {}, format="json"), 405, "method_not_allowed")
    assert_error(api_client.post(period, {}, format="json"), 405, "method_not_allowed")


@pytest.mark.django_db
def test_unknown_ids_and_bad_periods_are_rejected(api_client, make_user, station):
    login(api_client, make_user("oee-op2", "operator"))
    missing = uuid.uuid4()
    assert_error(api_client.get(f"/api/v1/oee/jobs/{missing}/"), 404, "not_found")
    assert_error(api_client.get(f"/api/v1/oee/workstations/{missing}/", {
        "start": SHIFT_START.isoformat(), "end": SHIFT_END.isoformat()}), 404, "not_found")
    period = f"/api/v1/oee/workstations/{station.id}/"
    assert_error(api_client.get(period), 400, "validation_error")
    assert_error(api_client.get(period, {"start": "2026-06-02T10:00:00",
                                         "end": SHIFT_END.isoformat()}),
                 400, "validation_error")
    assert_error(api_client.get(period, {"start": SHIFT_END.isoformat(),
                                         "end": SHIFT_START.isoformat()}),
                 400, "validation_error")


@pytest.mark.django_db
def test_missing_calendar_is_not_available_and_not_a_zero(api_client, operator, job, station):
    login(api_client, operator.user)
    response = _get(api_client, f"/api/v1/oee/workstations/{station.id}/", {
        "start": SHIFT_START.isoformat(), "end": SHIFT_END.isoformat()})
    assert response.status_code == 200, response.content
    body = response.json()
    assert body["scope"] == "workstation_period"
    assert body["calendar_status"] == "missing"
    availability = body["availability"]
    assert availability["available"] is False
    assert availability["reason"] == "no_planned_production_time"
    assert availability["numerator"] is None
    assert availability["denominator"] is None
    assert availability["numerator"] != 0
    assert body["oee"]["available"] is False
    assert body["oee"]["numerator"] is None


@pytest.mark.django_db
def test_job_run_reports_both_etas_and_the_three_factors(
        api_client, operator, job, station):
    _days(job.site)
    _plan(job, 20)
    version = _standard(
        job, operator.user, cycle_ms=120_000, effective=datetime(2026, 6, 1, tzinfo=UTC))
    later = _standard(
        job, operator.user, cycle_ms=180_000, effective=datetime(2026, 6, 3, tzinfo=UTC),
        version=2)
    _run(operator, job, station)
    login(api_client, operator.user)

    response = _get(api_client, f"/api/v1/oee/jobs/{job.id}/")
    assert response.status_code == 200, response.content
    body = response.json()
    assert body["scope"] == "job_run"
    assert body["definition"] == "OEE_V1"
    assert body["job"]["job_number"] == job.job_number
    assert body["calendar_status"] == "ok"
    assert body["availability"] == {
        "available": True, "numerator": 1, "denominator": 1, "reason": None,
        "planned_minutes": 25, "operating_minutes": 25, "verified_loss_minutes": 0}
    assert body["performance"]["available"] is True
    assert body["performance"]["numerator"] == 4
    assert body["performance"]["denominator"] == 5
    assert body["performance"]["ideal_minutes"] == 20
    assert body["performance"]["operating_minutes"] == 25
    assert body["performance"]["standard_version_ids"] == [str(version.id)]
    assert str(later.id) not in body["performance"]["standard_version_ids"]
    assert body["quality"]["definition"] == "GOOD_BY_DEFAULT_V1"
    assert body["quality"]["numerator"] == 7
    assert body["quality"]["denominator"] == 10
    assert body["oee"]["numerator"] == 14
    assert body["oee"]["denominator"] == 25
    assert "finish_at" not in body["oee"]
    assert body["progress"] == {"done": 7, "planned": 20, "remaining": 13}
    standard = body["eta_at_standard"]
    pace = body["eta_at_current_pace"]
    assert standard["available"] is True
    assert standard["reason"] is None
    assert standard["assumes_no_further_downtime"] is False
    # Std ETA: 40 min plan @ 2 min/pc plus 26 min std for 13 good remaining,
    # minus 25 min productive elapsed → finish at 10:46 (not remaining-qty-only).
    assert standard["finish_at"].startswith("2026-06-02T10:46:00")
    assert standard["remaining_productive_seconds"] == 21 * 60
    assert pace["available"] is True
    assert pace["assumes_no_further_downtime"] is True
    assert pace["finish_at"].startswith("2026-06-02T11:11:25")
    assert standard["finish_at"] != pace["finish_at"]
    assert body["unverified_downtime_minutes"] == 0


@pytest.mark.django_db
def test_period_planned_minutes_match_the_calendar(api_client, operator, job, station):
    _days(job.site)
    _plan(job, 20)
    _standard(job, operator.user, cycle_ms=120_000, effective=datetime(2026, 6, 1, tzinfo=UTC))
    _run(operator, job, station)
    login(api_client, operator.user)
    calendar = planned_time(workstation=station, start=SHIFT_START, end=SHIFT_END)
    response = _get(api_client, f"/api/v1/oee/workstations/{station.id}/", {
        "start": SHIFT_START.isoformat(), "end": SHIFT_END.isoformat()})
    assert response.status_code == 200, response.content
    body = response.json()
    assert body["calendar_status"] == "ok"
    assert body["availability"]["planned_minutes"] == calendar["planned_minutes"] == 480
    assert body["quality"]["numerator"] == 7
    assert body["quality"]["denominator"] == 10
    assert body["progress"]["done"] == 7
    assert body["progress"]["planned"] == 20


@pytest.mark.django_db
def test_no_approved_standard_is_not_available_even_after_output(
        api_client, operator, job, station):
    _days(job.site)
    _plan(job, 20)
    _run(operator, job, station, accept=0)
    login(api_client, operator.user)
    body = _get(api_client, f"/api/v1/oee/jobs/{job.id}/").json()
    assert body["performance"]["available"] is False
    assert body["performance"]["reason"] == "no_approved_standard"
    assert body["performance"]["numerator"] is None
    assert body["oee"]["available"] is False
    assert body["eta_at_standard"]["available"] is False
    assert body["eta_at_standard"]["reason"] == "learning"
    assert body["eta_at_standard"]["finish_at"] is None
    assert body["eta_at_current_pace"]["available"] is True


@pytest.mark.django_db
def test_operator_coded_unplanned_downtime_reduces_availability_immediately(
        api_client, operator, job, station):
    _days(job.site)
    fault = ReasonCode.objects.create(
        site=job.site, kind="PAUSE", code="P-EQ", name="Equipment fault",
        classification="UNPLANNED_DOWNTIME", operator_selectable=True)
    as_of = datetime(2026, 6, 2, 9, 0, tzinfo=UTC)
    started = start_job(
        actor=operator, idempotency_key=key(), job_id=job.id, station_id=station.id,
        occurred_at=datetime(2026, 6, 2, 8, 0, tzinfo=UTC), now=as_of)
    paused = pause_job(
        actor=operator, idempotency_key=key(), session_id=started.session.id,
        occurred_at=datetime(2026, 6, 2, 8, 10, tzinfo=UTC), now=as_of)
    set_pause_reason(
        actor=operator, idempotency_key=key(), session_id=started.session.id,
        pause_event_id=paused.events[0].pk, reason_id=fault.pk,
        occurred_at=datetime(2026, 6, 2, 8, 11, tzinfo=UTC), now=as_of)
    resume_job(
        actor=operator, idempotency_key=key(), session_id=started.session.id,
        occurred_at=datetime(2026, 6, 2, 8, 40, tzinfo=UTC), now=as_of)
    login(api_client, operator.user)
    body = _get(api_client, f"/api/v1/oee/jobs/{job.id}/", as_of=as_of).json()
    assert body["availability"]["planned_minutes"] == 60
    assert body["availability"]["operating_minutes"] == 30
    assert body["availability"]["verified_loss_minutes"] == 30
    assert body["unverified_downtime_minutes"] == 0
    assert body["unverified_downtime_seconds"] == 0
    assert body["availability"]["numerator"] == 1
    assert body["availability"]["denominator"] == 2


@pytest.mark.django_db
def test_planned_reason_without_a_calendar_confirmation_does_not_shrink_planned_time(
        api_client, operator, job, station):
    _days(job.site)
    reason = ReasonCode.objects.create(
        site=job.site, kind="PAUSE", code="P-PLAN", name="Planned pause",
        classification="PLANNED_NON_PRODUCTION", operator_selectable=True)
    as_of = datetime(2026, 6, 2, 9, 0, tzinfo=UTC)
    started = start_job(
        actor=operator, idempotency_key=key(), job_id=job.id, station_id=station.id,
        occurred_at=datetime(2026, 6, 2, 8, 0, tzinfo=UTC), now=as_of)
    paused = pause_job(
        actor=operator, idempotency_key=key(), session_id=started.session.id,
        occurred_at=datetime(2026, 6, 2, 8, 10, tzinfo=UTC), now=as_of)
    set_pause_reason(
        actor=operator, idempotency_key=key(), session_id=started.session.id,
        pause_event_id=paused.events[0].pk, reason_id=reason.pk,
        occurred_at=datetime(2026, 6, 2, 8, 11, tzinfo=UTC), now=as_of)
    resume_job(
        actor=operator, idempotency_key=key(), session_id=started.session.id,
        occurred_at=datetime(2026, 6, 2, 8, 40, tzinfo=UTC), now=as_of)
    login(api_client, operator.user)
    body = _get(api_client, f"/api/v1/oee/jobs/{job.id}/", as_of=as_of).json()
    assert body["availability"]["planned_minutes"] == 60
    assert body["availability"]["operating_minutes"] == 60
    assert body["availability"]["verified_loss_minutes"] == 0
    assert body["unverified_downtime_minutes"] == 30
    assert body["unverified_downtime_seconds"] == 30 * 60


@pytest.mark.django_db
def test_cross_midnight_period_uses_the_calendar_minutes(api_client, operator, site, station):
    site.time_zone = "Europe/London"
    site.save(update_fields=["time_zone"])
    night = _shift(site, "Night", time(22, 0), time(6, 0))
    _assign(site, night, "Site nights")
    start = datetime(2026, 1, 14, 21, 0, tzinfo=UTC)
    end = datetime(2026, 1, 15, 7, 0, tzinfo=UTC)
    calendar = planned_time(workstation=station, start=start, end=end)
    login(api_client, operator.user)
    body = _get(api_client, f"/api/v1/oee/workstations/{station.id}/", {
        "start": start.isoformat(), "end": end.isoformat()}, as_of=end).json()
    assert calendar["status"] == "ok"
    assert calendar["planned_minutes"] == 480
    assert body["availability"]["planned_minutes"] == 480
    # No job ran all night: the whole planned night is one idle gap, so a loss.
    assert body["availability"]["operating_minutes"] == 0
    assert body["availability"]["verified_loss_minutes"] == 480


@pytest.mark.django_db
def test_a_job_that_has_not_started_is_still_readable(api_client, operator, job):
    login(api_client, operator.user)
    response = _get(api_client, f"/api/v1/oee/jobs/{job.id}/")
    assert response.status_code == 200, response.content
    body = response.json()
    assert body["availability"]["available"] is False
    assert body["availability"]["reason"] == "no_planned_production_time"
    assert body["eta_at_current_pace"]["reason"] == "no_output"
    assert body["eta_at_standard"]["reason"] == "learning"
    assert body["workstation"] is None


@pytest.mark.django_db
def test_single_site_guard_still_applies(api_client, operator, site, job):
    Site.objects.create(code="other", name="Other", time_zone="UTC")
    login(api_client, operator.user)
    assert_error(api_client.get(f"/api/v1/oee/jobs/{job.id}/"), 409, "multiple_sites")
