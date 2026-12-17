"""Operator participation commands.

Authentication, this interval, the production session, and the job lifecycle
stay four different records. These commands do not log anyone in, do not start
or pause or complete a job, and do not change a quantity, a pause, or a quality
count. The shift id is copied from the calendar suggestion the operator
confirms. A missing calendar, a conflict, or a gap is returned as that status
and is not filled in.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.calendar.models import Shift
from apps.calendar.services import CalendarError, planned_time
from apps.events.models import EventType, ProductionEvent
from apps.jobs.models import JobStatus, ProductionJob, SessionState, WorkstationState
from apps.masterdata.models import Station
from apps.participation.labour import totals
from apps.participation.models import DataQuality, ParticipationInterval

RECONCILED = "confirmed"
NEEDS_RECONCILIATION = "needs_reconciliation"
_OVERLAP = "participation_no_overlap_operator_job"


class ParticipationError(Exception):
    def __init__(self, message, *, code="validation_error", status_code=400, details=None):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code
        self.details = details


def suggest_shift(*, workstation, at):
    """Name the shift the calendar has at ``at``, or say why it will not.

    ``missing``, ``conflict``, and ``none`` carry no shift id. Job duration is
    not an input. The result has no planned-minute total and no OEE figure.
    """

    moment = _moment(at)
    station = _station(workstation)
    try:
        result = planned_time(
            workstation=station, start=moment, end=moment + timedelta(microseconds=1))
    except CalendarError as exc:
        raise ParticipationError(
            exc.message, code=exc.code, status_code=exc.status_code, details=exc.details) from exc
    payload = {
        "status": result["status"],
        "workstation": result["workstation"],
        "at": _iso(moment),
        "time_zone": result["time_zone"],
        "shift": None,
        "segment_kind": None,
        "planned_without_shift": False,
        "conflicts": result["conflicts"],
    }
    if result["status"] != "ok":
        return payload
    found = {}
    kinds = {}
    for segment in result["segments"]:
        shift = segment.get("shift")
        if not shift:
            continue
        found[shift["id"]] = shift
        kinds.setdefault(shift["id"], segment["kind"])
    if len(found) > 1:
        payload["status"] = "conflict"
        return payload
    if len(found) == 1:
        shift_id, shift = next(iter(found.items()))
        payload["shift"] = shift
        payload["segment_kind"] = kinds[shift_id]
        return payload
    payload["status"] = "none"
    # Overtime that names no shift is planned production in Availability, but
    # there is no shift to start. Say so instead of claiming nothing is planned.
    payload["planned_without_shift"] = any(
        segment["kind"] in {"planned_production", "overtime"} for segment in result["segments"])
    return payload


def _confirmed_shift(station, shift_id, moment):
    suggestion = suggest_shift(workstation=station, at=moment)
    _require_confirmation(suggestion, shift_id)
    return Shift.objects.get(pk=suggestion["shift"]["id"])


def start_shift(*, operator, workstation, shift_id, at=None):
    """START MY SHIFT. Stores the confirmed shift. Does not open a job or a session."""

    moment = _moment(at)
    station = _station(workstation)
    shift = _confirmed_shift(station, shift_id, moment)
    with transaction.atomic():
        _lock_operator(operator)
        if _lock_open(operator):
            raise ParticipationError(
                "This operator already has an open shift.",
                code="already_on_shift", status_code=409)
        return _open_shift(operator, station, shift, moment)


@transaction.atomic
def claim_shift(*, operator, workstation, shift_id, at=None):
    """Claim a shift here; on a move, hand over without changing production.

    Production commands lock workstation state before touching participation.
    The user lock serializes claims across workstations even before an interval
    exists. Never lock the previous workstation or modify its production session.
    """
    station = _station(workstation)
    state = WorkstationState.objects.select_for_update(no_key=True).filter(
        station=station).first()
    _lock_operator(operator)
    open_rows = _lock_open(operator)
    origins = {row.workstation_id for row in open_rows}
    if origins == {station.id} and str(open_rows[0].scheduled_shift_id) == str(shift_id):
        # A retry is not a new confirmation; the calendar may have rolled over.
        return open_rows[0], None, False

    moment = _moment(at)
    shift = _confirmed_shift(station, shift_id, moment)
    if not open_rows:
        return _open_shift(operator, station, shift, moment), None, True
    if origins == {station.id}:
        return open_rows[0], None, False
    if len(origins) != 1:
        raise ParticipationError(
            "Open shifts at multiple workstations need supervisor reconciliation.",
            code="overlapping_participation", status_code=409)

    previous = open_rows[0].workstation
    for row in open_rows:
        _close(row, moment)

    session = state.current_session if state and state.current_session_id else None
    job_id = (session.job_id if session and session.state == SessionState.ACTIVE
              and session.started_at <= moment else None)
    row = _open_shift(operator, station, shift, moment, job_id=job_id)
    return row, _workstation_payload(previous), True


def _lock_operator(operator):
    # The first claim has no interval row to lock.
    get_user_model().objects.select_for_update(no_key=True).only("pk").get(pk=operator.pk)


def _open_shift(operator, station, shift, moment, *, job_id=None):
    row = ParticipationInterval(
        operator=operator, scheduled_shift=shift, started_at=moment, workstation=station,
        job_id=job_id, data_quality=DataQuality.CONFIRMED)
    _save(row)
    return row


def _workstation_payload(station):
    value = {"id": str(station.pk), "code": station.code, "name": station.name}
    if station.production_cell_id:
        cell = station.production_cell
        value["production_cell"] = {"id": str(cell.pk), "code": cell.code, "name": cell.name}
    return value


def join_job(*, operator, job, workstation=None, at=None):
    """Join a job on the shift already started. Does not start production.

    When this operator started the current session during this shift, the job
    interval begins at that session. The join request arrives a moment later,
    and that gap is not an unstaffed period. The shift itself is not moved
    earlier, and a session someone else started is not claimed.
    """

    moment = _moment(at)
    job = _job(job)
    if job.state.status == JobStatus.COMPLETED:
        raise ParticipationError("A completed job cannot be joined.", code="job_completed",
                                 status_code=409)
    with transaction.atomic():
        open_rows = _lock_open(operator)
        if not open_rows:
            raise ParticipationError(
                "Start the shift before joining a job.", code="shift_not_open", status_code=409)
        existing = next((row for row in open_rows if row.job_id == job.id), None)
        if existing is not None:
            return existing
        anchor = next((row for row in open_rows if row.job_id is None), open_rows[0])
        _same_workstation(job, anchor, workstation)
        if moment < anchor.started_at:
            raise ParticipationError(
                "The participation time is before this shift started.",
                code="end_before_start", status_code=400)
        cover_from = _joined_start(operator, anchor, job, moment)
        if anchor.job_id is None and cover_from == anchor.started_at:
            anchor.job = job
            anchor.data_quality = _quality_at_start(anchor)
            _save(anchor)
            return anchor
        if anchor.job_id is None:
            anchor.ended_at = cover_from
            anchor.data_quality = _quality(anchor)
            anchor.save(update_fields=["ended_at", "data_quality"])
        row = ParticipationInterval(
            operator=operator, scheduled_shift=anchor.scheduled_shift, started_at=cover_from,
            workstation=anchor.workstation, job=job,
            data_quality=DataQuality.CONFIRMED)
        row.data_quality = _quality_at_start(row)
        _save(row)
    return row


def leave_job(*, operator, job, at=None):
    """Leave the job. The shift stays open. The job and its session stay as they were."""

    moment = _moment(at)
    job = _job(job)
    with transaction.atomic():
        open_rows = _lock_open(operator)
        row = next((item for item in open_rows if item.job_id == job.id), None)
        if row is None:
            raise ParticipationError(
                "This operator has no open participation on that job.",
                code="not_on_job", status_code=409)
        _close(row, moment)
        if len(open_rows) == 1:
            continuation = ParticipationInterval(
                operator=operator, scheduled_shift=row.scheduled_shift, started_at=moment,
                workstation=row.workstation, data_quality=DataQuality.CONFIRMED)
            continuation.data_quality = _quality_at_start(continuation)
            _save(continuation)
    return row


def end_shift(*, operator, at=None):
    """END MY SHIFT / HANDOVER. Records the actual end and leaves the job unfinished."""

    moment = _moment(at)
    with transaction.atomic():
        open_rows = _lock_open(operator)
        if not open_rows:
            raise ParticipationError(
                "This operator has no open shift.", code="shift_not_open", status_code=409)
        for row in open_rows:
            _close(row, moment)
    return open_rows


def reconcile_interval(*, interval_id, ended_at=None, actor=None):
    """Confirm an uncertain participation interval after supervisor review.

    ``actor`` is accepted for symmetry with job commands; it is not stored yet.
    """

    del actor
    moment = _moment(None)
    with transaction.atomic():
        row = _rows().select_for_update(of=("self",)).filter(pk=interval_id).first()
        if row is None:
            raise ParticipationError(
                "Unknown participation interval.", code="not_found", status_code=404,
                details={"field": "interval_id"})
        end = _moment(ended_at) if ended_at is not None else _default_reconcile_end(row, moment)
        if end <= row.started_at:
            raise ParticipationError(
                "The participation end is not after the start.",
                code="end_before_start", status_code=400)
        row.ended_at = end
        row.data_quality = DataQuality.CONFIRMED
        row.save(update_fields=["ended_at", "data_quality"])
    return present(row)


def coverage(*, workstation, at=None):
    """Tell the operator screen when production is running with nobody on it.

    Uncertain intervals are labelled for reconciliation. Confirmed history is
    not copied into that list. No labour total is included.
    """

    moment = _moment(at)
    station = _station(workstation)
    state = (WorkstationState.objects.filter(station=station)
             .select_related(
                 "current_session__job__state", "current_session__job__product",
                 "current_session__job__order").first())
    session = None if state is None else state.current_session
    production_running = session is not None and session.state == SessionState.ACTIVE
    job_payload = None
    job_completed = False
    open_on_job = 0
    if session is not None:
        job_status = session.job.state.status
        job_completed = job_status == JobStatus.COMPLETED
        job = session.job
        job_payload = {
            "id": str(job.id), "job_number": job.job_number, "status": job_status,
            "product_code": job.product.code, "product_name": job.product.name,
            "order_number": None if job.order_id is None else job.order.order_number,
            "step_sequence": job.step_sequence,
        }
        open_on_job = ParticipationInterval.objects.filter(
            job_id=session.job_id, ended_at__isnull=True).count()
    open_rows = list(_rows().filter(workstation=station, ended_at__isnull=True))
    uncertain_rows = list(_rows().filter(
        workstation=station, ended_at__isnull=False, data_quality=DataQuality.UNCERTAIN))
    uncertain = []
    for row in open_rows + uncertain_rows:
        label = _label(row, moment)
        if label == NEEDS_RECONCILIATION:
            uncertain.append(_interval_payload(row, label, at=moment))
    return {
        "workstation": {"id": str(station.id), "code": station.code, "name": station.name},
        "at": _iso(moment),
        "production_running": production_running,
        "session_state": None if session is None else session.state,
        "session_id": None if session is None else str(session.id),
        "job": job_payload,
        "open_interval_count": open_on_job,
        "unattended": production_running and not job_completed and open_on_job == 0,
        "intervals": [
            _interval_payload(row, _label(row, moment), at=moment) for row in open_rows],
        "uncertain_intervals": uncertain,
    }


def labour(*, job=None, operator=None):
    """Closed participation on a job, as elapsed minutes and labour minutes.

    Open intervals are counted and are not given an end. One operator's
    overlaps are merged. The figures are labour, not a performance result.
    """

    if job is None and operator is None:
        raise ParticipationError(
            "Name a job or an operator.", code="validation_error", details={"field": "job"})
    rows = ParticipationInterval.objects.filter(job__isnull=False)
    payload = {}
    if job is not None:
        job = _job(job)
        rows = rows.filter(job=job)
        payload["job"] = {"id": str(job.id), "job_number": job.job_number}
    if operator is not None:
        rows = rows.filter(operator=operator)
        payload["operator"] = {"id": operator.pk, "username": operator.get_username()}
    closed = list(rows.filter(ended_at__isnull=False))
    elapsed, labour_seconds = totals(
        (row.operator_id, row.started_at, row.ended_at) for row in closed)
    payload.update({
        "elapsed_minutes": _minutes(elapsed),
        "labour_minutes": _minutes(labour_seconds),
        "closed_intervals": len(closed),
        "open_intervals": rows.filter(ended_at__isnull=True).count(),
    })
    return payload


def quantity_attribution(*, job):
    """Attribute each quantity to the shift that contains its original timestamp.

    The event is not updated. An unresolved calendar flags
    ``uncertain_shift_attribution`` and keeps ``occurred_at``.
    """

    job = _job(job)
    events = (ProductionEvent.objects.filter(job=job, event_type=EventType.QUANTITY_RECORDED)
              .select_related("station").order_by("occurred_at", "id"))
    quantities = []
    for event in events:
        occurred = event.occurred_at
        entry = {"event_id": str(event.id), "occurred_at": _iso(occurred), "shift": None,
                 "attribution": "uncertain_shift_attribution", "calendar_status": None}
        if event.station_id is None:
            entry["calendar_status"] = "missing"
            quantities.append(entry)
            continue
        suggestion = suggest_shift(workstation=event.station_id, at=occurred)
        entry["calendar_status"] = suggestion["status"]
        if suggestion["status"] == "ok" and suggestion["shift"] is not None:
            entry["attribution"] = "resolved"
            entry["shift"] = suggestion["shift"]
        quantities.append(entry)
    return {
        "job": {"id": str(job.id), "job_number": job.job_number},
        "quantities": quantities,
    }


def _require_confirmation(suggestion, shift_id):
    status = suggestion["status"]
    if status != "ok" or suggestion["shift"] is None:
        code = {"missing": "calendar_missing", "conflict": "calendar_conflict"}.get(
            status, "no_shift")
        message = {
            "calendar_missing": "This workstation has no shift calendar at this time.",
            "calendar_conflict": (
                "The shift calendar is in conflict at this time. No shift was chosen."),
            "no_shift": "No shift is scheduled at this workstation at this time.",
        }[code]
        raise ParticipationError(message, code=code, status_code=409, details={"status": status})
    if str(shift_id) != suggestion["shift"]["id"]:
        raise ParticipationError(
            "Confirm the shift the calendar suggested. A different shift was not stored.",
            code="shift_not_suggested", status_code=409,
            details={"suggested_shift": suggestion["shift"]})


def _joined_start(operator, anchor, job, moment):
    """When this operator's own session start should open the job interval."""

    session = job.state.current_session
    if session is None or session.state not in (SessionState.ACTIVE, SessionState.PAUSED):
        return moment
    if session.station_id != anchor.workstation_id or session.started_by_id != operator.pk:
        return moment
    if session.started_at >= moment or session.started_at < anchor.started_at:
        return moment
    return _safe_join_start(
        operator, job.pk, max(session.started_at, anchor.started_at), moment)


def _safe_join_start(operator, job_id, candidate, moment):
    """Pick a start time that does not overlap a closed interval on the same job."""

    last_end = (
        ParticipationInterval.objects.filter(
            operator=operator, job_id=job_id, ended_at__isnull=False)
        .order_by("-ended_at")
        .values_list("ended_at", flat=True)
        .first())
    if last_end is not None and candidate < last_end:
        candidate = last_end
    if candidate >= moment:
        return moment
    if ParticipationInterval.objects.filter(
            operator=operator,
            job_id=job_id,
            started_at__lt=moment,
            ended_at__gt=candidate,
    ).exists():
        return moment
    return candidate


def _same_workstation(job, anchor, workstation):
    if workstation is not None:
        chosen = _station(workstation)
        if chosen.id != anchor.workstation_id:
            raise ParticipationError(
                "Confirm the workstation this shift was started at.",
                code="workstation_mismatch", status_code=409)
    session = job.state.current_session
    if session is not None and session.station_id != anchor.workstation_id:
        raise ParticipationError(
            "That job is running at another workstation.",
            code="workstation_mismatch", status_code=409)


def _close(row, moment):
    if moment <= row.started_at:
        raise ParticipationError(
            "The participation end is not after the start.",
            code="end_before_start", status_code=400)
    row.ended_at = moment
    row.data_quality = _quality(row)
    row.save(update_fields=["ended_at", "data_quality"])


def _quality_at_start(row):
    suggestion = suggest_shift(workstation=row.workstation_id, at=row.started_at)
    shift = suggestion["shift"]
    if (suggestion["status"] == "ok" and shift is not None
            and shift["id"] == str(row.scheduled_shift_id)):
        return DataQuality.CONFIRMED
    return DataQuality.UNCERTAIN


def _quality(row):
    if row.ended_at is None or not _covered_by_shift(
            row.workstation_id, row.scheduled_shift_id, row.started_at, row.ended_at):
        return DataQuality.UNCERTAIN
    return DataQuality.CONFIRMED


def _label(row, at):
    if row.data_quality == DataQuality.UNCERTAIN:
        return NEEDS_RECONCILIATION
    end = row.ended_at or at
    if not _covered_by_shift(row.workstation_id, row.scheduled_shift_id, row.started_at, end):
        return NEEDS_RECONCILIATION
    return RECONCILED


def _covered_by_shift(workstation, shift_id, start, end):
    if end <= start:
        return False
    try:
        result = planned_time(workstation=workstation, start=start, end=end)
    except CalendarError:
        return False
    if result["status"] != "ok":
        return False
    wanted = str(shift_id)
    pieces = []
    for segment in result["segments"]:
        shift = segment.get("shift") or {}
        if shift.get("id") != wanted:
            continue
        pieces.append((_parse(segment["start"]), _parse(segment["end"])))
    return _covers(start.astimezone(UTC), end.astimezone(UTC), pieces)


def _covers(start, end, pieces):
    cursor = start
    for piece_start, piece_end in sorted(pieces):
        if piece_end <= cursor:
            continue
        if piece_start > cursor:
            return False
        if piece_end > cursor:
            cursor = piece_end
        if cursor >= end:
            return True
    return cursor >= end


def _lock_open(operator):
    # Lock the interval rows only. ``job`` is nullable, and PostgreSQL will not
    # take FOR UPDATE on the outer join that loads it.
    return list(
        _rows().select_for_update(of=("self",)).filter(
            operator=operator, ended_at__isnull=True))


def _rows():
    return ParticipationInterval.objects.select_related(
        "operator", "scheduled_shift", "workstation", "job")


def _save(row):
    try:
        row.save()
    except IntegrityError as exc:
        if _OVERLAP in str(exc) or "uniq_open_participation_without_job" in str(exc):
            raise ParticipationError(
                "This operator already has an overlapping participation interval on that job.",
                code="overlapping_participation", status_code=409) from exc
        raise


def _station(workstation):
    station_id = getattr(workstation, "pk", workstation)
    station = Station.objects.select_related("site").filter(pk=station_id).first()
    if station is None:
        raise ParticipationError(
            "Unknown workstation.", code="not_found", status_code=404,
            details={"field": "workstation"})
    return station


def _job(job):
    job_id = getattr(job, "pk", job)
    row = (ProductionJob.objects.select_related("state", "state__current_session")
           .filter(pk=job_id).first())
    if row is None:
        raise ParticipationError(
            "Unknown job.", code="not_found", status_code=404, details={"field": "job"})
    return row


def _moment(at):
    if at is None:
        at = timezone.now()
    if not isinstance(at, datetime) or timezone.is_naive(at):
        raise ParticipationError(
            "The time must include a time zone.", code="validation_error", details={"field": "at"})
    return at.astimezone(UTC)


def _parse(value):
    if isinstance(value, datetime):
        return value.astimezone(UTC)
    text = value[:-1] + "+00:00" if isinstance(value, str) and value.endswith(("Z", "z")) else value
    return datetime.fromisoformat(text).astimezone(UTC)


def _iso(value):
    return value.astimezone(UTC).isoformat()


def _minutes(seconds):
    seconds = int(seconds)
    if seconds % 60 == 0:
        return seconds // 60
    return seconds / 60


def _operator_name(user):
    return user.get_full_name() or user.get_username()


def _default_reconcile_end(row, moment):
    scheduled_end = _scheduled_shift_occurrence_end(row)
    end = scheduled_end if scheduled_end is not None else moment
    if end > moment:
        end = moment
    if end < row.started_at:
        end = row.started_at + timedelta(microseconds=1)
    return end


def _scheduled_shift_occurrence_end(row):
    """Return the UTC end of the scheduled shift window that contains ``started_at``."""

    search_end = row.started_at + timedelta(days=2)
    try:
        result = planned_time(
            workstation=row.workstation_id, start=row.started_at, end=search_end)
    except CalendarError:
        return None
    if result["status"] != "ok":
        return None
    started = row.started_at.astimezone(UTC)
    wanted = str(row.scheduled_shift_id)
    best = None
    for segment in result["segments"]:
        shift = segment.get("shift") or {}
        if shift.get("id") != wanted:
            continue
        seg_start = _parse(segment["start"])
        seg_end = _parse(segment["end"])
        if seg_start <= started < seg_end:
            return seg_end
        if seg_start <= started and (best is None or seg_end > best):
            best = seg_end
    return best


def _interval_payload(row, label, *, at=None):
    job = None
    if row.job_id is not None:
        job = {"id": str(row.job_id), "job_number": row.job.job_number}
    payload = {
        "id": str(row.id),
        "operator": {
            "id": row.operator_id,
            "username": row.operator.get_username(),
            "display_name": _operator_name(row.operator),
        },
        "scheduled_shift": {"id": str(row.scheduled_shift_id), "name": row.scheduled_shift.name},
        "started_at": _iso(row.started_at),
        "recorded_at": _iso(row.recorded_at),
        "workstation": {"id": str(row.workstation_id), "code": row.workstation.code,
                        "name": row.workstation.name},
        "job": job,
        "ended_at": None if row.ended_at is None else _iso(row.ended_at),
        "data_quality": row.data_quality,
        "reconciliation": label,
    }
    if label == NEEDS_RECONCILIATION:
        suggested = _default_reconcile_end(row, _moment(at))
        payload["suggested_end_at"] = _iso(suggested)
    return payload


def present(row, *, at=None):
    moment = _moment(at)
    fresh = _rows().get(pk=row.pk)
    return _interval_payload(fresh, _label(fresh, moment))
