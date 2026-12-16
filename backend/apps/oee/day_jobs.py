"""The jobs that belong to one site-local day at one workstation.

Read-only. A job belongs to the day when either:

* it had a production session overlapping the day's window, so it ran, was
  paused, or was suspended across that day; or
* it was put on that workstation's manual schedule for that local date, so it
  was planned for the day even if no time was recorded.

The window is the timeline's own day window, including a shift that started the
day before, so this list and the shift timeline agree about the day.
"""

from __future__ import annotations

from zoneinfo import ZoneInfo

from django.db.models import Q
from django.utils import timezone

from apps.jobs.models import JobStatus, ManualSchedule, ProductionJob, ProductionSession
from apps.oee.timeline import day_window, get_station, parse_day

_JOB_WITH = ("state", "state__current_session", "product", "operation", "station")
_STATUS_RANK = {
    JobStatus.IN_PROGRESS: 0,
    JobStatus.SUSPENDED: 1,
    JobStatus.NOT_STARTED: 2,
    JobStatus.COMPLETED: 3,
}


def day_jobs(station_id, day: str | None = None, *, now=None) -> dict:
    """Jobs for ``day`` (YYYY-MM-DD, or the site's today when empty)."""

    station = get_station(station_id)
    zone = ZoneInfo(station.site.time_zone)
    local_date = parse_day(day, station)
    window_start, window_end, _status, _shifts, _calendar = day_window(
        station, local_date, zone)

    ran = set(
        ProductionSession.objects.filter(station=station, started_at__lt=window_end)
        .filter(Q(ended_at__isnull=True) | Q(ended_at__gt=window_start))
        .values_list("job_id", flat=True))
    scheduled = {
        job_id for job_id in
        ManualSchedule.objects.filter(workstation=station, local_date=local_date)
        .values_list("entries__job_id", flat=True)
        if job_id is not None
    }

    jobs = [
        _job_row(job, ran=job.id in ran, scheduled=job.id in scheduled)
        for job in ProductionJob.objects.filter(id__in=ran | scheduled)
        .select_related(*_JOB_WITH)
    ]
    jobs.sort(key=lambda row: (
        row["status_rank"], row["job_number"]))
    return {
        "workstation": {"id": str(station.id), "code": station.code, "name": station.name},
        "date": local_date.isoformat(),
        "time_zone": station.site.time_zone,
        "as_of": (now or timezone.now()).isoformat(),
        "window": {"start": window_start.isoformat(), "end": window_end.isoformat()},
        "rule": (
            "A job is listed when it had a production session on this day, or was on "
            "this workstation's schedule for this day."
        ),
        "jobs": jobs,
    }


def _job_row(job, *, ran: bool, scheduled: bool) -> dict:
    state = job.state
    session = state.current_session
    return {
        "id": job.id,
        "job_number": job.job_number,
        "product_code": job.product.code,
        "product_name": job.product.name,
        "operation_name": job.operation.name,
        "status": state.status,
        "status_rank": _STATUS_RANK.get(state.status, 4),
        "current_session_status": None if session is None else session.state,
        "short_closed": state.short_closed,
        "over_produced": state.over_produced,
        "planned_quantity": job.planned_quantity,
        "current_planned_quantity": state.current_planned_quantity,
        "processed_total": state.processed_total,
        "ran": ran,
        "scheduled": scheduled,
    }
