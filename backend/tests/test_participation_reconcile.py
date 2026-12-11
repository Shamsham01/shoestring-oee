"""Supervisor reconciliation of uncertain participation intervals."""

import uuid
from datetime import UTC, date, datetime, time

import pytest

from apps.calendar.models import CalendarAssignment, Shift
from apps.jobs.actor import Actor
from apps.jobs.services import start_job
from apps.masterdata.models import Station
from apps.participation.models import ParticipationInterval
from apps.participation.services import (
    coverage,
    end_shift,
    join_job,
    reconcile_interval,
    start_shift,
)

from .test_api_auth import assert_error

OPEN = date(2026, 1, 1)
DAY = [1, 2, 3, 4, 5, 6, 7]


def _station(site, code="ST-01"):
    return Station.objects.create(site=site, code=code, name=code)


def _days(site, station=None):
    row = Shift.objects.create(
        site=site, name="Days", local_start=time(6, 0), local_end=time(14, 0),
        effective_from=OPEN, working_days=DAY)
    CalendarAssignment.objects.create(
        site=site, name="Days", shift=row, effective_from=OPEN, workstation=station)
    return row


def _key():
    return uuid.uuid4().hex


def _running(site, job, user, station):
    actor = Actor(user)
    return start_job(
        actor=actor, idempotency_key=_key(), job_id=job.pk, station_id=station.pk)


def _uncertain_interval(site, job, make_user, *, tag="", station=None, shift=None):
    if station is None:
        station = _station(site, code=f"ST-{tag or 'reconcile'}")
    if shift is None:
        shift = _days(site, station)
    operator = make_user(f"op-reconcile{tag}", "operator")
    start = datetime(2026, 1, 13, 13, tzinfo=UTC)
    finish = datetime(2026, 1, 13, 15, tzinfo=UTC)
    job.refresh_from_db()
    session = job.state.current_session
    if session is None or session.station_id != station.id:
        _running(site, job, operator, station)
    start_shift(operator=operator, workstation=station, shift_id=shift.id, at=start)
    join_job(operator=operator, job=job, at=start)
    closed = end_shift(operator=operator, at=finish)
    row = next(item for item in closed if item.job_id == job.id)
    assert row.data_quality == "UNCERTAIN"
    screen = coverage(workstation=station, at=finish)
    assert len(screen["uncertain_intervals"]) == 1
    return station, row, finish


@pytest.mark.django_db
def test_reconcile_closed_uncertain_interval(site, job, make_user):
    station, row, finish = _uncertain_interval(site, job, make_user)
    shift_end = datetime(2026, 1, 13, 14, tzinfo=UTC)
    updated = reconcile_interval(interval_id=row.id)
    assert updated["data_quality"] == "CONFIRMED"
    assert updated["reconciliation"] == "confirmed"
    assert updated["ended_at"] == shift_end.isoformat()
    cleared = coverage(workstation=station, at=finish)
    assert cleared["uncertain_intervals"] == []


@pytest.mark.django_db
def test_reconcile_accepts_explicit_ended_at(site, job, make_user):
    station, row, finish = _uncertain_interval(site, job, make_user)
    end = datetime(2026, 1, 13, 13, 30, tzinfo=UTC)
    updated = reconcile_interval(interval_id=row.id, ended_at=end)
    assert updated["ended_at"] == end.isoformat()
    assert updated["data_quality"] == "CONFIRMED"
    assert coverage(workstation=station, at=finish)["uncertain_intervals"] == []


@pytest.mark.django_db
def test_reconcile_open_interval_past_shift_default_end(site, job, make_user):
    station = _station(site)
    shift = _days(site, station)
    operator = make_user("op-open", "operator")
    start = datetime(2026, 1, 13, 13, tzinfo=UTC)
    finish = datetime(2026, 1, 13, 15, tzinfo=UTC)
    _running(site, job, operator, station)
    start_shift(operator=operator, workstation=station, shift_id=shift.id, at=start)
    join_job(operator=operator, job=job, at=start)
    flagged = coverage(workstation=station, at=finish)
    interval_id = flagged["uncertain_intervals"][0]["id"]
    assert flagged["uncertain_intervals"][0]["suggested_end_at"].startswith("2026-01-13T14:00:00")
    reconcile_interval(interval_id=interval_id)
    row = ParticipationInterval.objects.get(pk=interval_id)
    assert row.ended_at == datetime(2026, 1, 13, 14, tzinfo=UTC)
    assert row.data_quality == "CONFIRMED"
    assert coverage(workstation=station, at=finish)["uncertain_intervals"] == []


@pytest.mark.django_db
def test_reconcile_api_permissions_and_errors(api_client, site, job, make_user):
    station = _station(site, code="ST-api")
    shift = _days(site, station)
    _, row, _ = _uncertain_interval(
        site, job, make_user, tag="-api", station=station, shift=shift)
    operator = ParticipationInterval.objects.get(pk=row.id).operator
    supervisor = make_user("sup-reconcile", "supervisor")
    admin = make_user("adm-reconcile", "administrator")
    url = "/api/v1/participation/reconcile/"
    body = {"interval_id": str(row.id)}

    assert_error(api_client.post(url, body, format="json"), 401, "not_authenticated")

    api_client.force_login(operator)
    assert_error(api_client.post(url, body, format="json"), 403, "permission_denied")

    api_client.force_login(supervisor)
    ok = api_client.post(url, body, format="json")
    assert ok.status_code == 200, ok.content
    assert ok.json()["data_quality"] == "CONFIRMED"

    _, row2, _ = _uncertain_interval(
        site, job, make_user, tag="-2", station=station, shift=shift)
    api_client.force_login(admin)
    assert api_client.post(url, {"interval_id": str(row2.id)}, format="json").status_code == 200

    _, row3, _ = _uncertain_interval(
        site, job, make_user, tag="-3", station=station, shift=shift)
    bad_time = api_client.post(
        url,
        {"interval_id": str(row3.id), "ended_at": row3.started_at.isoformat()},
        format="json",
    )
    assert_error(bad_time, 400, "end_before_start")

    missing = api_client.post(url, {"interval_id": "00000000-0000-0000-0000-000000000099"},
                              format="json")
    assert_error(missing, 404, "not_found")
