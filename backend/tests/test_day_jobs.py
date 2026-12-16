"""Jobs that belong to one site-local day at one workstation."""

from datetime import UTC, datetime
from unittest import mock

import pytest

from apps.jobs.actor import Actor
from apps.jobs.models import ManualSchedule, ManualScheduleEntry, ProductionJob
from apps.jobs.services import record_quantity, start_job, suspend_job
from apps.masterdata.models import ReasonCode, Station
from apps.oee.day_jobs import day_jobs

from .test_learning import key

DAY = datetime(2026, 6, 2, 9, 0, tzinfo=UTC)


@pytest.fixture
def station(site):
    return Station.objects.create(site=site, code="ST-DAY", name="Day bench")


@pytest.fixture
def operator(make_user):
    return Actor(make_user("day-op", "operator"))


def _job(job, number):
    return ProductionJob.objects.create(
        site=job.site, job_number=number, product=job.product, operation=job.operation,
        cell=job.cell, quantity_mode="BATCH", planned_quantity=50)


@pytest.mark.django_db
def test_the_day_list_holds_that_days_jobs_and_not_another_days(operator, job, station):
    """A job that ran on the 2nd is on the 2nd and not on the 3rd, and back again."""

    first = _job(job, "DAY-1")
    second = _job(job, "DAY-2")

    session = start_job(
        actor=operator, idempotency_key=key(), job_id=first.id, station_id=station.id,
        occurred_at=datetime(2026, 6, 2, 8, 0, tzinfo=UTC), now=DAY).session
    record_quantity(
        actor=operator, idempotency_key=key(), session_id=session.id,
        method="ADDITIONAL", value=5,
        occurred_at=datetime(2026, 6, 2, 8, 30, tzinfo=UTC), now=DAY)
    # Close the first job's session, so it stops on the 2nd rather than running on.
    reason = ReasonCode.objects.create(
        site=job.site, kind=ReasonCode.Kind.SUSPEND, code="DAY-END", name="Shift handover",
        category="People", operator_selectable=True)
    suspend_job(
        actor=operator, idempotency_key=key(), session_id=session.id, reason_id=reason.pk,
        occurred_at=datetime(2026, 6, 2, 8, 45, tzinfo=UTC), now=DAY)

    # The second job only ever ran on the 3rd.
    later = datetime(2026, 6, 3, 9, 0, tzinfo=UTC)
    start_job(
        actor=operator, idempotency_key=key(), job_id=second.id, station_id=station.id,
        occurred_at=datetime(2026, 6, 3, 8, 0, tzinfo=UTC), now=later)

    second_of_june = day_jobs(station.id, "2026-06-02")
    third_of_june = day_jobs(station.id, "2026-06-03")

    assert [row["job_number"] for row in second_of_june["jobs"]] == ["DAY-1"]
    assert [row["job_number"] for row in third_of_june["jobs"]] == ["DAY-2"]
    # The selected date really moves the list.
    assert second_of_june["date"] == "2026-06-02"
    assert third_of_june["date"] == "2026-06-03"


@pytest.mark.django_db
def test_a_suspended_job_stays_on_the_day_it_ran(operator, job, station):
    """Suspending for want of material does not drop the job from its day."""

    early = _job(job, "DAY-SUSP")
    session = start_job(
        actor=operator, idempotency_key=key(), job_id=early.id, station_id=station.id,
        occurred_at=datetime(2026, 6, 2, 6, 5, tzinfo=UTC), now=DAY).session
    record_quantity(
        actor=operator, idempotency_key=key(), session_id=session.id,
        method="ADDITIONAL", value=3,
        occurred_at=datetime(2026, 6, 2, 6, 30, tzinfo=UTC), now=DAY)
    reason = ReasonCode.objects.create(
        site=job.site, kind=ReasonCode.Kind.SUSPEND, code="DAY-S", name="Awaiting components",
        category="Material", operator_selectable=True)
    suspend_job(
        actor=operator, idempotency_key=key(), session_id=session.id, reason_id=reason.pk,
        occurred_at=datetime(2026, 6, 2, 6, 45, tzinfo=UTC), now=DAY)

    body = day_jobs(station.id, "2026-06-02")
    assert [row["job_number"] for row in body["jobs"]] == ["DAY-SUSP"]
    assert body["jobs"][0]["status"] == "SUSPENDED"
    assert body["jobs"][0]["ran"] is True


@pytest.mark.django_db
def test_a_job_scheduled_for_the_day_is_listed_even_with_no_time(operator, job, station):
    """The schedule is part of the day, so a planned job appears without a session."""

    planned_only = _job(job, "DAY-PLAN")
    schedule = ManualSchedule.objects.create(
        workstation=station, local_date=datetime(2026, 6, 2).date(),
        created_by=operator.user)
    ManualScheduleEntry.objects.create(
        schedule=schedule, job=planned_only, position=1, added_by=operator.user)

    body = day_jobs(station.id, "2026-06-02")
    assert [row["job_number"] for row in body["jobs"]] == ["DAY-PLAN"]
    row = body["jobs"][0]
    assert row["scheduled"] is True
    assert row["ran"] is False
    # It is not on the following day.
    assert day_jobs(station.id, "2026-06-03")["jobs"] == []


@pytest.mark.django_db
def test_an_empty_date_is_the_sites_today(operator, job, station):
    first = _job(job, "DAY-TODAY")
    start_job(
        actor=operator, idempotency_key=key(), job_id=first.id, station_id=station.id,
        occurred_at=datetime(2026, 6, 2, 8, 0, tzinfo=UTC), now=DAY)

    with_day = day_jobs(station.id, "2026-06-02")
    with mock.patch("apps.oee.timeline.timezone.now", return_value=DAY):
        without_day = day_jobs(station.id, None)
    assert without_day["date"] == "2026-06-02"
    assert [row["job_number"] for row in without_day["jobs"]] == ["DAY-TODAY"]
    assert without_day["rule"] == with_day["rule"]
