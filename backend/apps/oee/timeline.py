"""Workstation timeline for one site-local day, split by shift.

Read-only. Nothing here stores a figure or an event. The state track is cut
from the calendar read model, production sessions, and pause intervals at one
workstation. Idle time is planned production in which the workstation had no
production session: it is derived here every time and is not persisted.

States, in the order they win for one instant:

* running: a session is active.
* downtime: a session is paused with an unplanned or temporary reason.
* downtime_uncoded: a session is paused with no reason yet.
* paused_planned: a session is paused with a planned non-production reason.
* idle: planned production with no session at this workstation.
* break, planned_stop, holiday: calendar time that is not planned production,
  with no session.
* off_shift: no calendar time and no session.
* future: after as_of. The calendar kind is kept in calendar_kind.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.db.models import Q
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.calendar.services import (
    KIND_BREAK,
    KIND_HOLIDAY,
    KIND_NON_PRODUCTION,
    KIND_OVERTIME,
    KIND_PRODUCTION,
    CalendarError,
    planned_time,
)
from apps.core.errors import ApiError
from apps.events.models import EventType, ProductionEvent
from apps.jobs.models import GapDeclaration, PauseInterval, ProductionSession
from apps.masterdata.models import PauseClassification, Station
from apps.oee.idle import threshold_minutes

DEFAULT_IDLE_THRESHOLD_MINUTES = 5
OVERTIME_LANE = "overtime"

RUNNING = "running"
DOWNTIME = "downtime"
DOWNTIME_UNCODED = "downtime_uncoded"
PAUSED_PLANNED = "paused_planned"
IDLE = "idle"
BREAK = "break"
PLANNED_STOP = "planned_stop"
HOLIDAY = "holiday"
OFF_SHIFT = "off_shift"
FUTURE = "future"

STATES = (RUNNING, DOWNTIME, DOWNTIME_UNCODED, PAUSED_PLANNED, IDLE, BREAK, PLANNED_STOP,
          HOLIDAY, OFF_SHIFT, FUTURE)
NOT_RUNNING_PLANNED = (DOWNTIME, DOWNTIME_UNCODED, PAUSED_PLANNED, IDLE)

_PLANNED_KINDS = {KIND_PRODUCTION, KIND_OVERTIME}
_CALENDAR_STATE = {
    KIND_BREAK: BREAK,
    KIND_NON_PRODUCTION: PLANNED_STOP,
    KIND_HOLIDAY: HOLIDAY,
}
_MARKER_TYPES = (
    EventType.JOB_STARTED,
    EventType.JOB_COMPLETED,
    EventType.SESSION_SUSPENDED,
    EventType.SCRAP_RECORDED,
    EventType.REWORK_RECORDED,
    EventType.REWORK_TIME_STARTED,
    EventType.REWORK_TIME_ENDED,
)
_LOOKAHEAD = timedelta(hours=24)


def parse_day(value, station) -> date:
    """The date query value, or today in the site's zone when it is empty."""

    if value in (None, ""):
        zone = ZoneInfo(station.site.time_zone)
        return timezone.now().astimezone(zone).date()
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise ApiError("date must be YYYY-MM-DD.", code="validation_error", status_code=400,
                       details={"field": "date"}) from exc


def get_station(station_id):
    station = Station.objects.select_related("site").filter(pk=station_id).first()
    if station is None:
        raise ApiError("Unknown workstation.", code="not_found", status_code=404,
                       details={"field": "workstation"})
    return station


def day_window(station, day: date, zone) -> tuple:
    """The window one site-local day covers, plus its calendar and shift runs.

    A shift that started the day before belongs to this day, so the window can
    start before midnight. The timeline and the day's job list both use this, so
    they cannot disagree about which day a job ran on.
    """

    day_start = datetime.combine(day, time(0), tzinfo=zone).astimezone(UTC)
    day_end = datetime.combine(day + timedelta(days=1), time(0), tzinfo=zone).astimezone(UTC)
    status, calendar = _calendar(station, day_start, day_end, day_start - _LOOKAHEAD,
                                 day_end + _LOOKAHEAD)
    runs = _shift_runs(calendar, zone)
    shifts = [run for run in runs if day_start <= run["start"] < day_end]
    # A shift that started the day before belongs to that day's timeline.
    window_start = max([day_start, *[run["end"] for run in runs
                                     if run["start"] < day_start < run["end"]]])
    window_end = max([day_end, *[row["end"] for row in shifts]])
    calendar = [row for row in calendar if row["end"] > window_start
                and row["start"] < window_end]
    return window_start, window_end, status, shifts, calendar


def workstation_timeline(station_id, day: date, *, now=None,
                         idle_threshold_minutes: int | None = None) -> dict:
    station = get_station(station_id)
    as_of = now or timezone.now()
    zone = ZoneInfo(station.site.time_zone)
    threshold = (threshold_minutes(station) if idle_threshold_minutes is None
                 else int(idle_threshold_minutes))
    window_start, window_end, status, shifts, calendar = day_window(station, day, zone)

    sessions = list(
        ProductionSession.objects.filter(station=station, started_at__lt=window_end)
        .filter(Q(ended_at__isnull=True) | Q(ended_at__gt=window_start))
        .select_related("job", "job__product"))
    pauses = list(PauseInterval.objects.filter(session__in=sessions).select_related("reason"))

    declarations = list(
        GapDeclaration.objects.filter(station=station, started_at__lt=window_end,
                                      ended_at__gt=window_start).select_related("reason"))
    pieces = _pieces(window_start, window_end, as_of, calendar, sessions, pauses, shifts,
                     declarations)
    segments = _merge(pieces)
    gaps = _gaps(segments, threshold, declarations)
    markers = _markers(station, window_start, window_end)
    return {
        "workstation": {"id": str(station.id), "code": station.code, "name": station.name},
        "date": day.isoformat(),
        "time_zone": station.site.time_zone,
        "as_of": _iso(as_of),
        "calendar_status": status,
        "window": {"start": _iso(window_start), "end": _iso(window_end)},
        "idle_threshold_minutes": threshold,
        "shifts": [_shift_payload(row, segments, zone) for row in shifts],
        "segments": [_segment_payload(row, zone) for row in segments],
        "gaps": [_gap_payload(row, zone) for row in gaps],
        "markers": markers,
        "totals": _totals(segments),
    }


def _calendar(station, day_start, day_end, wide_start, wide_end):
    """Calendar status and rows for the day.

    The status is the one Availability uses for the same day: it comes from the
    site-local day alone. The wider window only finds shifts that cross the day
    boundary. A conflict or gap that exists only on a neighbouring day must not
    blank today, so the day's own rows are used when the wider read is not ok.
    """

    day = _planned(station, day_start, day_end)
    if day["status"] != "ok":
        return day["status"], []
    wide = _planned(station, wide_start, wide_end)
    result = wide if wide["status"] == "ok" else day
    return "ok", _calendar_rows(result)


def _planned(station, start, end):
    try:
        return planned_time(workstation=station, start=start, end=end)
    except CalendarError:
        return {"status": "missing", "segments": []}


def _calendar_rows(result):
    rows = []
    for segment in result["segments"]:
        seg_start = parse_datetime(segment["start"])
        seg_end = parse_datetime(segment["end"])
        if seg_start is None or seg_end is None or seg_end <= seg_start:
            continue
        shift = segment.get("shift") or {}
        shift_id, shift_name = shift.get("id"), shift.get("name")
        if shift_id is None and segment["kind"] == KIND_OVERTIME:
            # Overtime with no shift still counts as planned production in
            # Availability, so it gets a lane of its own instead of vanishing.
            shift_id, shift_name = OVERTIME_LANE, "Overtime"
        rows.append({"kind": segment["kind"], "start": seg_start, "end": seg_end,
                     "shift_id": shift_id, "shift_name": shift_name})
    rows.sort(key=lambda row: row["start"])
    return rows


def _shift_runs(calendar, zone):
    """Contiguous calendar runs of one shift, one run per occurrence.

    A shift that runs the whole day (start equals end) is contiguous with the
    next day's occurrence. A run longer than a site-local day is cut at each
    local-day length so every occurrence is its own run.
    """

    runs = []
    for row in calendar:
        if row["shift_id"] is None or row["kind"] == KIND_HOLIDAY:
            continue
        last = runs[-1] if runs else None
        if last and last["shift_id"] == row["shift_id"] and row["start"] <= last["end"]:
            last["end"] = max(last["end"], row["end"])
            continue
        runs.append({"shift_id": row["shift_id"], "name": row["shift_name"],
                     "start": row["start"], "end": row["end"]})
    out = []
    for run in runs:
        start = run["start"]
        while True:
            cut = (start.astimezone(zone) + timedelta(days=1)).astimezone(UTC)
            if run["end"] <= cut:
                out.append({**run, "start": start})
                break
            out.append({**run, "start": start, "end": cut})
            start = cut
    return out


def _calendar_at(calendar, moment):
    found = None
    for row in calendar:
        if row["start"] <= moment < row["end"]:
            if row["kind"] in _PLANNED_KINDS:
                return row
            found = found or row
    return found


def _shift_at(shifts, moment):
    for row in shifts:
        if row["start"] <= moment < row["end"]:
            return row["shift_id"]
    return None


def _pieces(start, end, as_of, calendar, sessions, pauses, shifts, declarations=()):
    cuts = {start, end}
    for row in declarations:
        cuts.update((row.started_at, row.ended_at))
    if start < as_of < end:
        cuts.add(as_of)
    for row in calendar:
        cuts.update((row["start"], row["end"]))
    for row in shifts:
        cuts.update((row["start"], row["end"]))
    for session in sessions:
        cuts.add(session.started_at)
        cuts.add(session.ended_at or as_of)
    for pause in pauses:
        cuts.add(pause.started_at)
        cuts.add(pause.ended_at or as_of)
    points = sorted(point for point in cuts if start <= point <= end)
    pieces = []
    for left, right in zip(points, points[1:], strict=False):
        if right <= left:
            continue
        piece = _classify(left, right, as_of, calendar, sessions, pauses, shifts)
        if piece["state"] == IDLE:
            declared = next((row for row in declarations
                             if row.started_at <= left < row.ended_at), None)
            if declared is not None:
                piece["declaration_id"] = str(declared.id)
                piece["reason"] = {"id": str(declared.reason_id), "code": declared.reason.code,
                                   "name": declared.reason.name,
                                   "classification": declared.classification,
                                   "declared": True}
        pieces.append(piece)
    return pieces


def _classify(left, right, as_of, calendar, sessions, pauses, shifts):
    cal = _calendar_at(calendar, left)
    kind = cal["kind"] if cal else None
    piece = {"start": left, "end": right, "state": None, "calendar_kind": kind,
             "shift_id": _shift_at(shifts, left), "job": None, "session_id": None,
             "reason": None, "pause_event_id": None, "declaration_id": None, "loss": False}
    if left >= as_of:
        piece["state"] = FUTURE
        return piece
    session = next((row for row in sessions if row.started_at <= left
                    and (row.ended_at or as_of) > left), None)
    if session is not None:
        product = session.job.product
        piece["job"] = {"id": str(session.job_id), "job_number": session.job.job_number,
                        "product": {"code": product.code, "name": product.name}}
        piece["session_id"] = str(session.id)
        pause = next((row for row in pauses if row.session_id == session.id
                      and row.started_at <= left and (row.ended_at or as_of) > left), None)
        if pause is None:
            piece["state"] = RUNNING
            return piece
        piece["pause_event_id"] = str(pause.pause_event_id)
        if pause.reason_id is None:
            piece["state"] = DOWNTIME_UNCODED
            return piece
        piece["reason"] = {"id": str(pause.reason_id), "code": pause.reason.code,
                           "name": pause.reason.name, "classification": pause.classification}
        piece["state"] = (PAUSED_PLANNED
                          if pause.classification == PauseClassification.PLANNED_NON_PRODUCTION
                          else DOWNTIME)
        return piece
    if kind in _PLANNED_KINDS:
        piece["state"] = IDLE
    elif kind in _CALENDAR_STATE:
        piece["state"] = _CALENDAR_STATE[kind]
    else:
        piece["state"] = OFF_SHIFT
    return piece


_SAME = ("state", "calendar_kind", "shift_id", "session_id", "pause_event_id", "declaration_id")


def _merge(pieces):
    merged = []
    for piece in pieces:
        last = merged[-1] if merged else None
        if (last and last["end"] == piece["start"]
                and all(last[field] == piece[field] for field in _SAME)):
            last["end"] = piece["end"]
            continue
        merged.append(dict(piece))
    return merged


def _gaps(segments, threshold_minutes, declarations=()):
    """Runs of idle time. A break or any other state ends a run.

    A run longer than the threshold is an Availability loss for its whole
    length, declared or not. Its idle segments are marked loss=True.
    """

    gaps = []
    for segment in segments:
        if segment["state"] != IDLE:
            continue
        last = gaps[-1] if gaps else None
        if last and last["end"] == segment["start"]:
            last["end"] = segment["end"]
            last["segments"].append(segment)
            continue
        gaps.append({"start": segment["start"], "end": segment["end"],
                     "shift_id": segment["shift_id"], "segments": [segment]})
    for gap in gaps:
        seconds = int((gap["end"] - gap["start"]).total_seconds())
        gap["seconds"] = seconds
        gap["above_threshold"] = seconds > threshold_minutes * 60
        declared = 0
        for segment in gap["segments"]:
            segment["loss"] = gap["above_threshold"]
            if segment["declaration_id"]:
                declared += _seconds(segment)
        gap["declared_seconds"] = declared
        gap["unexplained_seconds"] = seconds - declared
        gap["declarations"] = [
            row for row in declarations
            if row.started_at < gap["end"] and row.ended_at > gap["start"]]
    return gaps


def _markers(station, start, end):
    rows = (ProductionEvent.objects
            .filter(station=station, event_type__in=_MARKER_TYPES,
                    occurred_at__gte=start, occurred_at__lt=end)
            .filter(superseded_by__isnull=True)
            .select_related("job", "reason")
            .order_by("occurred_at", "sequence"))
    markers = []
    for event in rows:
        payload = event.payload or {}
        markers.append({
            "id": str(event.id),
            "type": event.event_type,
            "at": _iso(event.occurred_at),
            "job": None if event.job_id is None else {
                "id": str(event.job_id), "job_number": event.job.job_number},
            "quantity": event.quantity,
            "category": event.quantity_category,
            "reason": None if event.reason_id is None else {
                "id": str(event.reason_id), "code": event.reason.code,
                "name": event.reason.name},
            "suspend_reason": payload.get("reason")
            if event.event_type == EventType.SESSION_SUSPENDED else None,
        })
    return markers


def _seconds(segment):
    return int((segment["end"] - segment["start"]).total_seconds())


def _totals(segments):
    totals = {state: 0 for state in STATES}
    planned = 0
    for segment in segments:
        seconds = _seconds(segment)
        totals[segment["state"]] += seconds
        if segment["calendar_kind"] in _PLANNED_KINDS and segment["state"] != FUTURE:
            planned += seconds
    body = {f"{state}_seconds": value for state, value in totals.items()}
    body["planned_elapsed_seconds"] = planned
    body["idle_loss_seconds"] = sum(
        _seconds(row) for row in segments if row["state"] == IDLE and row.get("loss"))
    body["idle_unexplained_seconds"] = sum(
        _seconds(row) for row in segments
        if row["state"] == IDLE and row.get("loss") and not row.get("declaration_id"))
    body["not_running_planned_seconds"] = sum(
        _seconds(row) for row in segments
        if row["state"] in NOT_RUNNING_PLANNED and row["calendar_kind"] in _PLANNED_KINDS)
    return body


def _shift_payload(shift, segments, zone):
    inside = [dict(row, start=max(row["start"], shift["start"]),
                   end=min(row["end"], shift["end"]))
              for row in segments if row["start"] < shift["end"] and row["end"] > shift["start"]]
    return {
        "id": shift["shift_id"],
        "name": shift["name"],
        "start": _iso(shift["start"]),
        "end": _iso(shift["end"]),
        "local_start": shift["start"].astimezone(zone).isoformat(),
        "local_end": shift["end"].astimezone(zone).isoformat(),
        "totals": _totals(inside),
    }


def _segment_payload(segment, zone):
    return {
        "state": segment["state"],
        "calendar_kind": segment["calendar_kind"],
        "start": _iso(segment["start"]),
        "end": _iso(segment["end"]),
        "local_start": segment["start"].astimezone(zone).isoformat(),
        "local_end": segment["end"].astimezone(zone).isoformat(),
        "seconds": _seconds(segment),
        "shift_id": segment["shift_id"],
        "job": segment["job"],
        "session_id": segment["session_id"],
        "pause_event_id": segment["pause_event_id"],
        "reason": segment["reason"],
        "declaration_id": segment["declaration_id"],
        "loss": segment["loss"],
    }


def _gap_payload(gap, zone):
    return {
        "start": _iso(gap["start"]),
        "end": _iso(gap["end"]),
        "local_start": gap["start"].astimezone(zone).isoformat(),
        "local_end": gap["end"].astimezone(zone).isoformat(),
        "seconds": gap["seconds"],
        "minutes": gap["seconds"] // 60,
        "shift_id": gap["shift_id"],
        "above_threshold": gap["above_threshold"],
        "declared_seconds": gap["declared_seconds"],
        "unexplained_seconds": gap["unexplained_seconds"],
        "declarations": [declaration_payload(row) for row in gap["declarations"]],
    }


def declaration_payload(row):
    from apps.jobs.idle_reasons import declaration_payload as payload

    return payload(row)


def _iso(value):
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")
