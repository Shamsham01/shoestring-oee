"""Reads for Target Learning. No OEE and no performance figure."""

from __future__ import annotations

from django.conf import settings
from django.db.models import Q
from django.utils import timezone

from apps.jobs.models import ProductionJob, ProductionSession
from apps.participation.models import ParticipationInterval
from apps.standards.activation import open_proposals
from apps.standards.capture import pull_learning_station_id
from apps.standards.models import (
    CycleTimeObservation,
    ProposedStandard,
    ReworkInterval,
    StandardVersion,
)
from apps.standards.validity import observation_is_valid, rolling_for, valid_count
from engines import learning as learning_engine
from engines.learning import ONE, TWO_OR_MORE, UNSTAFFED


def job_status(job: ProductionJob) -> dict:
    session = ProductionSession.objects.filter(job=job, state="ACTIVE").first()
    if session is None:
        session = ProductionSession.objects.filter(job=job, state="PAUSED").first()
    cell_id = None
    if session is not None and session.cell_id:
        cell_id = session.cell_id
    elif job.cell_id:
        cell_id = job.cell_id
    station_id = job.station_id if job.step_sequence is not None else None
    staffing = _current_staffing(job)
    count = valid_count(job.product_id, job.operation_id, cell_id, station_id)
    approved = _approved(job.product_id, job.operation_id, cell_id, station_id)
    open_rework = False
    rework_started_at = None
    if session is not None:
        open_row = ReworkInterval.objects.filter(
            session_id=session.id, ended_at__isnull=True).first()
        open_rework = open_row is not None
        if open_row is not None:
            rework_started_at = open_row.started_at.isoformat()
    body = {
        "learning_mode": approved is None,
        "valid_observations": count,
        "min_observations": settings.LEARNING_MIN_OBSERVATIONS,
        "staffing_arrangement": staffing,
        "assembly_area": None if cell_id is None else str(cell_id),
        "open_rework": open_rework,
        "rework_started_at": rework_started_at,
    }
    body.update(_exclusion_feedback(job))
    return body


def _exclusion_feedback(job: ProductionJob) -> dict:
    """Recent invalid observations for this job (lightweight, optional fields)."""
    rows = list(
        CycleTimeObservation.objects.filter(job_id=job.id)
        .order_by("-occurred_at", "-slice_index")[:30])
    excluded = 0
    flag_counts: dict[str, int] = {}
    latest_flags: list[str] = []
    for row in rows:
        if observation_is_valid(row):
            continue
        excluded += 1
        if not latest_flags:
            latest_flags = [
                flag for flag in (row.flags or [])
                if flag in learning_engine.EXCLUSION_FLAGS
            ]
        for flag in row.flags or []:
            if flag in learning_engine.EXCLUSION_FLAGS:
                flag_counts[flag] = flag_counts.get(flag, 0) + 1
    if excluded < 1:
        return {}
    payload: dict = {"excluded_observations": excluded}
    if latest_flags:
        payload["latest_exclusion_flags"] = latest_flags
    if flag_counts:
        payload["exclusion_flag_counts"] = flag_counts
    return payload


def review_board(*, workstation_id=None, area_id=None) -> dict:
    observations_qs = CycleTimeObservation.objects.select_related(
        "job", "product", "operation", "cell")
    standards_qs_cells = None
    empty_reason = None
    if workstation_id:
        from apps.masterdata.models import Station
        station = _existing(Station, workstation_id)
        if station is None:
            return _empty_board("unknown_workstation")
        observations_qs = observations_qs.filter(station_id=station.id)
        standards_qs_cells = station.cell_id
    if area_id:
        if area_id == "none":
            observations_qs = observations_qs.filter(cell__isnull=True)
            standards_qs_cells = None
            filter_null_cell = True
        else:
            from apps.masterdata.models import AssemblyCell
            cell = _existing(AssemblyCell, area_id)
            if cell is None:
                return _empty_board("unknown_area")
            observations_qs = observations_qs.filter(cell_id=cell.id)
            standards_qs_cells = cell.id
            filter_null_cell = False
    else:
        filter_null_cell = False
    filtered = bool(workstation_id or area_id)
    keys = {}
    source = observations_qs.iterator() if filtered else (
        CycleTimeObservation.objects.all().iterator())
    for row in source:
        keys[(row.product_id, row.operation_id, row.cell_id, row.learning_station_id)] = None
    proposals = ProposedStandard.objects.all()
    versions = StandardVersion.objects.all()
    if filtered:
        if area_id == "none" or filter_null_cell:
            proposals = proposals.filter(cell__isnull=True)
            versions = versions.filter(cell__isnull=True)
        elif standards_qs_cells is not None or workstation_id:
            proposals = proposals.filter(cell_id=standards_qs_cells)
            versions = versions.filter(cell_id=standards_qs_cells)
    if workstation_id:
        station_filter = Q(station_id=station.id) if pull_learning_station_id(station.id) else Q(
            station_id__isnull=True)
        proposals = proposals.filter(station_filter)
        versions = versions.filter(station_filter)
    for row in proposals:
        keys[(row.product_id, row.operation_id, row.cell_id, row.station_id)] = None
    for row in versions:
        keys[(row.product_id, row.operation_id, row.cell_id, row.station_id)] = None
    standards = [_standard_row(*value) for value in keys]
    observations = []
    rows = observations_qs.order_by("-occurred_at", "-slice_index")[:50]
    for row in rows:
        observations.append({
            "id": str(row.id),
            "job_number": row.job.job_number,
            "product_code": row.product.code,
            "operation_name": row.operation.name,
            "assembly_area": None if row.cell_id is None else row.cell.name,
            "staffing_arrangement": row.staffing_arrangement,
            "completed_quantity": row.completed_quantity,
            "weight": row.weight,
            "productive_seconds": row.productive_seconds,
            "excluded_pause_seconds": row.excluded_pause_seconds,
            "excluded_rework_seconds": row.excluded_rework_seconds,
            "occurred_at": row.occurred_at.isoformat(),
            "flags": list(row.flags or []),
            "valid": observation_is_valid(row),
        })
    body = {
        "min_observations": settings.LEARNING_MIN_OBSERVATIONS,
        "standards": standards,
        "observations": observations,
    }
    if filtered:
        body["empty_reason"] = empty_reason
    return body


def _empty_board(reason) -> dict:
    return {
        "min_observations": settings.LEARNING_MIN_OBSERVATIONS,
        "standards": [],
        "observations": [],
        "empty_reason": reason,
    }


def _existing(model, value):
    import uuid
    try:
        pk = uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        return None
    return model.objects.filter(pk=pk).first()


def _standard_row(product_id, operation_id, cell_id, station_id) -> dict:
    from apps.masterdata.models import AssemblyCell, Operation, Product, Station
    product = Product.objects.get(pk=product_id)
    operation = Operation.objects.get(pk=operation_id)
    cell = None if cell_id is None else AssemblyCell.objects.filter(pk=cell_id).first()
    station = None if station_id is None else Station.objects.get(pk=station_id)
    approved = _approved(product_id, operation_id, cell_id, station_id)
    proposal = open_proposals(
        product_id=product_id, operation_id=operation_id, cell_id=cell_id,
        station_id=station_id).first()
    rolling = rolling_for(product_id, operation_id, cell_id, station_id)
    return {
        "product_code": product.code,
        "product_name": product.name,
        "operation_name": operation.name,
        "assembly_area": None if cell is None else cell.name,
        "workstation_code": None if station is None else station.code,
        "valid_observations": valid_count(product_id, operation_id, cell_id, station_id),
        "min_observations": settings.LEARNING_MIN_OBSERVATIONS,
        "learning_mode": approved is None,
        "rolling_cycle_seconds": _seconds(rolling),
        "approved_cycle_seconds": (
            None if approved is None else _seconds(approved.cycle_milliseconds)),
        "approved_version": None if approved is None else approved.version_number,
        "proposal_id": None if proposal is None else str(proposal.id),
    }


def _approved(product_id, operation_id, cell_id, station_id=None):
    """Resolve legacy approved labels by effective date, never by who is signed in."""
    return StandardVersion.objects.filter(
        product_id=product_id, operation_id=operation_id, cell_id=cell_id, station_id=station_id,
        effective_from__lte=timezone.now(),
    ).order_by("-effective_from", "-id").first()


def _current_staffing(job) -> str:
    open_rows = ParticipationInterval.objects.filter(job=job, ended_at__isnull=True)
    count = open_rows.values("operator_id").distinct().count()
    if count <= 0:
        return UNSTAFFED
    if count == 1:
        return ONE
    return TWO_OR_MORE


def _seconds(milliseconds):
    if milliseconds is None:
        return None
    return f"{milliseconds / 1000:.3f}"
