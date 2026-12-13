"""Manual downtime, read from the pause projection.

A pause is the interruption. ``JOB_PAUSED`` opens it, ``JOB_RESUMED`` closes it,
and suspending or completing the session closes a pause that is still open.
``PAUSE_REASON_SET`` records the reason. Nothing here inserts an event or a
second interval.

Durations use the event times stored on the pause (``started_at`` / ``ended_at``).
An open pause runs until ``as_of``, which the API sets from the server clock.
Overlapping spans are merged before they are added, so a gap is not counted
twice. Scheduled non-production stays zero until a calendar can confirm a
planned reason: choosing that reason does not remove the time.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from django.db.models import Q

from apps.core.errors import ApiError
from apps.events.models import ProductionEvent
from apps.jobs.models import PauseInterval, ProductionSession
from apps.masterdata.models import PauseClassification
from apps.oee.filters import one_uuid, optional_uuid, pick_record_bound

REVIEW_CLASSIFICATIONS = ("UNVERIFIED", "UNPLANNED", "PLANNED_NON_PRODUCTION")
DATA_QUALITIES = ("RECORDED", "UNCLASSIFIED", "ONGOING", "ONGOING_UNCLASSIFIED")
_CLOSE_TYPES = ("JOB_RESUMED", "SESSION_SUSPENDED", "JOB_COMPLETED")


def status_when_operator_sets_reason(classification: str) -> str:
    """Stored on ``PauseInterval`` when the operator picks a pause reason once.

    Unplanned reasons count immediately against official Availability (via
    ``counts_as_immediate_availability_loss``). Planned reasons stay
    ``UNVERIFIED`` until a calendar or supervisor confirms them.
    """

    if classification == PauseClassification.PLANNED_NON_PRODUCTION:
        return "UNVERIFIED"
    return "OPERATOR_RECORDED"


def counts_as_immediate_availability_loss(*, reason_id, classification: str) -> bool:
    """Whether a pause reduces operating time in the OEE engine now."""

    if reason_id is None:
        # R12: a pause with no reason during planned production is a loss.
        return True
    if classification == PauseClassification.PLANNED_NON_PRODUCTION:
        return False
    return True


def review_classification(classification: str, *, has_reason: bool) -> str:
    """How a person reviews the pause. Not an availability decision."""
    if not has_reason or classification == PauseClassification.UNKNOWN_INTERRUPTION:
        return "UNVERIFIED"
    if classification == PauseClassification.PLANNED_NON_PRODUCTION:
        return "PLANNED_NON_PRODUCTION"
    return "UNPLANNED"


def data_quality(*, ended_at, has_reason: bool) -> str:
    ongoing = ended_at is None
    if ongoing and not has_reason:
        return "ONGOING_UNCLASSIFIED"
    if ongoing:
        return "ONGOING"
    if not has_reason:
        return "UNCLASSIFIED"
    return "RECORDED"


def span_seconds(start: datetime, end: datetime) -> int:
    if end <= start:
        return 0
    return int((end - start).total_seconds())


def merged_seconds(spans) -> int:
    """Sum of ``(start, end)`` after merging overlaps and touching edges."""
    ordered = sorted((start, end) for start, end in spans if end > start)
    if not ordered:
        return 0
    total = 0
    current_start, current_end = ordered[0]
    for start, end in ordered[1:]:
        if start > current_end:
            total += span_seconds(current_start, current_end)
            current_start, current_end = start, end
        elif end > current_end:
            current_end = end
    total += span_seconds(current_start, current_end)
    return total


def clip_seconds(start, end, window_from, window_to) -> int:
    if window_from is not None and window_from > start:
        start = window_from
    if window_to is not None and window_to < end:
        end = window_to
    return span_seconds(start, end)


def interruption_end(pause: PauseInterval, as_of: datetime) -> datetime:
    return pause.ended_at or as_of


def filtered_interruptions(params, as_of: datetime):
    """Pause rows matching the query string. ``as_of`` closes open durations."""
    rows = PauseInterval.objects.select_related(
        "session", "session__job", "session__station", "reason", "pause_event", "reason_event")
    station = _uuid_param(params, "workstation")
    job = _uuid_param(params, "job")
    reason = _uuid_param(params, "reason")
    product = one_uuid(params, "product_id", "product")
    family = optional_uuid(params, "product_family_id")
    operation = one_uuid(params, "operation_id", "operation")
    if station is not None:
        rows = rows.filter(session__station_id=station)
    if job is not None:
        rows = rows.filter(session__job_id=job)
    if reason is not None:
        rows = rows.filter(reason_id=reason)
    if product is not None:
        rows = rows.filter(session__job__product_id=product)
    if family is not None:
        rows = rows.filter(session__job__product__family_id=family)
    if operation is not None:
        rows = rows.filter(session__job__operation_id=operation)
    window_from, _from_exclusive = pick_record_bound(params, "from", "date_from", end=False)
    window_to, _to_exclusive = pick_record_bound(params, "to", "date_to", end=True)
    if window_from is not None and window_to is not None and window_to < window_from:
        raise ApiError("The end of the range is before the start.", code="validation_error",
                       status_code=400, details={"field": "to"})
    if window_from is not None:
        rows = rows.filter(Q(ended_at__isnull=True) | Q(ended_at__gt=window_from))
    if window_to is not None:
        rows = rows.filter(started_at__lt=window_to)
    classification = _choice_param(params, "classification", REVIEW_CLASSIFICATIONS)
    quality = _choice_param(params, "data_quality", DATA_QUALITIES)
    rows = rows.order_by("-started_at", "pause_event_id")
    if classification is None and quality is None:
        return rows, window_from, window_to
    # The review label and the data-quality label are derived, not columns.
    matched = [row for row in rows if _matches(row, classification, quality)]
    return matched, window_from, window_to


def _matches(pause, classification, quality) -> bool:
    if classification is not None and _review(pause) != classification:
        return False
    if quality is not None and data_quality(
            ended_at=pause.ended_at, has_reason=pause.reason_id is not None) != quality:
        return False
    return True


def _review(pause) -> str:
    return review_classification(pause.classification, has_reason=pause.reason_id is not None)


def describe_interruptions(pauses, as_of: datetime) -> list[dict]:
    pauses = list(pauses)
    closes = _closing_events(pauses)
    return [_describe(pause, as_of, closes) for pause in pauses]


def _describe(pause: PauseInterval, as_of: datetime, closes: dict) -> dict:
    end = interruption_end(pause, as_of)
    close = closes.get(pause.pause_event_id)
    reason = pause.reason
    has_reason = reason is not None
    late = bool((pause.pause_event.payload or {}).get("late_submission"))
    if close is not None and (close.payload or {}).get("late_submission"):
        late = True
    return {
        "id": pause.pause_event_id,
        "job": pause.session.job_id,
        "job_number": pause.session.job.job_number,
        "workstation": pause.session.station_id,
        "workstation_code": pause.session.station.code,
        "session": pause.session_id,
        "started_at": pause.started_at,
        "ended_at": pause.ended_at,
        "duration_seconds": span_seconds(pause.started_at, end),
        "reason": None if reason is None else {
            "id": reason.id,
            "code": reason.code,
            "name": reason.name,
            "description": reason.description,
            "category": reason.category,
            "classification": reason.classification,
        },
        "classification": _review(pause),
        "classification_status": pause.classification_status,
        "data_quality": data_quality(ended_at=pause.ended_at, has_reason=has_reason),
        "late": late,
        "counts_as_scheduled_non_production": False,
        "events": {
            "pause": pause.pause_event_id,
            "reason": pause.reason_event_id,
            "close": None if close is None else close.id,
        },
    }


def _closing_events(pauses) -> dict:
    """The resume, suspend or completion that set ``ended_at``, keyed by pause id."""
    if not pauses:
        return {}
    session_ids = {pause.session_id for pause in pauses}
    events = ProductionEvent.objects.filter(
        session_id__in=session_ids, event_type__in=_CLOSE_TYPES).order_by("sequence")
    resumed = {}
    ended = {}
    for event in events:
        if event.event_type == "JOB_RESUMED":
            pause_id = str((event.payload or {}).get("pause_event_id") or "")
            if pause_id:
                resumed[pause_id] = event
        else:
            ended[event.session_id] = event
    found = {}
    for pause in pauses:
        close = resumed.get(str(pause.pause_event_id))
        if close is None and pause.ended_at is not None:
            close = ended.get(pause.session_id)
        if close is not None:
            found[pause.pause_event_id] = close
    return found


def summarise(pauses, as_of: datetime, window_from, window_to) -> dict:
    by_reason = {}
    qualities = {name: 0 for name in DATA_QUALITIES}
    unclassified = 0
    for pause in pauses:
        end = interruption_end(pause, as_of)
        seconds = clip_seconds(pause.started_at, end, window_from, window_to)
        quality = data_quality(ended_at=pause.ended_at, has_reason=pause.reason_id is not None)
        qualities[quality] += 1
        if pause.reason_id is None:
            unclassified += 1
            key = None
            label = by_reason.get(None)
            if label is None:
                label = {"id": None, "code": "", "name": "Unclassified",
                         "seconds": 0, "count": 0}
        else:
            key = pause.reason_id
            label = by_reason.get(key)
            if label is None:
                label = {
                    "id": pause.reason_id,
                    "code": pause.reason.code,
                    "name": pause.reason.name,
                    "seconds": 0,
                    "count": 0,
                }
        label["seconds"] += seconds
        label["count"] += 1
        by_reason[key] = label
    groups = sorted(by_reason.values(), key=lambda row: (row["code"], str(row["id"])))
    return {
        "as_of": as_of,
        "interruption_seconds": sum(row["seconds"] for row in groups),
        "by_reason": groups,
        "unclassified_count": unclassified,
        "data_quality": qualities,
        "scheduled_non_production_seconds": 0,
    }


def session_time(sessions, pauses, as_of: datetime) -> dict:
    """Elapsed session time, recorded pauses, and what is left. Gaps between
    sessions are neither productive nor an interruption. Planned reasons are
    not moved into scheduled non-production."""
    elapsed_spans = []
    for session in sessions:
        end = session.ended_at
        if end is None and session.state in ("ACTIVE", "PAUSED"):
            end = as_of
        if end is None:
            continue
        elapsed_spans.append((session.started_at, end))
    pause_spans = [
        (pause.started_at, interruption_end(pause, as_of)) for pause in pauses]
    elapsed = merged_seconds(elapsed_spans)
    interruption = merged_seconds(pause_spans)
    return {
        "as_of": as_of,
        "production_elapsed_seconds": elapsed,
        "recorded_interruption_seconds": interruption,
        "net_productive_seconds": max(0, elapsed - interruption),
        "scheduled_non_production_seconds": 0,
        "open_interruption": any(pause.ended_at is None for pause in pauses),
    }


def job_time(job_id, as_of: datetime) -> dict:
    sessions = list(ProductionSession.objects.filter(job_id=job_id))
    pauses = list(PauseInterval.objects.filter(session__job_id=job_id))
    return session_time(sessions, pauses, as_of)


def workstation_time(station_id, as_of: datetime) -> dict:
    sessions = list(ProductionSession.objects.filter(station_id=station_id))
    pauses = list(PauseInterval.objects.filter(session__station_id=station_id))
    return session_time(sessions, pauses, as_of)


def _uuid_param(params, name):
    raw = params.get(name, "")
    if raw == "":
        return None
    try:
        return uuid.UUID(str(raw))
    except (ValueError, TypeError) as exc:
        raise ApiError(f"{name} must be an id.", code="validation_error", status_code=400,
                       details={"field": name}) from exc


def _choice_param(params, name, allowed):
    raw = params.get(name, "")
    if raw == "":
        return None
    if raw not in allowed:
        raise ApiError(f"Unknown {name}.", code="validation_error", status_code=400,
                       details={"field": name})
    return raw
