"""An operator's manual job list for one workstation and one local day.

Adding, reordering, and removing change only this list. They do not start a
job, change its status, or write a production event. There is no optimiser.
When the operator has confirmed a shift at this workstation, the day is the
local date that shift started. Otherwise it is today's date at the site.
"""

from __future__ import annotations

import uuid
from zoneinfo import ZoneInfo

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.jobs.models import (
    JobStatus,
    ManualSchedule,
    ManualScheduleEntry,
    ProductionJob,
)
from apps.jobs.scan import create_from_scan
from apps.masterdata.models import Station
from apps.participation.models import ParticipationInterval

MAX_ENTRIES = 100
_POSITION_OFFSET = 100_000
_ENTRY_WITH = (
    "job__state", "job__state__current_session", "job__product", "job__operation",
    "job__station", "job__quality_policy",
)


class ScheduleError(Exception):
    def __init__(self, message, *, code="validation_error", status_code=400, details=None):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code
        self.details = details


def current(*, workstation_id, operator, now=None):
    """The list for this workstation and the operator's current day or shift.

    Reading does not create a row and does not change a job.
    """
    station = _station(workstation_id)
    local_date, shift, period = _period(station, operator, now)
    schedule = ManualSchedule.objects.filter(
        workstation=station, local_date=local_date).first()
    entries = _entries(schedule)
    return station, local_date, shift, period, schedule, _open(entries), _completed(entries)


def add_job(*, workstation_id, job_id, operator, now=None):
    """Append a job. A job already on the list stays where it is."""
    station = _station(workstation_id)
    job = _job(job_id, station)
    _refuse_completed(job)
    local_date, _shift_row, _kind = _period(station, operator, now)
    with transaction.atomic():
        schedule = _locked(station, local_date, operator)
        existing = schedule.entries.filter(job=job).first()
        if existing is not None:
            return schedule, existing, False
        count = schedule.entries.count()
        if count >= MAX_ENTRIES:
            raise ScheduleError(
                "This schedule already has 100 jobs.",
                code="schedule_full", status_code=409)
        last = schedule.entries.order_by("-position").values_list("position", flat=True).first()
        entry = ManualScheduleEntry.objects.create(
            schedule=schedule, job=job, position=(last or 0) + 1, added_by=operator)
    return schedule, entry, True


def create_and_add(*, actor, code, station_id, target, product_id=None, order_id=None,
                   planned_quantity=None, operation_id=None, now=None):
    """Create the scanned job without starting it, then put it on the list.

    An open job for that scan is added and is not started again.
    """
    with transaction.atomic():
        result = create_from_scan(
            actor=actor, code=code, station_id=station_id, target=target,
            product_id=product_id, order_id=order_id, planned_quantity=planned_quantity,
            operation_id=operation_id, start=False)
        schedule, entry, added = add_job(
            workstation_id=station_id, job_id=result.job.pk, operator=actor.user, now=now)
    return result, schedule, entry, added


def reorder(*, workstation_id, entry_ids, operator, now=None):
    """Put the jobs still to do in the order the operator sent.

    Completed jobs stay on the list and are not part of this order. Their
    positions are left as they are. No job status changes.
    """
    station = _station(workstation_id)
    local_date, _shift_row, _kind = _period(station, operator, now)
    requested = _id_list(entry_ids)
    with transaction.atomic():
        schedule = (ManualSchedule.objects.select_for_update()
                    .filter(workstation=station, local_date=local_date).first())
        if schedule is None:
            raise ScheduleError("There is no schedule to reorder.", code="not_found",
                                status_code=404)
        entries = list(schedule.entries.select_related("job__state"))
        open_entries = [entry for entry in entries if not _done(entry)]
        open_ids = [str(entry.id) for entry in open_entries]
        if requested != [] and _duplicates(requested):
            raise ScheduleError("Each job can be listed once.", code="validation_error",
                                details={"field": "entries"})
        if set(requested) != set(open_ids) or len(requested) != len(open_ids):
            raise ScheduleError(
                "Reorder the jobs still to do, and only those jobs.",
                code="validation_error", details={"field": "entries"})
        if not requested:
            return schedule
        by_id = {str(entry.id): entry for entry in open_entries}
        ordered = [by_id[entry_id] for entry_id in requested]
        positions = sorted(entry.position for entry in open_entries)
        for entry in ordered:
            entry.position += _POSITION_OFFSET
            entry.save(update_fields=["position"])
        for entry, position in zip(ordered, positions, strict=True):
            entry.position = position
            entry.save(update_fields=["position"])
    return schedule


def remove(*, entry_id):
    """Take a job off the list. The job itself is unchanged."""
    found = ManualScheduleEntry.objects.filter(pk=entry_id).only("schedule_id").first()
    if found is None:
        raise ScheduleError("That schedule row was not found.", code="not_found",
                            status_code=404, details={"field": "entry"})
    with transaction.atomic():
        schedule = ManualSchedule.objects.select_for_update().get(pk=found.schedule_id)
        entry = schedule.entries.select_for_update().filter(pk=found.pk).first()
        if entry is None:
            raise ScheduleError("That schedule row was not found.", code="not_found",
                                status_code=404, details={"field": "entry"})
        entry.delete()
        _renumber(schedule)
    return schedule


def _entries(schedule):
    if schedule is None:
        return []
    return list(schedule.entries.select_related(*_ENTRY_WITH).order_by("position", "id"))


def _open(entries):
    return [entry for entry in entries if not _done(entry)]


def _completed(entries):
    done_rows = [entry for entry in entries if _done(entry)]
    done_rows.sort(
        key=lambda entry: (
            entry.job.state.completed_at or entry.added_at,
            entry.added_at,
        ),
        reverse=True,
    )
    return done_rows


def _done(entry):
    return entry.job.state.status == JobStatus.COMPLETED


def _period(station, operator, now):
    moment = now or timezone.now()
    zone = ZoneInfo(station.site.time_zone)
    interval = (ParticipationInterval.objects.filter(
        operator=operator, workstation=station, ended_at__isnull=True)
        .select_related("scheduled_shift").order_by("started_at").first())
    if interval is not None:
        local_date = interval.started_at.astimezone(zone).date()
        return local_date, interval.scheduled_shift, "shift"
    return moment.astimezone(zone).date(), None, "day"


def _locked(station, local_date, operator):
    row = (ManualSchedule.objects.select_for_update()
           .filter(workstation=station, local_date=local_date).first())
    if row is not None:
        return row
    try:
        with transaction.atomic():
            return ManualSchedule.objects.create(
                workstation=station, local_date=local_date, created_by=operator)
    except IntegrityError:
        return (ManualSchedule.objects.select_for_update()
                .get(workstation=station, local_date=local_date))


def _renumber(schedule):
    entries = list(schedule.entries.order_by("position", "id"))
    for entry in entries:
        entry.position += _POSITION_OFFSET
        entry.save(update_fields=["position"])
    for index, entry in enumerate(entries, start=1):
        entry.position = index
        entry.save(update_fields=["position"])


def _station(workstation_id):
    station = (Station.objects.filter(pk=_uuid(workstation_id, "workstation"), is_active=True)
               .select_related("site").first())
    if station is None:
        raise ScheduleError("Unknown workstation.", code="not_found", status_code=404,
                            details={"field": "workstation"})
    return station


def _job(job_id, station):
    job = (ProductionJob.objects.filter(pk=_uuid(job_id, "job"))
           .select_related("state", "site").first())
    if job is None:
        raise ScheduleError("Unknown job.", code="not_found", status_code=404,
                            details={"field": "job"})
    if job.site_id != station.site_id:
        raise ScheduleError("The job is at another site.", code="site_mismatch",
                            status_code=409, details={"field": "job"})
    return job


def _refuse_completed(job):
    if job.state.status == JobStatus.COMPLETED:
        raise ScheduleError(
            "A completed job is not added. It is already done.",
            code="job_completed", status_code=409, details={"field": "job"})


def _id_list(entry_ids):
    if not isinstance(entry_ids, list):
        raise ScheduleError("entries must be a list of ids.", code="validation_error",
                            details={"field": "entries"})
    cleaned = []
    for entry_id in entry_ids:
        text = str(entry_id)
        if not text:
            raise ScheduleError("entries must be a list of ids.", code="validation_error",
                                details={"field": "entries"})
        cleaned.append(text)
    return cleaned


def _duplicates(values):
    return len(values) != len(set(values))


def _uuid(value, field):
    if isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        raise ScheduleError(f"{field} must be an id.", code="validation_error",
                            details={"field": field}) from None
