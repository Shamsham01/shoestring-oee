"""Idle gaps: planned production with no production session at a workstation.

Gaps are derived from the calendar read model and production sessions on every
read. They are not stored. A gap longer than the workstation's threshold is an
Availability loss for its whole length, whether or not someone has declared a
reason for it (docs/07 R12, docs/15 section 6.1). A break or planned
non-production is not planned production, so it ends a gap.
"""

from __future__ import annotations

from datetime import timedelta

from django.db.models import Q

from apps.calendar.services import KIND_OVERTIME, KIND_PRODUCTION, CalendarError, planned_time
from apps.jobs.models import ProductionSession
from engines.oee import Pause

PLANNED_KINDS = {KIND_PRODUCTION, KIND_OVERTIME}
# How far either side of a window is read so a gap that starts before the window
# is still judged on its whole length.
CONTEXT = timedelta(hours=16)


def threshold_minutes(station) -> int:
    value = station.idle_gap_threshold_minutes
    if value is None:
        value = station.site.idle_gap_threshold_minutes
    return int(value)


def merge(spans):
    merged = []
    for start, end in sorted(spans):
        if end <= start:
            continue
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def subtract(spans, holes):
    holes = merge(holes)
    out = []
    for start, end in merge(spans):
        cursor = start
        for hole_start, hole_end in holes:
            if hole_end <= cursor or hole_start >= end:
                continue
            if hole_start > cursor:
                out.append((cursor, hole_start))
            cursor = max(cursor, hole_end)
        if cursor < end:
            out.append((cursor, end))
    return out


def idle_runs(planned, sessions):
    """Maximal runs of planned time with no session."""

    return subtract(planned, sessions)


def idle_loss_spans(station, start, end, as_of, session_rows=None) -> list:
    """Idle runs longer than the threshold, clipped to [start, min(end, as_of)).

    ``session_rows`` lets a caller that already loaded the workstation's sessions
    pass them in instead of reading them again. The result is the same.
    """

    upto = min(end, as_of)
    if upto <= start:
        return []
    low = start - CONTEXT
    high = min(upto + CONTEXT, as_of)
    try:
        calendar = planned_time(workstation=station, start=low, end=high)
    except CalendarError:
        return []
    if calendar["status"] != "ok":
        return []
    from django.utils.dateparse import parse_datetime

    planned = []
    for segment in calendar["segments"]:
        if segment["kind"] not in PLANNED_KINDS:
            continue
        planned.append((parse_datetime(segment["start"]), parse_datetime(segment["end"])))
    if session_rows is None:
        session_rows = (
            ProductionSession.objects.filter(station=station, started_at__lt=high)
            .filter(Q(ended_at__isnull=True) | Q(ended_at__gt=low))
            .only("started_at", "ended_at")
        )
    sessions = [
        (row.started_at, row.ended_at or as_of)
        for row in session_rows
        if row.started_at < high and (row.ended_at is None or row.ended_at > low)
    ]
    limit = threshold_minutes(station) * 60
    out = []
    for run_start, run_end in idle_runs(planned, sessions):
        if (run_end - run_start).total_seconds() <= limit:
            continue
        clipped = (max(run_start, start), min(run_end, upto))
        if clipped[1] > clipped[0]:
            out.append(clipped)
    return out


def idle_loss_pauses(station, start, end, as_of, session_rows=None) -> tuple[Pause, ...]:
    """Idle losses in the engine's own shape: verified losses outside any session."""

    return tuple(Pause(start=s, end=e, verified=True)
                 for s, e in idle_loss_spans(station, start, end, as_of, session_rows))


def seconds(spans) -> int:
    return int(sum((end - start).total_seconds() for start, end in spans))
