"""Workstation timeline: shift-split state track and derived idle gaps."""

from datetime import UTC, date, datetime, time
from unittest import mock

import pytest

from apps.calendar.models import Break
from apps.jobs.actor import Actor
from apps.jobs.models import ProductionJob
from apps.jobs.services import complete_job, pause_job, resume_job, set_pause_reason, start_job
from apps.masterdata.models import ReasonCode, Station
from apps.oee.timeline import workstation_timeline

from .test_api_auth import assert_error
from .test_calendar import _assign, _shift
from .test_learning import key
from .test_production_api import login

DAY = date(2026, 6, 2)
OPEN = date(2020, 1, 1)


def _t(hour, minute=0):
    return datetime(2026, 6, 2, hour, minute, tzinfo=UTC)


@pytest.fixture
def station(site):
    return Station.objects.create(site=site, code="ST-TL", name="Timeline bench")


@pytest.fixture
def operator(make_user):
    return Actor(make_user("tl-op", "operator"))


def _days(site, station, *, lunch=True, name="TL days"):
    shift = _shift(site, f"Days {station.code}", time(8, 0), time(16, 0))
    _assign(site, shift, name, workstation=station)
    if lunch:
        Break.objects.create(site=site, name="Lunch", shift=shift, local_start=time(12, 0),
                             local_end=time(12, 30), effective_from=OPEN)
    return shift


def _second_job(job, number="J2"):
    return ProductionJob.objects.create(
        site=job.site, job_number=number, product=job.product, operation=job.operation,
        cell=job.cell, quantity_mode="BATCH", planned_quantity=10)


def _run(operator, job, station, start, end, now):
    session = start_job(actor=operator, idempotency_key=key(), job_id=job.id,
                        station_id=station.id, occurred_at=start, now=now).session
    complete_job(actor=operator, idempotency_key=key(), session_id=session.id,
                 final_quantity=("ADDITIONAL", 10), occurred_at=end, now=now)
    return session


def _states(body):
    return [(row["state"], row["start"][11:16], row["end"][11:16]) for row in body["segments"]]


@pytest.mark.django_db
def test_gap_between_jobs_is_idle_and_breaks_are_not(job, station, operator):
    _days(job.site, station)
    now = _t(15)
    _run(operator, job, station, _t(9), _t(10), now)
    _run(operator, _second_job(job), station, _t(11), _t(13), now)

    body = workstation_timeline(station.id, DAY, now=now)

    assert body["calendar_status"] == "ok"
    assert len(body["shifts"]) == 1
    states = _states(body)
    assert ("idle", "08:00", "09:00") in states
    assert ("running", "09:00", "10:00") in states
    assert ("idle", "10:00", "11:00") in states
    # A job that runs through the break is still running.
    assert ("running", "11:00", "12:00") in states
    assert ("running", "12:30", "13:00") in states
    assert ("idle", "13:00", "15:00") in states
    assert ("future", "15:00", "16:00") in states
    gaps = [(g["start"][11:16], g["end"][11:16], g["minutes"]) for g in body["gaps"]]
    assert gaps == [("08:00", "09:00", 60), ("10:00", "11:00", 60), ("13:00", "15:00", 120)]
    assert all(g["above_threshold"] for g in body["gaps"])
    totals = body["shifts"][0]["totals"]
    assert totals["idle_seconds"] == 4 * 3600
    assert totals["running_seconds"] == 3 * 3600
    assert totals["planned_elapsed_seconds"] == 7 * 3600 - 30 * 60
    types = [m["type"] for m in body["markers"]]
    assert types.count("JOB_STARTED") == 2
    assert types.count("JOB_COMPLETED") == 2


@pytest.mark.django_db
def test_idle_gap_is_cut_by_a_break_and_short_gaps_are_flagged(job, station, operator):
    _days(job.site, station)
    now = _t(16)
    _run(operator, job, station, _t(8), _t(11, 58), now)
    _run(operator, _second_job(job), station, _t(12, 33), _t(16), now)

    body = workstation_timeline(station.id, DAY, now=now)

    states = _states(body)
    assert ("idle", "11:58", "12:00") in states
    assert ("break", "12:00", "12:30") in states
    assert ("idle", "12:30", "12:33") in states
    assert [g["above_threshold"] for g in body["gaps"]] == [False, False]
    assert workstation_timeline(station.id, DAY, now=now,
                                idle_threshold_minutes=1)["gaps"][0]["above_threshold"]


@pytest.mark.django_db
def test_pauses_are_split_by_reason_coding(job, station, operator):
    _days(job.site, station, lunch=False)
    now = _t(12)
    session = start_job(actor=operator, idempotency_key=key(), job_id=job.id,
                        station_id=station.id, occurred_at=_t(8), now=now).session
    first = pause_job(actor=operator, idempotency_key=key(), session_id=session.id,
                      occurred_at=_t(9), now=now)
    resume_job(actor=operator, idempotency_key=key(), session_id=session.id,
               occurred_at=_t(9, 30), now=now)
    pause_job(actor=operator, idempotency_key=key(), session_id=session.id,
              occurred_at=_t(10), now=now)
    reason = ReasonCode.objects.create(
        site=job.site, kind=ReasonCode.Kind.PAUSE, code="TL-JAM", name="Jam",
        classification="UNPLANNED_DOWNTIME", operator_selectable=True)
    first_event = next(e for e in first.events if e.event_type == "JOB_PAUSED")
    set_pause_reason(actor=operator, idempotency_key=key(), session_id=session.id,
                     pause_event_id=first_event.id, reason_id=reason.id, now=now)

    body = workstation_timeline(station.id, DAY, now=now)

    states = _states(body)
    assert ("downtime", "09:00", "09:30") in states
    assert ("downtime_uncoded", "10:00", "12:00") in states
    coded = next(row for row in body["segments"] if row["state"] == "downtime")
    assert coded["reason"]["name"] == "Jam"
    assert body["totals"]["not_running_planned_seconds"] == 30 * 60 + 2 * 3600


@pytest.mark.django_db
def test_night_shift_belongs_to_the_day_it_starts(job, station, operator):
    nights = _shift(job.site, "Nights", time(22, 0), time(6, 0))
    _assign(job.site, nights, "TL nights", workstation=station)
    now = datetime(2026, 6, 3, 7, 0, tzinfo=UTC)
    _run(operator, job, station, datetime(2026, 6, 2, 23, 0, tzinfo=UTC),
         datetime(2026, 6, 3, 1, 0, tzinfo=UTC), now)

    body = workstation_timeline(station.id, DAY, now=now)

    assert [row["name"] for row in body["shifts"]] == ["Nights"]
    assert body["window"]["end"] == "2026-06-03T06:00:00Z"
    gaps = [(g["start"], g["end"]) for g in body["gaps"]]
    assert gaps == [("2026-06-02T22:00:00Z", "2026-06-02T23:00:00Z"),
                    ("2026-06-03T01:00:00Z", "2026-06-03T06:00:00Z")]
    # Before the night shift starts the station is off shift, not idle.
    assert body["segments"][0]["state"] == "off_shift"


@pytest.mark.django_db
def test_missing_calendar_shows_sessions_and_no_idle(job, station, operator):
    now = _t(12)
    _run(operator, job, station, _t(9), _t(10), now)
    body = workstation_timeline(station.id, DAY, now=now)
    assert body["calendar_status"] == "missing"
    assert body["shifts"] == []
    assert body["gaps"] == []
    assert ("running", "09:00", "10:00") in _states(body)


@pytest.mark.django_db
def test_workstations_are_separate(job, station, operator):
    other = Station.objects.create(site=job.site, code="ST-TL2", name="Other bench")
    _days(job.site, station, lunch=False)
    _days(job.site, other, lunch=False, name="TL other days")
    now = _t(10)
    _run(operator, job, other, _t(8), _t(10), now)
    assert workstation_timeline(station.id, DAY, now=now)["totals"]["idle_seconds"] == 7200
    assert workstation_timeline(other.id, DAY, now=now)["totals"]["running_seconds"] == 7200


@pytest.mark.django_db
def test_timeline_api_reads_and_validates(api_client, make_user, job, station, operator):
    _days(job.site, station)
    url = f"/api/v1/oee/workstations/{station.id}/timeline/"
    assert_error(api_client.get(url), 401, "not_authenticated")
    login(api_client, make_user("tl-api", "operator"))
    with mock.patch("apps.oee.timeline.timezone.now", return_value=_t(10)):
        response = api_client.get(url, {"date": "2026-06-02"})
        today = api_client.get(url)
    assert response.status_code == 200, response.content
    assert response.json()["date"] == "2026-06-02"
    assert today.json()["date"] == "2026-06-02"
    assert_error(api_client.get(url, {"date": "June"}), 400, "validation_error")
    assert_error(api_client.get(url, {"day": "x"}), 400, "validation_error")
    missing = "/api/v1/oee/workstations/00000000-0000-0000-0000-000000000000/timeline/"
    assert_error(api_client.get(missing), 404, "not_found")
