"""Hour-by-hour counts for the operator cockpit.

Each bucket is summed from recorded quantity, quality, and pause rows for one
clock hour. Nothing here stores a target. When the workstation has an open
shift, the hours run from that shift's start through ``as_of``. Otherwise they
run from the job's first start. The target is the approved standard pace for
the elapsed time in that hour, and it is null while no standard is in force.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from django.db.models import Q

from apps.events.models import EventType, ProductionEvent, QuantityCategory
from apps.jobs.models import JobState, PauseInterval, ProductionJob, ProductionSession
from apps.jobs.projector import SERVICE_ACTOR
from apps.oee.assemble import _run_context, _standards
from apps.quality.policy import EXPLICIT, GOOD_BY_DEFAULT
from apps.quality.projector import QUALITY_EVENTS
from engines.oee import resolve_standard

_MAX_HOURS = 48


def build_hour_by_hour(*, station, job_id, shift_window, now: datetime) -> list[dict]:
    """Newest hour first, including the current hour even when nothing is recorded yet."""

    zone = ZoneInfo(station.site.time_zone)
    job = ProductionJob.objects.filter(pk=job_id).first()
    if shift_window is not None:
        origin = shift_window[0]
        station_wide = True
    else:
        origin = _job_origin(job, station, now)
        station_wide = False
    if origin > now:
        origin = now

    hours = _clock_hours(origin, now, zone)
    tallies = _event_tallies(station.id, job_id, origin, now, zone, station_wide=station_wide)
    pauses = _pauses(station.id, job_id, origin, now, station_wide=station_wide)
    sessions = _window_sessions(station, job, origin, now, station_wide=station_wide)
    standards = _standards((), sessions, job)

    buckets = []
    for start_local in hours:
        start = start_local.astimezone(UTC)
        end = (start_local + timedelta(hours=1)).astimezone(UTC)
        active_start = max(origin, start)
        active_end = min(now, end)
        elapsed = 0
        if active_end > active_start:
            elapsed = int((active_end - active_start).total_seconds())
        good, scrap = _finish_tallies(tallies.get(start.isoformat(), {}))
        downtime = _rounded_minutes(_pause_seconds(pauses, active_start, active_end))
        moment = active_start if active_start < now else now
        target = None
        if standards:
            # A shift-wide hour can belong to an earlier job, so the pace is the
            # standard of the job that ran that hour, not of the job on screen.
            owner = _hour_owner(sessions, active_start, active_end) or job
            if owner is not None:
                owner_sessions = [row for row in sessions if row.job_id == owner.id]
                cell_id, staffing = _run_context(owner, owner_sessions, moment)
                version = resolve_standard(
                    standards, str(owner.product_id), str(owner.operation_id),
                    moment, cell_id, staffing,
                    station_id=str(owner.station_id) if owner.step_sequence is not None else None)
                if version is not None:
                    target = _target_pieces(elapsed, version.cycle_milliseconds)
        buckets.append({
            "hour_start": start.isoformat(),
            "hour_end": end.isoformat(),
            "label": start_local.strftime("%H:%M"),
            "good_qty": good,
            "scrap_qty": scrap,
            "downtime_minutes": downtime,
            "target_qty": target,
            "is_current": start <= now < end,
        })
    return buckets


def target_pieces(elapsed_seconds: int, cycle_milliseconds: int) -> int:
    """Standard pieces for ``elapsed_seconds``, rounded half up.

    The operator hour board and the site pace chart both use this rounding.
    """

    return _target_pieces(elapsed_seconds, cycle_milliseconds)


def _target_pieces(elapsed_seconds: int, cycle_milliseconds: int) -> int:
    """Standard pieces for ``elapsed_seconds``, rounded half up."""

    if elapsed_seconds <= 0 or cycle_milliseconds <= 0:
        return 0
    elapsed_ms = elapsed_seconds * 1000
    return (elapsed_ms + cycle_milliseconds // 2) // cycle_milliseconds


def _rounded_minutes(seconds: int) -> int:
    if seconds <= 0:
        return 0
    return (seconds + 30) // 60


def _clock_hours(origin: datetime, now: datetime, zone: ZoneInfo) -> list[datetime]:
    """Newest clock hour first, so a long run still includes the live hour."""

    last = now.astimezone(zone).replace(minute=0, second=0, microsecond=0)
    first = origin.astimezone(zone).replace(minute=0, second=0, microsecond=0)
    hours = []
    cursor = last
    while cursor >= first and len(hours) < _MAX_HOURS:
        hours.append(cursor)
        prev = cursor - timedelta(hours=1)
        if prev >= cursor:
            break
        cursor = prev
    return hours


def _job_origin(job, station, now: datetime) -> datetime:
    if job is None:
        return now
    started = (JobState.objects.filter(job_id=job.id)
               .values_list("first_started_at", flat=True).first())
    if started is not None:
        return started
    session_start = (ProductionSession.objects.filter(job=job, station=station)
                     .order_by("started_at")
                     .values_list("started_at", flat=True).first())
    return session_start or now


def _window_sessions(station, job, origin, now, *, station_wide: bool):
    """Sessions that can own an hour: the whole station's when the shift is open."""

    rows = ProductionSession.objects.filter(
        station=station, started_at__lt=now,
    ).filter(Q(ended_at__isnull=True) | Q(ended_at__gt=origin))
    rows = rows.select_related("job", "job__product")
    if not station_wide:
        if job is None:
            return []
        rows = rows.filter(job=job)
    return list(rows.order_by("started_at"))


def _hour_owner(sessions, start, end):
    """The job that ran most of this hour, so the hour is paced against its standard.

    A shift-wide list can hold more than one job. Reading the current job's
    standard would pace an earlier job's hour against the wrong product. An
    hour no session covers has no owner, and the caller keeps the job on screen.
    """

    best = None
    best_seconds = 0
    for session in sessions:
        finish = end if session.ended_at is None else min(session.ended_at, end)
        began = max(session.started_at, start)
        seconds = (finish - began).total_seconds()
        if seconds > best_seconds:
            best, best_seconds = session.job, seconds
    return best


def _event_tallies(station_id, job_id, origin, now, zone, *, station_wide: bool) -> dict:
    processed = Q(
        event_type=EventType.QUANTITY_RECORDED,
        quantity_category=QuantityCategory.PROCESSED,
        session_id__isnull=False,
        payload__actor_method=SERVICE_ACTOR,
    )
    rows = (ProductionEvent.objects.filter(
        station_id=station_id,
        occurred_at__gte=origin,
        occurred_at__lte=now,
        job_id__isnull=False,
    ).filter(processed | Q(event_type__in=QUALITY_EVENTS)))
    if not station_wide:
        rows = rows.filter(job_id=job_id)
    rows = rows.values(
        "occurred_at", "quantity", "quantity_category", "event_type", "job_id",
        "job__quality_policy__code",
    )
    tallies: dict = {}
    for row in rows:
        quantity = row["quantity"] or 0
        if quantity <= 0:
            continue
        hour = row["occurred_at"].astimezone(zone).replace(minute=0, second=0, microsecond=0)
        by_job = tallies.setdefault(hour.astimezone(UTC).isoformat(), {})
        bucket = by_job.setdefault(row["job_id"], {
            "processed": 0,
            "explicit_good": 0,
            "scrap": 0,
            "policy": row["job__quality_policy__code"] or EXPLICIT,
        })
        category = row["quantity_category"]
        if (row["event_type"] == EventType.QUANTITY_RECORDED
                and category == QuantityCategory.PROCESSED):
            bucket["processed"] += quantity
        elif category in (QuantityCategory.FIRST_PASS_SCRAP, QuantityCategory.REWORK_SCRAP):
            bucket["scrap"] += quantity
        elif category in (QuantityCategory.FIRST_PASS_GOOD, QuantityCategory.REWORK_ACCEPTED):
            bucket["explicit_good"] += quantity
    return tallies


def _finish_tallies(by_job: dict) -> tuple[int, int]:
    good = 0
    scrap = 0
    for bucket in by_job.values():
        piece_scrap = bucket["scrap"]
        scrap += piece_scrap
        if bucket["policy"] == GOOD_BY_DEFAULT:
            good += max(0, bucket["processed"] - piece_scrap)
        else:
            good += bucket["explicit_good"]
    return good, scrap


def _pauses(station_id, job_id, origin, now, *, station_wide: bool):
    rows = PauseInterval.objects.filter(
        session__station_id=station_id,
        started_at__lt=now,
    ).filter(Q(ended_at__isnull=True) | Q(ended_at__gt=origin))
    if not station_wide:
        rows = rows.filter(session__job_id=job_id)
    pauses = []
    for started_at, ended_at in rows.values_list("started_at", "ended_at"):
        finish = ended_at if ended_at is not None and ended_at < now else now
        if finish > started_at:
            pauses.append((started_at, finish))
    return pauses


def _pause_seconds(pauses, start, end) -> int:
    total = 0
    for began, finished in pauses:
        overlap_start = max(began, start)
        overlap_end = min(finished, end)
        if overlap_end > overlap_start:
            total += int((overlap_end - overlap_start).total_seconds())
    return total
