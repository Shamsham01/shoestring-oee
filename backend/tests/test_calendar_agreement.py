"""Every reader of the shift calendar agrees, including for a 00:00-00:00 shift.

Availability (planned_time), the shift timeline, and the operator's shift
suggestion all read the same calendar. These tests pin that they tell the same
story for a shift whose start equals its end (24 hours), for overtime that names
no shift, and for a conflict that exists only on a neighbouring day.
"""

from datetime import UTC, date, datetime, time, timedelta

import pytest

from apps.calendar.models import Overtime
from apps.calendar.services import planned_time
from apps.masterdata.models import Station
from apps.oee.timeline import workstation_timeline
from apps.participation.services import suggest_shift

from .test_calendar import OPEN, _assign, _shift

SUNDAY = date(2026, 12, 13)
NOW = datetime(2026, 12, 13, 21, 55, tzinfo=UTC)
MIDNIGHT = datetime(2026, 12, 13, tzinfo=UTC)


@pytest.fixture
def station(site):
    return Station.objects.create(site=site, code="ST-AGREE", name="Agreement bench")


def _planned_minutes(station, start=MIDNIGHT, end=NOW):
    result = planned_time(workstation=station, start=start, end=end)
    assert result["status"] == "ok"
    return result["planned_minutes"]


def _timeline_planned_minutes(body):
    return body["totals"]["planned_elapsed_seconds"] // 60


@pytest.mark.django_db
def test_whole_day_shift_is_one_shift_for_every_reader(site, station):
    shift = _shift(site, "Whole day", time(0, 0), time(0, 0))
    _assign(site, shift, "whole day", workstation=station)

    body = workstation_timeline(station.id, SUNDAY, now=NOW)
    suggestion = suggest_shift(workstation=station, at=NOW)

    assert _planned_minutes(station) == 1315
    assert body["calendar_status"] == "ok"
    assert [row["name"] for row in body["shifts"]] == ["Whole day"]
    assert body["shifts"][0]["start"] == "2026-12-13T00:00:00Z"
    assert body["shifts"][0]["end"] == "2026-12-14T00:00:00Z"
    assert _timeline_planned_minutes(body) == 1315
    # Nothing ran, so all of the planned time is not-running time.
    totals = body["shifts"][0]["totals"]
    assert totals["not_running_planned_seconds"] // 60 == 1315
    assert totals["running_seconds"] == 0
    assert suggestion["status"] == "ok"
    assert suggestion["shift"]["name"] == "Whole day"
    assert suggestion["planned_without_shift"] is False


@pytest.mark.django_db
def test_whole_day_shift_gets_one_lane_per_day(site, station):
    shift = _shift(site, "Whole day", time(0, 0), time(0, 0))
    _assign(site, shift, "whole day", workstation=station)
    later = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)

    body = workstation_timeline(station.id, date(2026, 12, 14), now=later)

    assert body["calendar_status"] == "ok"
    assert len(body["shifts"]) == 1
    assert body["shifts"][0]["start"] == "2026-12-14T00:00:00Z"
    assert body["shifts"][0]["end"] == "2026-12-15T00:00:00Z"
    assert _timeline_planned_minutes(body) == 24 * 60


@pytest.mark.django_db
def test_a_conflict_on_a_neighbouring_day_does_not_blank_today(site, station):
    # Sunday has one whole-day shift. Monday's two weekday shifts overlap.
    whole = _shift(site, "Weekend", time(0, 0), time(0, 0), days=[6, 7])
    _assign(site, whole, "weekend", workstation=station)
    for name, start, end in (("Days", time(6, 0), time(14, 0)), ("Mid", time(8, 0), time(16, 0))):
        _assign(site, _shift(site, name, start, end, days=[1, 2, 3, 4, 5]), name,
                workstation=station)

    # Planned time for Monday itself is in conflict.
    monday = planned_time(workstation=station, start=MIDNIGHT + timedelta(days=1),
                          end=MIDNIGHT + timedelta(days=2))
    assert monday["status"] == "conflict"

    body = workstation_timeline(station.id, SUNDAY, now=NOW)

    assert _planned_minutes(station) == 1315
    assert body["calendar_status"] == "ok"
    assert [row["name"] for row in body["shifts"]] == ["Weekend"]
    assert _timeline_planned_minutes(body) == 1315
    monday_body = workstation_timeline(
        station.id, date(2026, 12, 14), now=datetime(2026, 12, 14, 12, tzinfo=UTC))
    assert monday_body["calendar_status"] == "conflict"


@pytest.mark.django_db
def test_overtime_without_a_shift_is_a_lane_and_the_operator_is_told(site, station):
    weekday = _shift(site, "Weekdays", time(6, 0), time(14, 0), days=[1, 2, 3, 4, 5])
    _assign(site, weekday, "weekdays", workstation=station)
    Overtime.objects.create(
        site=site, name="Weekend cover", workstation=station, local_start=time(0, 0),
        local_end=time(0, 0), effective_from=OPEN)

    body = workstation_timeline(station.id, SUNDAY, now=NOW)
    suggestion = suggest_shift(workstation=station, at=NOW)

    assert _planned_minutes(station) == 1315
    assert body["calendar_status"] == "ok"
    assert [row["name"] for row in body["shifts"]] == ["Overtime"]
    assert _timeline_planned_minutes(body) == 1315
    assert body["shifts"][0]["totals"]["not_running_planned_seconds"] // 60 == 1315
    assert suggestion["status"] == "none"
    assert suggestion["shift"] is None
    assert suggestion["planned_without_shift"] is True


@pytest.mark.django_db
def test_no_calendar_is_missing_everywhere(site, station):
    body = workstation_timeline(station.id, SUNDAY, now=NOW)
    suggestion = suggest_shift(workstation=station, at=NOW)

    assert planned_time(workstation=station, start=MIDNIGHT, end=NOW)["status"] == "missing"
    assert body["calendar_status"] == "missing"
    assert body["shifts"] == []
    assert suggestion["status"] == "missing"
