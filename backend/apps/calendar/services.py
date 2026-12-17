"""Planned time for one workstation over a UTC interval.

The only inputs are the workstation and the interval. Job duration is not an
input and is not read. Missing and conflicting calendars return no planned-minute
total. This does not calculate Availability or OEE.
"""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from django.db.models import Q
from django.utils import timezone as django_timezone

from apps.calendar.models import (
    LEVEL_ASSEMBLY_AREA,
    LEVEL_DEPARTMENT,
    LEVEL_SITE,
    LEVEL_WORKSTATION,
    Break,
    CalendarAssignment,
    CalendarException,
    Holiday,
    Overtime,
    PlannedNonProduction,
    scope_level,
)
from apps.calendar.spans import (
    crosses_midnight,
    fits_inside,
    occurrence_bounds,
    offset_seconds,
    subwindow_bounds,
    window_seconds,
)
from apps.masterdata.models import Station

KIND_PRODUCTION = "planned_production"
KIND_BREAK = "break"
KIND_HOLIDAY = "holiday"
KIND_OVERTIME = "overtime"
KIND_NON_PRODUCTION = "planned_non_production"
_LEVELS = (LEVEL_WORKSTATION, LEVEL_ASSEMBLY_AREA, LEVEL_DEPARTMENT, LEVEL_SITE)
_LEVEL_ORDER = {level: index for index, level in enumerate(_LEVELS)}
_MAX_INTERVAL = timedelta(days=366)

# Calendar rows for one workstation do not change inside a single read, so a
# request that asks for many overlapping intervals (the hourly trend asks once
# per bucket) reads them once. The scope is opened by the caller; outside one,
# nothing is kept and every call reads its own rows.
_ROW_CACHE: ContextVar[dict | None] = ContextVar("calendar_row_cache", default=None)


@contextmanager
def calendar_rows_cached():
    """Keep each station's calendar rows for the duration of one read."""

    token = _ROW_CACHE.set({})
    try:
        yield
    finally:
        _ROW_CACHE.reset(token)


class CalendarError(Exception):
    def __init__(self, message, *, code="validation_error", status_code=400, details=None):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code
        self.details = details


@dataclass
class _Cut:
    start: datetime
    end: datetime
    kind: str
    row: object


@dataclass
class _Segment:
    kind: str
    start: datetime
    end: datetime
    assignment: CalendarAssignment | None
    shift_id: object
    shift_name: str | None
    source_type: str | None
    source_id: object
    source_name: str | None


@dataclass
class _Occurrence:
    assignment: CalendarAssignment
    start: datetime
    end: datetime
    day: object
    local_start: object
    local_end: object
    exception: CalendarException | None


def planned_time(*, workstation, start, end):
    """Return planned segments for ``workstation`` over the UTC interval [start, end).

    ``workstation`` is a station or its id. ``start`` and ``end`` are timezone-aware.
    The result status is ``ok``, ``missing``, or ``conflict``. ``planned_minutes``
    is null for missing and conflict. No job field is accepted.
    """

    station = _station(workstation)
    start, end = _interval(start, end)
    zone = ZoneInfo(station.site.time_zone)
    first_day = (start - timedelta(hours=36)).astimezone(zone).date()
    last_day = end.astimezone(zone).date()
    touched_start = start.astimezone(zone).date()
    touched_end = (end - timedelta(microseconds=1)).astimezone(zone).date()

    assignments = _assignments(station)
    exceptions = _scoped(CalendarException, station, with_shift=True)
    holidays = _scoped(Holiday, station, with_shift=False)
    non_production = _scoped(PlannedNonProduction, station, with_shift=True)
    overtime_rows = _scoped(Overtime, station, with_shift=True)
    breaks = _breaks(station, assignments)

    occurrences = []
    conflicts = []
    owned_days = set()
    for day in _days(first_day, last_day):
        level, rows = _owning(assignments, day)
        if level is None:
            continue
        if touched_start <= day <= touched_end:
            owned_days.add(day)
        day_occurrences = []
        for assignment in rows:
            occurrence = _occurrence(
                assignment, day, station, zone, exceptions, conflicts)
            if occurrence is not None:
                day_occurrences.append(occurrence)
        _collapse(day_occurrences, level, conflicts, occurrences)

    overlaps = any(_overlaps(item.start, item.end, start, end) for item in occurrences)
    if not owned_days and not overlaps:
        return _result(station, zone, start, end, "missing", [], [], [], None)

    visible = []
    for conflict in conflicts:
        clipped = _clip(conflict["start"], conflict["end"], start, end)
        if clipped is None:
            continue
        conflict = {**conflict, "start": clipped[0], "end": clipped[1]}
        visible.append(conflict)
    if visible:
        return _result(station, zone, start, end, "conflict", [], [], visible, None)

    segments = []
    untied = _untied_non_production(non_production, station, first_day, last_day, zone)
    for occurrence in occurrences:
        clipped = _clip(occurrence.start, occurrence.end, start, end)
        if clipped is None:
            continue
        base = _segment(
            KIND_PRODUCTION, clipped[0], clipped[1], occurrence.assignment,
            occurrence.assignment, occurrence.assignment.shift.name)
        holiday = _holiday(holidays, station, occurrence.day)
        if holiday is not None:
            segments.append(_segment(
                KIND_HOLIDAY, clipped[0], clipped[1], occurrence.assignment, holiday,
                occurrence.assignment.shift.name))
            continue
        cuts = _cuts(occurrence, station, zone, breaks, non_production, untied)
        segments.extend(_carve(base, cuts))

    segments.extend(_outside_non_production(
        untied, assignments, start, end, [(item.start, item.end) for item in segments]))
    blockers = [
        (segment.start, segment.end) for segment in segments
        if segment.kind in {KIND_PRODUCTION, KIND_BREAK, KIND_NON_PRODUCTION}
    ]
    overtime_segments = _overtime(
        overtime_rows, station, occurrences, assignments, first_day, last_day, zone,
        start, end, blockers)
    holidays_left = []
    others = []
    for segment in segments:
        if segment.kind != KIND_HOLIDAY:
            others.append(segment)
            continue
        covered = [(item.start, item.end) for item in overtime_segments]
        for piece_start, piece_end in _subtract((segment.start, segment.end), covered):
            holidays_left.append(_copy(segment, piece_start, piece_end))
    segments = _merge(others + holidays_left + overtime_segments)
    winners = _winners(segments, assignments, touched_start, touched_end)
    return _result(
        station, zone, start, end, "ok", segments, winners, [], _planned_minutes(segments))


def _station(workstation):
    station_id = getattr(workstation, "pk", workstation)
    cache = _ROW_CACHE.get()
    key = ("station", str(station_id))
    if cache is not None and key in cache:
        return cache[key]
    station = (Station.objects.select_related("site", "cell", "cell__department")
               .filter(pk=station_id).first())
    if station is None:
        raise CalendarError("Unknown workstation.", code="not_found", status_code=404,
                            details={"field": "workstation"})
    if cache is not None:
        cache[key] = station
    return station


def _interval(start, end):
    if not isinstance(start, datetime) or not isinstance(end, datetime):
        raise CalendarError("start and end must be datetimes.", details={"field": "start"})
    if django_timezone.is_naive(start) or django_timezone.is_naive(end):
        raise CalendarError(
            "start and end must include a time zone.", details={"field": "start"})
    start = start.astimezone(UTC)
    end = end.astimezone(UTC)
    if end <= start:
        raise CalendarError("The interval end must be after the start.", details={"field": "end"})
    if end - start > _MAX_INTERVAL:
        raise CalendarError(
            "The interval must be 366 days or shorter.", details={"field": "end"})
    return start, end


def _days(first, last):
    day = first
    while day <= last:
        yield day
        day += timedelta(days=1)


def _covers(row, day):
    if day < row.effective_from:
        return False
    return row.effective_to is None or day <= row.effective_to


def _scope_matches(row, station):
    if row.workstation_id:
        return row.workstation_id == station.id
    if row.assembly_area_id:
        return row.assembly_area_id == station.cell_id
    if row.department_id:
        cell = station.cell
        return cell is not None and cell.department_id == row.department_id
    return row.site_id == station.site_id


def _scope_query(station):
    query = Q(department__isnull=True, assembly_area__isnull=True, workstation__isnull=True)
    if station.cell_id and station.cell.department_id:
        query |= Q(department_id=station.cell.department_id, assembly_area__isnull=True,
                   workstation__isnull=True)
    if station.cell_id:
        query |= Q(assembly_area_id=station.cell_id, department__isnull=True,
                   workstation__isnull=True)
    query |= Q(workstation_id=station.id)
    return query


def _assignments(station):
    return _memo(("assignments", str(station.id)), lambda: list(
        CalendarAssignment.objects.filter(site_id=station.site_id)
        .filter(_scope_query(station))
        .select_related("shift")))


def _scoped(model, station, *, with_shift):
    def load():
        rows = model.objects.filter(site_id=station.site_id).filter(_scope_query(station))
        if with_shift:
            rows = rows.select_related("shift")
        return list(rows)

    return _memo(("scoped", model._meta.label_lower, str(station.id)), load)


def prime_calendar_rows(stations):
    """Load a selected set of workstations' calendar inputs in six shared queries."""

    cache = _ROW_CACHE.get()
    if cache is None or not stations:
        return
    site_ids = {station.site_id for station in stations}
    departments = {
        station.cell.department_id for station in stations if station.cell_id
        and station.cell.department_id
    }
    areas = {station.cell_id for station in stations if station.cell_id}
    scope = (
        Q(department__isnull=True, assembly_area__isnull=True, workstation__isnull=True)
        | Q(department_id__in=departments, assembly_area__isnull=True, workstation__isnull=True)
        | Q(assembly_area_id__in=areas, department__isnull=True, workstation__isnull=True)
        | Q(workstation_id__in=[station.pk for station in stations])
    )
    assignments = []
    for model in (CalendarAssignment, CalendarException, Holiday, PlannedNonProduction, Overtime):
        rows = model.objects.filter(site_id__in=site_ids).filter(scope)
        if model is not Holiday:
            rows = rows.select_related("shift")
        rows = list(rows)
        if model is CalendarAssignment:
            assignments = rows
        for station in stations:
            ident = str(station.pk)
            cache["station", ident] = station
            key = ("assignments", ident) if model is CalendarAssignment else (
                "scoped", model._meta.label_lower, ident)
            cache[key] = [row for row in rows if row.site_id == station.site_id
                          and _scope_matches(row, station)]
    breaks = list(Break.objects.filter(shift_id__in={row.shift_id for row in assignments}))
    for station in stations:
        ident = str(station.pk)
        shift_ids = {row.shift_id for row in cache["assignments", ident]}
        cache["breaks", ident] = [row for row in breaks if row.shift_id in shift_ids]


def _breaks(station, assignments):
    shift_ids = {row.shift_id for row in assignments}
    if not shift_ids:
        return []
    return _memo(
        ("breaks", str(station.id)),
        lambda: list(Break.objects.filter(shift_id__in=shift_ids)),
    )


def _memo(key, load):
    """One read per key inside ``calendar_rows_cached``; always reads outside it."""

    cache = _ROW_CACHE.get()
    if cache is None:
        return load()
    if key not in cache:
        cache[key] = load()
    return cache[key]


def _owning(assignments, day):
    for level in _LEVELS:
        rows = [row for row in assignments if scope_level(row) == level and _covers(row, day)]
        if rows:
            return level, rows
    return None, []


def _weekday(row, day):
    days = getattr(row, "working_days", None)
    if not days:
        return True
    return day.isoweekday() in days


def _shift_runs(shift, day):
    if not _covers(shift, day):
        return False
    if day.isoweekday() not in shift.working_days:
        return False
    if not shift.rotation_length:
        return True
    elapsed = (day - shift.rotation_anchor).days
    if elapsed < 0:
        return False
    return elapsed % shift.rotation_length in set(shift.rotation_on)


def _most_specific(rows):
    for level in _LEVELS:
        chosen = [row for row in rows if scope_level(row) == level]
        if chosen:
            return chosen
    return []


def _occurrence(assignment, day, station, zone, exceptions, conflicts):
    shift = assignment.shift
    if not _shift_runs(shift, day):
        return None
    matching = [
        row for row in exceptions
        if _covers(row, day) and _scope_matches(row, station) and _weekday(row, day)
        and (row.shift_id is None or row.shift_id == shift.id)
        and not (row.kind == CalendarException.Kind.REPLACE and row.shift_id is None)
    ]
    winning = _most_specific(matching)
    if any(row.kind == CalendarException.Kind.CANCEL for row in winning):
        return None
    replacements = [row for row in winning if row.kind == CalendarException.Kind.REPLACE]
    if len(replacements) > 1:
        windows = []
        for row in replacements:
            start, end, _end_date = occurrence_bounds(day, row.local_start, row.local_end, zone)
            if end > start:
                windows.append((start, end))
        if len(windows) > 1:
            conflicts.append({
                "start": min(item[0] for item in windows),
                "end": max(item[1] for item in windows),
                "level": scope_level(assignment),
                "assignments": [assignment, assignment],
                "note": "replacement",
            })
        return None
    local_start = shift.local_start
    local_end = shift.local_end
    exception = None
    if replacements:
        exception = replacements[0]
        local_start = exception.local_start
        local_end = exception.local_end
    start, end, _end_date = occurrence_bounds(day, local_start, local_end, zone)
    if end <= start:
        return None
    return _Occurrence(assignment, start, end, day, local_start, local_end, exception)


def _collapse(day_occurrences, level, conflicts, occurrences):
    chosen = []
    for occurrence in day_occurrences:
        identical = next((
            item for item in chosen
            if item.assignment.shift_id == occurrence.assignment.shift_id
            and item.start == occurrence.start and item.end == occurrence.end
        ), None)
        if identical is not None:
            if _prefer(occurrence.assignment, identical.assignment) is occurrence.assignment:
                chosen.remove(identical)
                chosen.append(occurrence)
            continue
        chosen.append(occurrence)
    for index, left in enumerate(chosen):
        for right in chosen[index + 1:]:
            same_shift = left.assignment.shift_id == right.assignment.shift_id
            overlaps = _overlaps(left.start, left.end, right.start, right.end)
            if same_shift and (left.start != right.start or left.end != right.end) and overlaps:
                conflicts.append(_conflict(left, right, level))
                continue
            if not same_shift and overlaps:
                conflicts.append(_conflict(left, right, level))
    occurrences.extend(chosen)


def _prefer(left, right):
    if (left.effective_from, str(left.id)) >= (right.effective_from, str(right.id)):
        return left
    return right


def _conflict(left, right, level):
    return {
        "start": max(left.start, right.start),
        "end": min(left.end, right.end),
        "level": level,
        "assignments": [left.assignment, right.assignment],
    }


def _overlaps(start, end, other_start, other_end):
    return start < other_end and other_start < end


def _clip(start, end, bound_start, bound_end):
    clipped_start = max(start, bound_start)
    clipped_end = min(end, bound_end)
    if clipped_end <= clipped_start:
        return None
    return clipped_start, clipped_end


def _holiday(holidays, station, day):
    matching = [row for row in holidays if _covers(row, day) and _scope_matches(row, station)]
    chosen = _most_specific(matching)
    if not chosen:
        return None
    return sorted(chosen, key=lambda row: (row.effective_from, str(row.id)))[-1]


def _window_on_shift(row, occurrence, zone):
    if not fits_inside(occurrence.local_start, occurrence.local_end,
                       row.local_start, row.local_end):
        return None
    crosses = crosses_midnight(occurrence.local_start, occurrence.local_end)
    start_off = offset_seconds(row.local_start, occurrence.local_start, crosses)
    if start_off is None:
        return None
    if crosses_midnight(row.local_start, row.local_end):
        end_off = start_off + window_seconds(row.local_start, row.local_end)
    else:
        end_off = offset_seconds(row.local_end, occurrence.local_start, crosses)
    if end_off is None or end_off <= start_off:
        return None
    start, end = subwindow_bounds(
        occurrence.day, occurrence.local_start, start_off, end_off, zone)
    if end <= start:
        return None
    return start, end


def _cuts(occurrence, station, zone, breaks, non_production, untied):
    cuts = []
    for row in breaks:
        if row.shift_id != occurrence.assignment.shift_id or not _covers(row, occurrence.day):
            continue
        bounds = _window_on_shift(row, occurrence, zone)
        if bounds is not None:
            cuts.append(_Cut(bounds[0], bounds[1], KIND_BREAK, row))
    for row in non_production:
        if row.shift_id != occurrence.assignment.shift_id:
            continue
        if not _covers(row, occurrence.day) or not _scope_matches(row, station):
            continue
        if not _weekday(row, occurrence.day):
            continue
        bounds = _window_on_shift(row, occurrence, zone)
        if bounds is not None:
            cuts.append(_Cut(bounds[0], bounds[1], KIND_NON_PRODUCTION, row))
    for start, end, row, _day in untied:
        if _overlaps(start, end, occurrence.start, occurrence.end):
            cuts.append(_Cut(start, end, KIND_NON_PRODUCTION, row))
    return cuts


def _untied_non_production(rows, station, first_day, last_day, zone):
    windows = []
    for day in _days(first_day, last_day):
        for row in rows:
            if row.shift_id or not _covers(row, day) or not _scope_matches(row, station):
                continue
            if not _weekday(row, day):
                continue
            start, end, _end_date = occurrence_bounds(day, row.local_start, row.local_end, zone)
            if end > start:
                windows.append((start, end, row, day))
    return windows


def _carve(base, cuts):
    points = {base.start, base.end}
    relevant = []
    for cut in cuts:
        clipped = _clip(cut.start, cut.end, base.start, base.end)
        if clipped is None:
            continue
        points.add(clipped[0])
        points.add(clipped[1])
        relevant.append((clipped[0], clipped[1], cut))
    ordered = sorted(points)
    pieces = []
    for left, right in zip(ordered, ordered[1:], strict=False):
        if right <= left:
            continue
        midpoint = left + (right - left) / 2
        hits = [cut for start, end, cut in relevant if start <= midpoint < end]
        if not hits:
            pieces.append(_copy(base, left, right))
            continue
        chosen = hits[0]
        for cut in hits:
            if cut.kind == KIND_BREAK:
                chosen = cut
                break
        pieces.append(_segment(
            chosen.kind, left, right, base.assignment, chosen.row, base.shift_name))
    return pieces


def _overtime(rows, station, occurrences, assignments, first_day, last_day, zone,
              query_start, query_end, blockers):
    scheduled = {(item.assignment.shift_id, item.day) for item in occurrences}
    segments = []
    for day in _days(first_day, last_day):
        if _owning(assignments, day)[0] is None:
            continue
        for row in rows:
            if not _covers(row, day) or not _scope_matches(row, station) or not _weekday(row, day):
                continue
            if row.shift_id and (row.shift_id, day) not in scheduled:
                continue
            start, end, _end_date = occurrence_bounds(day, row.local_start, row.local_end, zone)
            if end <= start:
                continue
            clipped = _clip(start, end, query_start, query_end)
            if clipped is None:
                continue
            for piece_start, piece_end in _subtract(clipped, blockers):
                segments.append(_segment(KIND_OVERTIME, piece_start, piece_end, None, row, None))
    return segments


def _subtract(window, blockers):
    pieces = [window]
    for start, end in blockers:
        remaining = []
        for piece_start, piece_end in pieces:
            if end <= piece_start or start >= piece_end:
                remaining.append((piece_start, piece_end))
                continue
            if piece_start < start:
                remaining.append((piece_start, start))
            if end < piece_end:
                remaining.append((end, piece_end))
        pieces = [(left, right) for left, right in remaining if right > left]
    return pieces


def _outside_non_production(untied, assignments, query_start, query_end, covered):
    """Scheduled non-production that does not overlap a shift segment."""

    segments = []
    for start, end, row, day in untied:
        if _owning(assignments, day)[0] is None:
            continue
        clipped = _clip(start, end, query_start, query_end)
        if clipped is None:
            continue
        for piece_start, piece_end in _subtract(clipped, covered):
            segments.append(_segment(
                KIND_NON_PRODUCTION, piece_start, piece_end, None, row, None))
    return segments


def _segment(kind, start, end, assignment, source, shift_name):
    source_type = None
    source_id = None
    source_name = None
    shift_id = None
    if source is not None:
        source_type = _source_type(source)
        source_id = source.id
        source_name = source.name
    if assignment is not None:
        shift_id = assignment.shift_id
        shift_name = assignment.shift.name
    return _Segment(kind, start, end, assignment, shift_id, shift_name,
                    source_type, source_id, source_name)


def _source_type(source):
    if isinstance(source, CalendarAssignment):
        return "assignment"
    if isinstance(source, Break):
        return "break"
    if isinstance(source, Holiday):
        return "holiday"
    if isinstance(source, Overtime):
        return "overtime"
    if isinstance(source, PlannedNonProduction):
        return "planned_non_production"
    if isinstance(source, CalendarException):
        return "exception"
    return source.__class__.__name__


def _copy(segment, start, end):
    return _Segment(
        segment.kind, start, end, segment.assignment, segment.shift_id, segment.shift_name,
        segment.source_type, segment.source_id, segment.source_name)


def _merge(segments):
    ordered = sorted(segments, key=lambda item: (item.start, item.end, item.kind))
    merged = []
    for segment in ordered:
        if (merged and merged[-1].kind == segment.kind and merged[-1].end == segment.start
                and merged[-1].shift_id == segment.shift_id
                and merged[-1].source_id == segment.source_id
                and _assignment_id(merged[-1]) == _assignment_id(segment)):
            merged[-1].end = segment.end
            continue
        merged.append(segment)
    return merged


def _assignment_id(segment):
    return None if segment.assignment is None else segment.assignment.id


def _winners(segments, assignments, touched_start, touched_end):
    found = []
    seen = set()
    for segment in segments:
        if segment.assignment is None or segment.assignment.id in seen:
            continue
        seen.add(segment.assignment.id)
        found.append(segment.assignment)
    if found:
        return found
    for day in _days(touched_start, touched_end):
        _level, rows = _owning(assignments, day)
        for row in rows:
            if row.id not in seen:
                seen.add(row.id)
                found.append(row)
    return found


def _planned_minutes(segments):
    seconds = 0
    for segment in segments:
        if segment.kind in {KIND_PRODUCTION, KIND_OVERTIME}:
            seconds += int((segment.end - segment.start).total_seconds())
    return seconds // 60


def _result(station, zone, start, end, status, segments, winners, conflicts, planned_minutes):
    return {
        "status": status,
        "workstation": {"id": str(station.id), "code": station.code, "name": station.name},
        "time_zone": station.site.time_zone,
        "interval": {"start": _utc(start), "end": _utc(end)},
        "planned_minutes": planned_minutes,
        "segments": [_segment_dict(segment, zone) for segment in segments],
        "assignments": [_assignment_dict(row) for row in _sort_assignments(winners)],
        "conflicts": [_conflict_dict(row, zone) for row in conflicts],
    }


def _sort_assignments(rows):
    return sorted(rows, key=lambda row: (_LEVEL_ORDER[scope_level(row)], row.name, str(row.id)))


def _assignment_dict(row):
    return {
        "id": str(row.id),
        "name": row.name,
        "level": scope_level(row),
        "shift": {"id": str(row.shift_id), "name": row.shift.name},
        "effective_from": row.effective_from.isoformat(),
        "effective_to": None if row.effective_to is None else row.effective_to.isoformat(),
    }


def _segment_dict(segment, zone):
    shift = None
    if segment.shift_id is not None:
        shift = {"id": str(segment.shift_id), "name": segment.shift_name}
    assignment = None if segment.assignment is None else {
        "id": str(segment.assignment.id),
        "name": segment.assignment.name,
        "level": scope_level(segment.assignment),
    }
    source = None
    if segment.source_id is not None:
        source = {"type": segment.source_type, "id": str(segment.source_id),
                  "name": segment.source_name}
    return {
        "kind": segment.kind,
        "start": _utc(segment.start),
        "end": _utc(segment.end),
        "minutes": int((segment.end - segment.start).total_seconds()) // 60,
        "local_start": segment.start.astimezone(zone).isoformat(),
        "local_end": segment.end.astimezone(zone).isoformat(),
        "shift": shift,
        "assignment": assignment,
        "source": source,
    }


def _conflict_dict(conflict, zone):
    del zone
    rows = []
    seen = set()
    for assignment in conflict["assignments"]:
        if assignment.id in seen:
            continue
        seen.add(assignment.id)
        rows.append(_assignment_dict(assignment))
    return {
        "start": _utc(conflict["start"]),
        "end": _utc(conflict["end"]),
        "level": conflict["level"],
        "assignments": rows,
    }


def _utc(value):
    return value.astimezone(UTC).isoformat()
