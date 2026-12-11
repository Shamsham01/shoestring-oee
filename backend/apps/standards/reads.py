"""Reads for Target Learning. No OEE and no performance figure."""

from __future__ import annotations

from django.conf import settings

from apps.jobs.models import ProductionJob, ProductionSession
from apps.participation.models import ParticipationInterval
from apps.standards.capture import observation_is_valid, rolling_for, valid_count
from apps.standards.models import (
    CycleTimeObservation,
    ProposedStandard,
    ReworkInterval,
    StandardVersion,
)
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
    staffing = _current_staffing(job)
    count = valid_count(job.product_id, job.operation_id, cell_id, staffing)
    approved = _approved(job.product_id, job.operation_id, cell_id, staffing)
    open_rework = False
    if session is not None:
        open_rework = ReworkInterval.objects.filter(
            session_id=session.id, ended_at__isnull=True).exists()
    return {
        "learning_mode": approved is None,
        "valid_observations": count,
        "min_observations": settings.LEARNING_MIN_OBSERVATIONS,
        "staffing_arrangement": staffing,
        "assembly_area": None if cell_id is None else str(cell_id),
        "open_rework": open_rework,
    }


def review_board() -> dict:
    keys = {}
    for row in CycleTimeObservation.objects.all().iterator():
        keys[_key(row.product_id, row.operation_id, row.cell_id, row.staffing_arrangement)] = (
            row.product_id, row.operation_id, row.cell_id, row.staffing_arrangement)
    for row in ProposedStandard.objects.all():
        keys[_key(row.product_id, row.operation_id, row.cell_id, row.staffing_arrangement)] = (
            row.product_id, row.operation_id, row.cell_id, row.staffing_arrangement)
    for row in StandardVersion.objects.all():
        keys[_key(row.product_id, row.operation_id, row.cell_id, row.staffing_arrangement)] = (
            row.product_id, row.operation_id, row.cell_id, row.staffing_arrangement)
    standards = [_standard_row(*value) for value in keys.values()]
    observations = []
    rows = (CycleTimeObservation.objects.select_related("job", "product", "operation", "cell")
            .order_by("-occurred_at", "-slice_index")[:50])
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
    return {
        "min_observations": settings.LEARNING_MIN_OBSERVATIONS,
        "standards": standards,
        "observations": observations,
    }


def _standard_row(product_id, operation_id, cell_id, staffing) -> dict:
    from apps.masterdata.models import AssemblyCell, Operation, Product
    product = Product.objects.get(pk=product_id)
    operation = Operation.objects.get(pk=operation_id)
    cell = None if cell_id is None else AssemblyCell.objects.filter(pk=cell_id).first()
    approved = _approved(product_id, operation_id, cell_id, staffing)
    proposal = ProposedStandard.objects.filter(
        product_id=product_id, operation_id=operation_id, cell_id=cell_id,
        staffing_arrangement=staffing, status=ProposedStandard.Status.PROPOSED).first()
    rolling = rolling_for(product_id, operation_id, cell_id, staffing)
    return {
        "product_code": product.code,
        "product_name": product.name,
        "operation_name": operation.name,
        "assembly_area": None if cell is None else cell.name,
        "staffing_arrangement": staffing,
        "valid_observations": valid_count(product_id, operation_id, cell_id, staffing),
        "min_observations": settings.LEARNING_MIN_OBSERVATIONS,
        "learning_mode": approved is None,
        "rolling_cycle_seconds": _seconds(rolling),
        "approved_cycle_seconds": (
            None if approved is None else _seconds(approved.cycle_milliseconds)),
        "approved_version": None if approved is None else approved.version_number,
        "proposal_id": None if proposal is None else str(proposal.id),
    }


def _approved(product_id, operation_id, cell_id, staffing):
    return (StandardVersion.objects.filter(
        product_id=product_id, operation_id=operation_id, cell_id=cell_id,
        staffing_arrangement=staffing,
    ).order_by("-version_number").first())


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


def _key(product_id, operation_id, cell_id, staffing):
    return (str(product_id), str(operation_id), "" if cell_id is None else str(cell_id), staffing)
