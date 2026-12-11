"""Build observations when a quantity confirmation is stored.

A pause, a suspension, a completed session with no new quantity, and a rework
marker do not call this. The quantity event is the close of one window. The
next window starts at that event's time, so a second is not shared.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from django.conf import settings
from django.utils.dateparse import parse_datetime

from apps.calendar.services import (
    KIND_OVERTIME,
    KIND_PRODUCTION,
    CalendarError,
    planned_time,
)
from apps.events.models import EventType, ProductionEvent, QuantityCategory
from apps.jobs.models import PauseInterval, ProductionSession
from apps.jobs.projector import ProjectionInconsistent, is_service_event
from apps.masterdata.models import Product
from apps.participation.models import DataQuality, ParticipationInterval
from apps.standards.activation import try_auto_activate_initial_standard
from apps.standards.models import (
    CycleTimeObservation,
    ObservationReview,
    ProposedStandard,
    ReworkInterval,
    StandardVersion,
)
from engines import learning as engine

OBSERVATION_NAMESPACE = uuid.UUID("6f1c0a2e-7b54-4c1d-9a2e-0d5c8b7a4e11")
PROPOSAL_NAMESPACE = uuid.UUID("c3a91d44-2e70-4f5b-8c16-91b0d4e7aa22")


def capture_quantity(event) -> None:
    if event.event_type != EventType.QUANTITY_RECORDED:
        return
    if event.quantity_category != QuantityCategory.PROCESSED or not is_service_event(event):
        return
    if event.job_id is None or event.quantity is None:
        raise ProjectionInconsistent("A processed quantity event has no job or quantity.")
    window_start = _window_start(event)
    window_end = event.occurred_at
    sessions = list(ProductionSession.objects.filter(job_id=event.job_id))
    pauses = list(PauseInterval.objects.filter(session__job_id=event.job_id))
    rework = list(ReworkInterval.objects.filter(job_id=event.job_id))
    presence_rows = list(ParticipationInterval.objects.filter(job_id=event.job_id))
    job = event.job
    spans = _session_spans(sessions, job, window_start, window_end)
    pause_spans = _pause_spans(pauses, window_end)
    rework_spans = [
        (row.started_at, row.ended_at) for row in rework
        if row.ended_at is not None and row.ended_at > row.started_at
    ]
    unclosed = any(row.ended_at is None for row in rework)
    after_pause = engine.subtract_work(spans, pause_spans)
    after_rework = engine.subtract_work(after_pause, rework_spans)
    calendar_resolved, working, shift_ids = _calendar(after_rework, event.station_id)
    if calendar_resolved:
        productive = _keep_working(after_rework, working)
        removed = engine.subtract_work(after_rework, working)
        calendar_spans = [(item.start, item.end) for item in removed]
    else:
        productive = after_rework
        calendar_spans = []
        shift_ids = _shift_ids(presence_rows, window_start, window_end)
    presence = [
        engine.Presence(
            row.started_at, row.ended_at, str(row.operator_id),
            row.data_quality == DataQuality.UNCERTAIN, str(row.scheduled_shift_id),
        )
        for row in presence_rows
    ]
    slices = engine.partition_staffing(productive, presence, window_end)
    unassigned = _unassigned_seconds(pauses, window_start, window_end)
    mode = job.quantity_mode
    had_slices = bool(slices)
    drafts = engine.observations_from_window(engine.Window(
        quantity=event.quantity,
        quantity_mode=mode,
        window_start=window_start,
        window_end=window_end,
        slices=tuple(slices),
        pause_spans=tuple(pause_spans),
        rework_spans=tuple(rework_spans),
        calendar_spans=tuple(calendar_spans),
        calendar_resolved=calendar_resolved,
        shift_ids=tuple(shift_ids),
        concurrent_jobs=_concurrent(job, sessions, window_start, window_end),
        unclosed_rework=unclosed,
        min_quantity=settings.LEARNING_MIN_QUANTITY,
        unassigned_pause_seconds=unassigned,
        unassigned_fraction=Decimal(settings.LEARNING_UNASSIGNED_DOWNTIME_FRACTION),
    ))
    product = Product.objects.filter(pk=event.product_id or job.product_id).first()
    family_id = None if product is None else product.family_id
    product_id = event.product_id or job.product_id
    operation_id = event.operation_id or job.operation_id
    CycleTimeObservation.objects.filter(closing_event_id=event.id).delete()
    saved = []
    for index, draft in enumerate(drafts):
        station_id, cell_id = _place(draft, event, job, sessions, had_slices)
        prior = _prior_cycles(
            product_id, operation_id, cell_id, draft.staffing, event.occurred_at)
        for earlier in saved:
            if earlier.cell_id == cell_id and earlier.staffing_arrangement == draft.staffing:
                if earlier.cycle_milliseconds is not None:
                    prior.append(earlier.cycle_milliseconds)
        draft = engine.apply_outlier(
            draft, prior, k=settings.LEARNING_OUTLIER_K,
            minimum_sample=settings.LEARNING_OUTLIER_MIN_SAMPLE)
        row = CycleTimeObservation.objects.create(
            id=_observation_id(event.id, index),
            closing_event=event,
            slice_index=index,
            job_id=event.job_id,
            product_id=product_id,
            family_id=family_id,
            operation_id=operation_id,
            station_id=station_id,
            cell_id=cell_id,
            staffing_arrangement=draft.staffing,
            operator_count=draft.operator_count,
            productive_seconds=draft.productive_seconds,
            excluded_pause_seconds=draft.excluded_pause_seconds,
            excluded_rework_seconds=draft.excluded_rework_seconds,
            excluded_calendar_seconds=draft.excluded_calendar_seconds,
            completed_quantity=draft.quantity,
            weight=draft.weight,
            occurred_at=event.occurred_at,
            window_started_at=draft.window_start,
            window_ended_at=draft.window_end,
            cycle_milliseconds=draft.cycle_milliseconds,
            flags=list(draft.flags),
            engine_valid=draft.valid,
        )
        saved.append(row)
    for row in saved:
        _ensure_proposal(row)


def observation_is_valid(row: CycleTimeObservation) -> bool:
    accepted = set(ObservationReview.objects.filter(
        observation_id=row.id, decision=ObservationReview.Decision.ACCEPTED,
    ).values_list("flag", flat=True))
    flags = [flag for flag in (row.flags or []) if flag not in accepted]
    return engine.is_valid(row.completed_quantity, row.productive_seconds, flags)


def rolling_for(product_id, operation_id, cell_id, staffing, *, as_of=None):
    samples = _valid_cycles(product_id, operation_id, cell_id, staffing, as_of=as_of)
    return engine.rolling_milliseconds(
        samples, sample_size=settings.LEARNING_ROLLING_SAMPLE_SIZE,
        statistic=settings.LEARNING_STATISTIC)


def valid_count(product_id, operation_id, cell_id, staffing) -> int:
    return len(_valid_rows(product_id, operation_id, cell_id, staffing))


def _ensure_proposal(row: CycleTimeObservation) -> None:
    """Open one proposal when the sample is ready, then auto-activate the first version.

    The id is the key plus how many versions already exist, so a rebuild finds
    the same row. A later version does not open a new proposal for an
    observation that was already in the approved sample. Recalibration stays on
    the manual supervisor path once a version exists.
    """
    rows = _valid_rows(row.product_id, row.operation_id, row.cell_id, row.staffing_arrangement)
    if len(rows) < settings.LEARNING_MIN_OBSERVATIONS:
        return
    cycles = [item.cycle_milliseconds for item in rows if item.cycle_milliseconds is not None]
    if not engine.within_cv(cycles, settings.LEARNING_MAX_CV_FOR_PROPOSAL):
        return
    if ProposedStandard.objects.filter(
            product_id=row.product_id, operation_id=row.operation_id, cell_id=row.cell_id,
            staffing_arrangement=row.staffing_arrangement,
            status=ProposedStandard.Status.PROPOSED).exists():
        try_auto_activate_initial_standard(
            product_id=row.product_id,
            operation_id=row.operation_id,
            cell_id=row.cell_id,
            staffing=row.staffing_arrangement,
        )
        return
    version_count = StandardVersion.objects.filter(
        product_id=row.product_id, operation_id=row.operation_id, cell_id=row.cell_id,
        staffing_arrangement=row.staffing_arrangement).count()
    if version_count:
        latest = StandardVersion.objects.filter(
            product_id=row.product_id, operation_id=row.operation_id, cell_id=row.cell_id,
            staffing_arrangement=row.staffing_arrangement,
        ).order_by("-version_number").first()
        if latest is not None and row.occurred_at <= latest.approved_at:
            return
    proposal_id = _proposal_id(
        row.product_id, row.operation_id, row.cell_id, row.staffing_arrangement, version_count)
    if ProposedStandard.objects.filter(pk=proposal_id).exists():
        return
    ProposedStandard.objects.create(
        id=proposal_id,
        product_id=row.product_id,
        operation_id=row.operation_id,
        cell_id=row.cell_id,
        staffing_arrangement=row.staffing_arrangement,
        status=ProposedStandard.Status.PROPOSED,
        opened_at=row.occurred_at,
    )
    try_auto_activate_initial_standard(
        product_id=row.product_id,
        operation_id=row.operation_id,
        cell_id=row.cell_id,
        staffing=row.staffing_arrangement,
    )


def _valid_rows(product_id, operation_id, cell_id, staffing):
    rows = CycleTimeObservation.objects.filter(
        product_id=product_id, operation_id=operation_id, cell_id=cell_id,
        staffing_arrangement=staffing,
    ).order_by("occurred_at", "slice_index")
    return [row for row in rows if observation_is_valid(row)]


def _valid_cycles(product_id, operation_id, cell_id, staffing, *, as_of):
    rows = _valid_rows(product_id, operation_id, cell_id, staffing)
    if settings.LEARNING_WINDOW_DAYS and as_of is not None:
        cutoff = as_of - timedelta(days=settings.LEARNING_WINDOW_DAYS)
        rows = [row for row in rows if row.occurred_at >= cutoff]
    return [row.cycle_milliseconds for row in rows if row.cycle_milliseconds is not None]


def _prior_cycles(product_id, operation_id, cell_id, staffing, occurred_at):
    rows = CycleTimeObservation.objects.filter(
        product_id=product_id, operation_id=operation_id, cell_id=cell_id,
        staffing_arrangement=staffing, occurred_at__lt=occurred_at,
        cycle_milliseconds__isnull=False,
    ).order_by("occurred_at", "slice_index")
    return [row.cycle_milliseconds for row in rows]


def _place(draft, event, job, sessions, had_slices):
    """Keep a workstation or area only when this job or session had one."""
    if draft.station_id is not None:
        station_id = uuid.UUID(str(draft.station_id))
    elif not had_slices and event.station_id is not None:
        station_id = event.station_id
    else:
        station_id = None
    if draft.cell_id is not None:
        if isinstance(draft.cell_id, uuid.UUID):
            cell_id = draft.cell_id
        else:
            cell_id = uuid.UUID(str(draft.cell_id))
    elif not had_slices:
        cell_id = job.cell_id
        if cell_id is None:
            for session in sessions:
                if session.cell_id is not None:
                    cell_id = session.cell_id
                    break
    else:
        cell_id = None
    return station_id, cell_id


def _window_start(event) -> datetime:
    previous = (ProductionEvent.objects.filter(
        job_id=event.job_id, event_type=EventType.QUANTITY_RECORDED,
        quantity_category=QuantityCategory.PROCESSED, sequence__lt=event.sequence,
    ).order_by("-sequence").values_list("occurred_at", flat=True).first())
    if previous is not None:
        return previous
    started = (ProductionSession.objects.filter(job_id=event.job_id)
               .order_by("started_at").values_list("started_at", flat=True).first())
    return started or event.occurred_at


def _session_spans(sessions, job, window_start, window_end):
    spans = []
    for session in sessions:
        start = max(session.started_at, window_start)
        end = session.ended_at or window_end
        end = min(end, window_end)
        if end <= start:
            continue
        cell_id = session.cell_id or job.cell_id
        spans.append(engine.WorkSpan(start, end, str(session.station_id), cell_id))
    return spans


def _pause_spans(pauses, window_end):
    spans = []
    for pause in pauses:
        end = pause.ended_at or window_end
        if end > pause.started_at:
            spans.append((pause.started_at, end))
    return spans


def _unassigned_seconds(pauses, window_start, window_end) -> int:
    spans = [
        (pause.started_at, pause.ended_at or window_end)
        for pause in pauses
        if pause.reason_id is None and (pause.ended_at or window_end) > pause.started_at
    ]
    return engine.overlap_seconds(spans, window_start, window_end)


def _calendar(spans, station_id):
    if not spans or station_id is None:
        return False, [], []
    start = min(item.start for item in spans)
    end = max(item.end for item in spans)
    if end <= start:
        return False, [], []
    try:
        result = planned_time(workstation=station_id, start=start, end=end)
    except CalendarError:
        return False, [], []
    if result["status"] != "ok":
        return False, [], []
    working = []
    shifts = []
    for segment in result["segments"]:
        if segment["kind"] not in {KIND_PRODUCTION, KIND_OVERTIME}:
            continue
        segment_start = parse_datetime(segment["start"])
        segment_end = parse_datetime(segment["end"])
        if segment_start is None or segment_end is None:
            continue
        if segment_start.tzinfo is None:
            segment_start = segment_start.replace(tzinfo=UTC)
        if segment_end.tzinfo is None:
            segment_end = segment_end.replace(tzinfo=UTC)
        working.append((segment_start, segment_end))
        shift = segment.get("shift") or {}
        if shift.get("id"):
            shifts.append(shift["id"])
    return True, working, list(dict.fromkeys(shifts))


def _keep_working(spans, working):
    kept = []
    for span in spans:
        for start, end in engine.intersect_spans([(span.start, span.end)], working):
            kept.append(engine.WorkSpan(start, end, span.station_id, span.cell_id))
    return kept


def _shift_ids(rows, window_start, window_end):
    found = []
    for row in rows:
        end = row.ended_at or window_end
        if row.started_at < window_end and end > window_start:
            found.append(str(row.scheduled_shift_id))
    return list(dict.fromkeys(found))


def _concurrent(job, sessions, window_start, window_end) -> bool:
    cell_ids = {session.cell_id for session in sessions if session.cell_id}
    if job.cell_id:
        cell_ids.add(job.cell_id)
    if not cell_ids:
        return False
    others = ProductionSession.objects.filter(cell_id__in=cell_ids).exclude(job_id=job.pk)
    for session in others:
        end = session.ended_at or window_end
        if session.started_at < window_end and end > window_start:
            return True
    return False


def _observation_id(event_id, index) -> uuid.UUID:
    return uuid.uuid5(OBSERVATION_NAMESPACE, f"{event_id}:{index}")


def _proposal_id(product_id, operation_id, cell_id, staffing, version_count) -> uuid.UUID:
    cell = cell_id or "-"
    return uuid.uuid5(
        PROPOSAL_NAMESPACE, f"{product_id}:{operation_id}:{cell}:{staffing}:{version_count}")
