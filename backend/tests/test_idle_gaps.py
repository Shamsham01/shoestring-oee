"""Idle gaps: declaration command (IDLE_REASON_SET) and Availability treatment."""

from datetime import UTC, date, datetime, time, timedelta
from unittest import mock

import pytest

from apps.jobs.actor import Actor
from apps.jobs.idle_reasons import declare_idle_reasons
from apps.jobs.models import GapDeclaration, ProductionJob
from apps.jobs.services import complete_job, pause_job, start_job
from apps.masterdata.models import ReasonCode, Station
from apps.oee.assemble import workstation_period
from apps.oee.idle import idle_runs, threshold_minutes
from apps.oee.timeline import workstation_timeline

from .test_api_auth import assert_error
from .test_calendar import _assign, _shift
from .test_learning import key
from .test_production_api import login

DAY = date(2026, 6, 2)


def _t(hour, minute=0):
    return datetime(2026, 6, 2, hour, minute, tzinfo=UTC)


@pytest.fixture
def station(site):
    station = Station.objects.create(site=site, code="ST-IDLE", name="Idle bench")
    shift = _shift(site, "Idle days", time(8, 0), time(16, 0))
    _assign(site, shift, "Idle days", workstation=station)
    return station


@pytest.fixture
def operator(make_user):
    return Actor(make_user("idle-op", "operator"))


@pytest.fixture
def reasons(site):
    def make(code, classification="UNPLANNED_DOWNTIME", selectable=True):
        return ReasonCode.objects.create(
            site=site, kind=ReasonCode.Kind.PAUSE, code=code, name=code.title(),
            classification=classification, operator_selectable=selectable)
    return make


def _job(job, number):
    return ProductionJob.objects.create(
        site=job.site, job_number=number, product=job.product, operation=job.operation,
        cell=job.cell, quantity_mode="BATCH", planned_quantity=10)


def _run(operator, job, station, start, end, now):
    session = start_job(actor=operator, idempotency_key=key(), job_id=job.id,
                        station_id=station.id, occurred_at=start, now=now).session
    complete_job(actor=operator, idempotency_key=key(), session_id=session.id,
                 final_quantity=("ADDITIONAL", 10), occurred_at=end, now=now)


def _availability(station, start, end, now):
    with mock.patch("apps.oee.assemble.timezone.now", return_value=now):
        return workstation_period(station.id, start, end)["availability"]


def test_idle_runs_subtract_sessions():
    planned = [(_t(8), _t(12)), (_t(12, 30), _t(16))]
    runs = idle_runs(planned, [(_t(9), _t(10)), (_t(11), _t(13))])
    assert runs == [(_t(8), _t(9)), (_t(10), _t(11)), (_t(13), _t(16))]


@pytest.mark.django_db
def test_idle_above_threshold_is_an_availability_loss(job, station, operator):
    now = _t(12)
    _run(operator, job, station, _t(8), _t(9), now)
    _run(operator, _job(job, "J2"), station, _t(10), _t(12), now)
    availability = _availability(station, _t(8), _t(12), now)
    assert availability["numerator"] * 4 == availability["denominator"] * 3  # 3h of 4h
    assert availability["verified_loss_minutes"] == 60
    body = workstation_timeline(station.id, DAY, now=now)
    assert body["totals"]["idle_loss_seconds"] == 3600
    assert body["totals"]["idle_unexplained_seconds"] == 3600


@pytest.mark.django_db
def test_short_gap_is_not_a_loss_and_threshold_is_per_workstation(job, station, operator):
    now = _t(12)
    _run(operator, job, station, _t(8), _t(10), now)
    _run(operator, _job(job, "J2"), station, _t(10, 4), _t(12), now)
    assert _availability(station, _t(8), _t(12), now)["verified_loss_minutes"] == 0
    assert threshold_minutes(station) == 5
    station.idle_gap_threshold_minutes = 3
    station.save(update_fields=["idle_gap_threshold_minutes"])
    assert _availability(station, _t(8), _t(12), now)["verified_loss_minutes"] == 4
    station.idle_gap_threshold_minutes = None
    station.save(update_fields=["idle_gap_threshold_minutes"])
    station.site.idle_gap_threshold_minutes = 2
    station.site.save(update_fields=["idle_gap_threshold_minutes"])
    station.refresh_from_db()
    assert threshold_minutes(station) == 2


@pytest.mark.django_db
def test_hour_window_judges_the_whole_gap(job, station, operator):
    now = _t(12)
    _run(operator, job, station, _t(8), _t(9, 57), now)
    _run(operator, _job(job, "J2"), station, _t(10, 3), _t(12), now)
    # Three minutes in each hour, but one six-minute gap: a loss in both hours.
    assert _availability(station, _t(9), _t(10), now)["verified_loss_minutes"] == 3
    assert _availability(station, _t(10), _t(11), now)["verified_loss_minutes"] == 3


@pytest.mark.django_db
def test_uncoded_pause_is_an_availability_loss(job, station, operator):
    now = _t(10)
    session = start_job(actor=operator, idempotency_key=key(), job_id=job.id,
                        station_id=station.id, occurred_at=_t(8), now=now).session
    pause_job(actor=operator, idempotency_key=key(), session_id=session.id,
              occurred_at=_t(9), now=now)
    availability = _availability(station, _t(8), _t(10), now)
    assert availability["verified_loss_minutes"] == 60


@pytest.mark.django_db
def test_declare_split_reasons_and_timeline_shows_them(job, station, operator, reasons):
    now = _t(12)
    _run(operator, job, station, _t(8), _t(9), now)
    _run(operator, _job(job, "J2"), station, _t(10), _t(12), now)
    changeover, material = reasons("CHG"), reasons("MAT")
    body = declare_idle_reasons(actor=operator, idempotency_key=key(), station_id=station.id,
                                parts=[{"start": _t(9), "end": _t(9, 20),
                                        "reason": changeover.id},
                                       {"start": _t(9, 20), "end": _t(10),
                                        "reason": material.id}], now=now)
    assert body["created"] is True
    assert GapDeclaration.objects.filter(station=station).count() == 2
    timeline = workstation_timeline(station.id, DAY, now=now)
    gap = next(g for g in timeline["gaps"] if g["start"] == "2026-06-02T09:00:00Z")
    assert gap["unexplained_seconds"] == 0
    assert [d["reason"]["code"] for d in gap["declarations"]] == ["CHG", "MAT"]
    idle = [s for s in timeline["segments"] if s["state"] == "idle" and s["reason"]]
    assert {s["reason"]["code"] for s in idle} == {"CHG", "MAT"}
    # A declaration does not change Availability: the gap is still a loss.
    assert _availability(station, _t(8), _t(12), now)["verified_loss_minutes"] == 60
    assert timeline["totals"]["idle_unexplained_seconds"] == 0


@pytest.mark.django_db
def test_declare_rejects_busy_time_overlap_and_unknown_reason(job, station, operator, reasons):
    now = _t(12)
    _run(operator, job, station, _t(8), _t(9), now)
    reason = reasons("CHG")
    with pytest.raises(Exception) as busy:
        declare_idle_reasons(actor=operator, idempotency_key=key(), station_id=station.id,
                             parts=[{"start": _t(8, 30), "end": _t(9, 30),
                                     "reason": reason.id}], now=now)
    assert busy.value.detail.code == "not_idle"
    declare_idle_reasons(actor=operator, idempotency_key=key(), station_id=station.id,
                         parts=[{"start": _t(9), "end": _t(10), "reason": reason.id}], now=now)
    with pytest.raises(Exception) as twice:
        declare_idle_reasons(actor=operator, idempotency_key=key(), station_id=station.id,
                             parts=[{"start": _t(9, 30), "end": _t(10, 30),
                                     "reason": reason.id}], now=now)
    assert twice.value.detail.code == "already_declared"
    hidden = reasons("HID", selectable=False)
    with pytest.raises(Exception) as denied:
        declare_idle_reasons(actor=operator, idempotency_key=key(), station_id=station.id,
                             parts=[{"start": _t(10, 30), "end": _t(11),
                                     "reason": hidden.id}], now=now)
    assert denied.value.detail.code == "reason_not_permitted"
    with pytest.raises(Exception) as future:
        declare_idle_reasons(actor=operator, idempotency_key=key(), station_id=station.id,
                             parts=[{"start": _t(11), "end": _t(13), "reason": reason.id}],
                             now=now)
    assert future.value.detail.code == "validation_error"


@pytest.mark.django_db
def test_idle_reason_api_and_replay(api_client, make_user, job, station, reasons):
    user = make_user("idle-api", "operator")
    login(api_client, user)
    reason = reasons("CHG")
    now = datetime.now(UTC).replace(microsecond=0)
    start, end = now - timedelta(minutes=30), now - timedelta(minutes=10)
    url = "/api/v1/production/idle-reason/"
    body = {"workstation": str(station.id),
            "parts": [{"start": start.isoformat(), "end": end.isoformat(),
                       "reason": str(reason.id)}]}
    with mock.patch("apps.jobs.idle_reasons._require_idle"):
        first = api_client.post(url, body, format="json", HTTP_IDEMPOTENCY_KEY="idle-key-0001")
        again = api_client.post(url, body, format="json", HTTP_IDEMPOTENCY_KEY="idle-key-0001")
    assert first.status_code == 201, first.content
    assert again.status_code == 200
    assert again["Idempotent-Replayed"] == "true"
    assert first.json()["event_id"] == again.json()["event_id"]
    assert_error(api_client.post(url, {"workstation": str(station.id), "parts": []},
                                 format="json", HTTP_IDEMPOTENCY_KEY="idle-key-0002"),
                 400, "validation_error")


def test_all_day_shift_timeline_has_a_day_window_and_the_first_gap(site, job, make_user):
    """A shift whose start equals its end runs back to back every day.

    Each day is its own occurrence. The day window must stay on that day and the idle
    time before the first job must be a gap the start prompt can show.
    """

    station = Station.objects.create(site=site, code="ST-24H", name="All day bench")
    shift = _shift(site, "All day", time(0, 0), time(0, 0))
    _assign(site, shift, "All day")
    operator = Actor(make_user("allday-op", "operator"))
    now = datetime(2026, 6, 2, 14, 30, tzinfo=UTC)
    start_job(actor=operator, idempotency_key=key(), job_id=job.id, station_id=station.id,
              occurred_at=now, now=now)
    body = workstation_timeline(station.id, DAY, now=now + timedelta(seconds=1))
    assert body["window"] == {"start": "2026-06-02T00:00:00Z", "end": "2026-06-03T00:00:00Z"}
    assert len(body["shifts"]) == 1
    (gap,) = body["gaps"]
    assert gap["start"] == "2026-06-02T00:00:00Z"
    assert gap["end"] == "2026-06-02T14:30:00Z"
    assert gap["above_threshold"] is True
    assert gap["unexplained_seconds"] == 14 * 3600 + 30 * 60
