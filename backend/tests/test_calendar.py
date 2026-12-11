"""Shift calendar read model. Times are local; UTC is computed for the interval."""

import inspect
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest
from django.db import connection
from django.db.models import TimeField
from django.test.utils import CaptureQueriesContext

from apps.calendar import services as calendar_services
from apps.calendar.models import (
    Break,
    CalendarAssignment,
    CalendarException,
    Holiday,
    Overtime,
    PlannedNonProduction,
    Shift,
)
from apps.calendar.services import planned_time
from apps.calendar.spans import occurrence_bounds
from apps.jobs.models import ProductionJob
from apps.masterdata.models import AssemblyCell, Department, Operation, Product, Site, Station

LONDON = ZoneInfo("Europe/London")
OPEN = date(2026, 1, 1)


def _site():
    return Site.objects.create(code="example", name="Example Site", time_zone="Europe/London")


def _place(site):
    department = Department.objects.create(site=site, code="ASSY", name="Assembly")
    area = AssemblyCell.objects.create(
        site=site, code="LINE-1", name="Line 1", department=department)
    station = Station.objects.create(site=site, code="ST-01", name="Bench 1", cell=area)
    return department, area, station


def _shift(site, name, start, end, days=None, **extra):
    return Shift.objects.create(
        site=site, name=name, local_start=start, local_end=end,
        effective_from=extra.pop("effective_from", OPEN),
        effective_to=extra.pop("effective_to", None),
        working_days=days if days is not None else [1, 2, 3, 4, 5, 6, 7],
        **extra,
    )


def _assign(site, shift, name, **scope):
    return CalendarAssignment.objects.create(
        site=site, name=name, shift=shift,
        effective_from=scope.pop("effective_from", OPEN),
        effective_to=scope.pop("effective_to", None),
        department=scope.get("department"),
        assembly_area=scope.get("assembly_area"),
        workstation=scope.get("workstation"),
    )


def _at(year, month, day, hour, minute=0):
    return datetime(year, month, day, hour, minute, tzinfo=UTC)


def test_a_shift_that_crosses_midnight_ends_on_the_next_local_date():
    start, end, end_date = occurrence_bounds(date(2026, 1, 14), time(22, 0), time(6, 0), LONDON)
    assert end_date == date(2026, 1, 15)
    assert end - start == timedelta(hours=8)
    spring_start, spring_end, spring_date = occurrence_bounds(
        date(2026, 3, 28), time(22, 0), time(6, 0), LONDON)
    assert spring_date == date(2026, 3, 29)
    assert spring_end - spring_start == timedelta(hours=7)
    fall_start, fall_end, fall_date = occurrence_bounds(
        date(2026, 10, 24), time(22, 0), time(6, 0), LONDON)
    assert fall_date == date(2026, 10, 25)
    assert fall_end - fall_start == timedelta(hours=9)


@pytest.mark.django_db
def test_london_cross_midnight_shift_is_stored_as_local_time_and_read_in_utc():
    site = _site()
    _department, _area, station = _place(site)
    night = _shift(site, "Night", time(22, 0), time(6, 0))
    assignment = _assign(site, night, "Site nights")
    assert isinstance(Shift._meta.get_field("local_start"), TimeField)
    assert isinstance(Shift._meta.get_field("local_end"), TimeField)
    assert night.local_start == time(22, 0)
    result = planned_time(
        workstation=station, start=_at(2026, 1, 14, 21), end=_at(2026, 1, 15, 7))
    assert result["status"] == "ok"
    assert result["time_zone"] == "Europe/London"
    assert result["planned_minutes"] == 8 * 60
    segment = result["segments"][0]
    assert segment["kind"] == "planned_production"
    assert segment["local_start"].startswith("2026-01-14T22:00:00")
    assert segment["local_end"].startswith("2026-01-15T06:00:00")
    assert segment["start"].startswith("2026-01-14T22:00:00+00:00")
    assert segment["end"].startswith("2026-01-15T06:00:00+00:00")
    assert result["assignments"][0]["id"] == str(assignment.id)
    assert result["assignments"][0]["level"] == "site"


@pytest.mark.django_db
def test_london_spring_forward_night_is_shorter():
    site = _site()
    _department, _area, station = _place(site)
    _assign(site, _shift(site, "Night", time(22, 0), time(6, 0)), "Site nights")
    result = planned_time(
        workstation=station, start=_at(2026, 3, 28, 20), end=_at(2026, 3, 29, 8))
    assert result["status"] == "ok"
    assert result["planned_minutes"] == 7 * 60
    segment = result["segments"][0]
    assert segment["local_start"].startswith("2026-03-28T22:00:00")
    assert segment["local_end"].startswith("2026-03-29T06:00:00")
    assert segment["start"].startswith("2026-03-28T22:00:00+00:00")
    assert segment["end"].startswith("2026-03-29T05:00:00+00:00")


@pytest.mark.django_db
def test_london_fall_back_night_is_longer():
    site = _site()
    _department, _area, station = _place(site)
    _assign(site, _shift(site, "Night", time(22, 0), time(6, 0)), "Site nights")
    result = planned_time(
        workstation=station, start=_at(2026, 10, 24, 20), end=_at(2026, 10, 25, 8))
    assert result["status"] == "ok"
    assert result["planned_minutes"] == 9 * 60
    segment = result["segments"][0]
    assert segment["local_start"].startswith("2026-10-24T22:00:00+01:00")
    assert segment["local_end"].startswith("2026-10-25T06:00:00+00:00")
    assert segment["start"].startswith("2026-10-24T21:00:00+00:00")
    assert segment["end"].startswith("2026-10-25T06:00:00+00:00")


@pytest.mark.django_db
def test_a_day_shift_ends_on_its_start_date():
    site = _site()
    _department, _area, station = _place(site)
    _assign(site, _shift(site, "Days", time(6, 0), time(14, 0)), "Site days")
    result = planned_time(
        workstation=station, start=_at(2026, 1, 13, 0), end=_at(2026, 1, 14, 0))
    produced = [row for row in result["segments"] if row["kind"] == "planned_production"]
    assert result["status"] == "ok"
    assert result["planned_minutes"] == 8 * 60
    assert produced[0]["local_start"].startswith("2026-01-13T06:00:00")
    assert produced[0]["local_end"].startswith("2026-01-13T14:00:00")


@pytest.mark.django_db
@pytest.mark.parametrize(("level", "start_hour"), [
    ("site", 6),
    ("department", 7),
    ("assembly_area", 8),
    ("workstation", 9),
])
def test_more_specific_assignment_wins_and_is_named(level, start_hour):
    site = _site()
    department, area, station = _place(site)
    scopes = {
        "site": {},
        "department": {"department": department},
        "assembly_area": {"assembly_area": area},
        "workstation": {"workstation": station},
    }
    created = {}
    for name, hour in (("site", 6), ("department", 7), ("assembly_area", 8), ("workstation", 9)):
        created[name] = _assign(
            site, _shift(site, name, time(hour, 0), time(hour + 8, 0)), name, **scopes[name])
        if name == level:
            break
    result = planned_time(
        workstation=station, start=_at(2026, 1, 13, 12), end=_at(2026, 1, 13, 13))
    assert result["status"] == "ok"
    assert result["planned_minutes"] == 60
    assert result["conflicts"] == []
    assert result["assignments"] == [{
        "id": str(created[level].id),
        "name": level,
        "level": level,
        "shift": {"id": str(created[level].shift_id), "name": level},
        "effective_from": "2026-01-01",
        "effective_to": None,
    }]
    assert result["segments"][0]["assignment"]["level"] == level
    assert result["segments"][0]["shift"]["name"] == level
    assert created[level].shift.local_start == time(start_hour, 0)


@pytest.mark.django_db
def test_workstation_assignment_replaces_a_different_site_shift_for_that_day():
    site = _site()
    _department, _area, station = _place(site)
    _assign(site, _shift(site, "Site days", time(6, 0), time(14, 0)), "Site days")
    bench = _assign(
        site, _shift(site, "Bench", time(9, 0), time(17, 0)), "Bench days", workstation=station)
    early = planned_time(
        workstation=station, start=_at(2026, 1, 13, 6, 30), end=_at(2026, 1, 13, 7))
    assert early["status"] == "ok"
    assert early["planned_minutes"] == 0
    assert early["segments"] == []
    assert early["conflicts"] == []
    assert early["assignments"][0]["id"] == str(bench.id)
    assert early["assignments"][0]["level"] == "workstation"
    midday = planned_time(
        workstation=station, start=_at(2026, 1, 13, 12), end=_at(2026, 1, 13, 13))
    assert midday["status"] == "ok"
    assert midday["planned_minutes"] == 60
    assert midday["segments"][0]["shift"]["name"] == "Bench"
    assert midday["segments"][0]["assignment"]["name"] == "Bench days"


@pytest.mark.django_db
def test_day_and_night_at_the_same_level_do_not_conflict():
    site = _site()
    _department, _area, station = _place(site)
    _assign(site, _shift(site, "Days", time(6, 0), time(14, 0)), "Site days")
    _assign(site, _shift(site, "Nights", time(22, 0), time(6, 0)), "Site nights")
    result = planned_time(
        workstation=station, start=_at(2026, 1, 13, 6), end=_at(2026, 1, 13, 23, 30))
    assert result["status"] == "ok"
    assert result["conflicts"] == []
    assert result["planned_minutes"] == (8 * 60) + 90
    names = {row["shift"]["name"] for row in result["segments"]}
    assert names == {"Days", "Nights"}


@pytest.mark.django_db
def test_two_assignments_at_the_same_level_that_disagree_are_a_conflict():
    site = _site()
    _department, _area, station = _place(site)
    early = _assign(
        site, _shift(site, "Early", time(6, 0), time(14, 0)), "Early bench", workstation=station)
    late = _assign(
        site, _shift(site, "Late", time(7, 0), time(15, 0)), "Late bench", workstation=station)
    result = planned_time(
        workstation=station, start=_at(2026, 1, 13, 12), end=_at(2026, 1, 13, 13))
    assert result["status"] == "conflict"
    assert result["planned_minutes"] is None
    assert result["segments"] == []
    assert result["assignments"] == []
    named = {row["id"] for row in result["conflicts"][0]["assignments"]}
    assert named == {str(early.id), str(late.id)}
    assert result["conflicts"][0]["level"] == "workstation"


@pytest.mark.django_db
def test_missing_when_no_assignment_covers_the_workstation():
    site = _site()
    _department, _area, station = _place(site)
    product = Product.objects.create(site=site, code="WIDGET", name="Widget")
    operation = Operation.objects.create(site=site, code="OP10", name="Assemble")
    ProductionJob.objects.create(
        site=site, job_number="J-OPEN", product=product, operation=operation, station=station,
        quantity_mode="BATCH", planned_quantity=30)
    result = planned_time(
        workstation=station, start=_at(2026, 1, 13, 6), end=_at(2026, 1, 13, 14))
    assert result["status"] == "missing"
    assert result["planned_minutes"] is None
    assert result["segments"] == []
    assert result["assignments"] == []
    assert result["conflicts"] == []


@pytest.mark.django_db
def test_an_assignment_outside_the_interval_is_still_missing():
    site = _site()
    _department, _area, station = _place(site)
    _assign(
        site, _shift(site, "Days", time(6, 0), time(14, 0)), "March only",
        effective_from=date(2026, 3, 1), effective_to=date(2026, 3, 31))
    result = planned_time(
        workstation=station, start=_at(2026, 1, 13, 6), end=_at(2026, 1, 13, 14))
    assert result["status"] == "missing"
    assert result["planned_minutes"] is None


@pytest.mark.django_db
def test_job_duration_is_not_an_input_to_planned_time():
    site = _site()
    _department, area, station = _place(site)
    _assign(site, _shift(site, "Days", time(6, 0), time(14, 0)), "Site days")
    product = Product.objects.create(site=site, code="WIDGET", name="Widget")
    operation = Operation.objects.create(site=site, code="OP10", name="Assemble")
    job = ProductionJob.objects.create(
        site=site, job_number="J-SHORT", product=product, operation=operation, station=station,
        cell=area, quantity_mode="BATCH", planned_quantity=1)
    assert list(inspect.signature(planned_time).parameters) == ["workstation", "start", "end"]
    source = inspect.getsource(calendar_services)
    assert "ProductionJob" not in source
    assert "ProductionSession" not in source
    result = planned_time(
        workstation=station, start=_at(2026, 1, 13, 6), end=_at(2026, 1, 13, 14))
    assert result["planned_minutes"] == 8 * 60
    assert str(job.id) not in str(result)
    with CaptureQueriesContext(connection) as captured:
        again = planned_time(
            workstation=station, start=_at(2026, 1, 13, 6), end=_at(2026, 1, 13, 14))
    sql = " ".join(query["sql"] for query in captured.captured_queries).lower()
    assert "jobs_" not in sql
    assert again["planned_minutes"] == 8 * 60


@pytest.mark.django_db
def test_a_workstation_with_no_area_uses_the_site_and_not_a_new_area():
    site = _site()
    department = Department.objects.create(site=site, code="ASSY", name="Assembly")
    before = AssemblyCell.objects.count()
    bare = Station.objects.create(site=site, code="TABLET", name="Shared tablet")
    _assign(
        site, _shift(site, "Department days", time(6, 0), time(14, 0)), "Department",
        department=department)
    missing = planned_time(
        workstation=bare, start=_at(2026, 1, 13, 12), end=_at(2026, 1, 13, 13))
    assert missing["status"] == "missing"
    site_assignment = _assign(site, _shift(site, "Site days", time(8, 0), time(16, 0)), "Site")
    result = planned_time(
        workstation=bare, start=_at(2026, 1, 13, 12), end=_at(2026, 1, 13, 13))
    assert AssemblyCell.objects.count() == before
    assert result["status"] == "ok"
    assert result["planned_minutes"] == 60
    assert result["assignments"][0]["id"] == str(site_assignment.id)
    assert result["assignments"][0]["level"] == "site"


@pytest.mark.django_db
def test_break_holiday_overtime_non_production_and_exceptions_change_planned_minutes():
    site = _site()
    _department, _area, station = _place(site)
    days = _shift(site, "Days", time(6, 0), time(14, 0), days=[1, 2, 3, 4, 5])
    _assign(site, days, "Site days")
    Break.objects.create(
        site=site, name="Lunch", shift=days, local_start=time(12, 0), local_end=time(12, 30),
        effective_from=OPEN)
    with_break = planned_time(
        workstation=station, start=_at(2026, 1, 13, 6), end=_at(2026, 1, 13, 14))
    assert with_break["status"] == "ok"
    assert with_break["planned_minutes"] == (8 * 60) - 30
    assert {row["kind"] for row in with_break["segments"]} == {"planned_production", "break"}

    PlannedNonProduction.objects.create(
        site=site, name="Briefing", shift=days, local_start=time(10, 0), local_end=time(10, 15),
        effective_from=OPEN, effective_to=date(2026, 1, 13))
    with_briefing = planned_time(
        workstation=station, start=_at(2026, 1, 13, 6), end=_at(2026, 1, 13, 14))
    assert with_briefing["planned_minutes"] == (8 * 60) - 30 - 15
    assert "planned_non_production" in {row["kind"] for row in with_briefing["segments"]}

    Holiday.objects.create(
        site=site, name="Shutdown", effective_from=date(2026, 1, 14),
        effective_to=date(2026, 1, 14))
    holiday = planned_time(
        workstation=station, start=_at(2026, 1, 14, 6), end=_at(2026, 1, 14, 14))
    assert holiday["status"] == "ok"
    assert holiday["planned_minutes"] == 0
    assert holiday["segments"][0]["kind"] == "holiday"

    assert date(2026, 1, 10).isoweekday() == 6
    Overtime.objects.create(
        site=site, name="Saturday extra", local_start=time(8, 0), local_end=time(12, 0),
        effective_from=date(2026, 1, 10), effective_to=date(2026, 1, 10))
    saturday = planned_time(
        workstation=station, start=_at(2026, 1, 10, 8), end=_at(2026, 1, 10, 12))
    assert saturday["status"] == "ok"
    assert saturday["planned_minutes"] == 4 * 60
    assert saturday["segments"][0]["kind"] == "overtime"

    CalendarException.objects.create(
        site=site, name="Training", kind=CalendarException.Kind.REPLACE, shift=days,
        local_start=time(8, 0), local_end=time(12, 0),
        effective_from=date(2026, 1, 15), effective_to=date(2026, 1, 15))
    replaced = planned_time(
        workstation=station, start=_at(2026, 1, 15, 0), end=_at(2026, 1, 16, 0))
    assert replaced["planned_minutes"] == 4 * 60
    assert replaced["segments"][0]["local_start"].startswith("2026-01-15T08:00:00")
    assert replaced["segments"][0]["local_end"].startswith("2026-01-15T12:00:00")

    CalendarException.objects.create(
        site=site, name="Stocktake", kind=CalendarException.Kind.CANCEL, shift=days,
        effective_from=date(2026, 1, 16), effective_to=date(2026, 1, 16))
    cancelled = planned_time(
        workstation=station, start=_at(2026, 1, 16, 6), end=_at(2026, 1, 16, 14))
    assert cancelled["status"] == "ok"
    assert cancelled["planned_minutes"] == 0
    assert cancelled["segments"] == []
    assert cancelled["assignments"][0]["level"] == "site"


@pytest.mark.django_db
def test_a_simple_rotation_selects_days_inside_its_cycle():
    site = _site()
    _department, _area, station = _place(site)
    assert date(2026, 1, 5).isoweekday() == 1
    rotating = _shift(
        site, "Rotating days", time(6, 0), time(14, 0),
        rotation_anchor=date(2026, 1, 5), rotation_length=8, rotation_on=[0, 1, 2, 3])
    _assign(site, rotating, "Crew A")
    on_cycle = planned_time(
        workstation=station, start=_at(2026, 1, 5, 6), end=_at(2026, 1, 5, 14))
    off_cycle = planned_time(
        workstation=station, start=_at(2026, 1, 9, 6), end=_at(2026, 1, 9, 14))
    assert on_cycle["status"] == "ok"
    assert on_cycle["planned_minutes"] == 8 * 60
    assert off_cycle["status"] == "ok"
    assert off_cycle["planned_minutes"] == 0
    assert off_cycle["segments"] == []
