"""Production command services.

One command, one database transaction. The transaction locks workstation state,
then the job row, then job state, always in id order. That is the same order as
the plan-lock trigger, which holds the job row and then updates job state. It
then rebuilds a stale projection before it will believe a ``NOT_STARTED`` row,
loads that state, asks the pure engine, and appends the events the engine
returns. A failure rolls the whole command back. A deadlock or a lock timeout
retries that same transaction, with the same idempotency key.

``sequence`` is left to the database. ``job_sequence`` and ``station_sequence``
are assigned here, under the locks. The reporting watermark stays on ``txid``.
There is no REST layer in this module.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
import uuid
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta

from django.conf import settings
from django.db import IntegrityError, OperationalError, connection, transaction
from django.utils import timezone

from apps.core.errors import ApiError
from apps.events.models import ProductionEvent
from apps.events.services import IdempotencyConflict, record_event
from apps.jobs.actor import SESSION_LOGIN, Actor
from apps.jobs.limits import production_limits
from apps.jobs.models import (
    JobState,
    JobStatus,
    PauseInterval,
    ProductionJob,
    ProductionSession,
    WorkstationState,
)
from apps.jobs.projector import (
    ProjectionInconsistent,
    bare_production_events,
    engine_state,
    involved_ids,
    projection_is_stale,
    rebuild_locked,
)
from apps.masterdata.models import AssemblyCell, Operation, Product, ReasonCode, Site, Station
from apps.masterdata.suspend_reasons import ensure_suspend_reasons, other_suspend_reason
from engines import production as engine

logger = logging.getLogger(__name__)

# Local to the command transaction. Held until commit or rollback.
LOCK_TIMEOUT = "10s"
# Whole-transaction retries after PostgreSQL deadlock (40P01) or lock_timeout
# (55P03). Other database errors are not retried. The idempotency key is the
# one the caller already passed; a retry does not mint a new one.
LOCK_ATTEMPTS = 4
LOCK_BACKOFF_SECONDS = 0.05
WIDEN_ATTEMPTS = 8
# How many lock conflicts the process has retried. Tests reset it.
lock_conflict_retries = 0

FUTURE_LIMIT = timedelta(minutes=2)
LATE_LIMIT = timedelta(minutes=15)
_CREATION_CONSTRAINT = "jobs_productionjob_creation_key_key"
_JOB_NUMBER_CONSTRAINT = "uniq_job_site_number"

_STATUS = {
    "validation_error": 400,
    "idempotency_key_required": 400,
    "not_found": 404,
    "permission_denied": 403,
    "reason_not_permitted": 403,
    "reason_already_set": 403,
    "engine_state_invalid": 500,
    "projection_inconsistent": 500,
}


class NeedWiderLock(Exception):
    """The command needs more rows, and they must be locked in a fresh attempt."""

    def __init__(self, stations, jobs):
        super().__init__("lock set is incomplete")
        self.stations = set(stations)
        self.jobs = set(jobs)


class _Replay(Exception):
    def __init__(self, event, fingerprint):
        super().__init__(event.idempotency_key)
        self.event = event
        self.fingerprint = fingerprint


@dataclass(frozen=True)
class CommandResult:
    created: bool
    job: ProductionJob
    session: ProductionSession | None
    events: tuple


@dataclass(frozen=True)
class SplitResult:
    """The source job, revised down, and the new job that holds the split quantity."""

    created: bool
    source_job: ProductionJob
    job: ProductionJob
    events: tuple


def create_job(*, actor: Actor, idempotency_key: str, site_id, job_number: str,
               product_id, operation_id, quantity_mode, planned_quantity=None,
               station_id=None, cell_id=None, external_reference: str = "",
               order_id=None, scan_identity: str = "", flow_step: bool = False) -> CommandResult:
    """Create one job. This is master data, not an event.

    The original plan is not edited here. An authorised revision is a separate
    command. ``order_id`` is included in the idempotency fingerprint only when
    the request names an order, so a retry of a job created without one still
    matches.
    """
    _require_actor(actor)
    if flow_step:
        _require_production(actor)
    else:
        _require_creator(actor)
    key = _check_key(idempotency_key)
    if not isinstance(job_number, str) or not job_number.strip():
        raise _invalid("Job number is required.", field="job_number")
    if not isinstance(external_reference, str):
        raise _invalid("The external reference must be text.", field="external_reference")
    site_id = _uuid(site_id, "site")
    product = _master(Product, _uuid(product_id, "product"), "product")
    operation = _master(Operation, _uuid(operation_id, "operation"), "operation")
    station = _master(Station, _uuid(station_id, "station"), "station") if station_id else None
    if station is None:
        raise _invalid("A job needs an assigned workstation.", field="station")
    if station.is_pull_step != flow_step or (flow_step and not order_id):
        raise ApiError("Create step jobs through the pull queue.",
                       code="pull_queue_required", status_code=409)
    cell = _master(AssemblyCell, _uuid(cell_id, "cell"), "cell") if cell_id else None
    for record, field in ((product, "product"), (operation, "operation"),
                          (station, "station"), (cell, "cell")):
        if record is not None and record.site_id != site_id:
            raise ApiError("The job's records are not all at one site.", code="site_mismatch",
                           status_code=409, details={"field": field})
    try:
        mode = engine.QuantityMode(quantity_mode)
        planned = engine.resolve_planned_quantity(mode, planned_quantity, production_limits())
    except engine.Rejected as exc:
        raise _from_engine(exc) from exc
    if order_id is not None:
        order_id = _uuid(order_id, "order")
    fingerprint_fields = {
        "command": "create_job", "user_id": str(actor.user.pk), "site_id": str(site_id),
        "job_number": job_number.strip(), "product_id": str(product.pk),
        "operation_id": str(operation.pk), "station_id": str(station.pk),
        "cell_id": str(cell.pk) if cell else None, "quantity_mode": str(quantity_mode),
        "planned_quantity": planned_quantity, "external_reference": external_reference,
    }
    if order_id is not None:
        fingerprint_fields["order_id"] = str(order_id)
    if flow_step:
        fingerprint_fields["step_sequence"] = station.step_sequence
    if scan_identity:
        if not isinstance(scan_identity, str) or len(scan_identity) > 160:
            raise _invalid("The scan identity is not valid.", field="code")
        fingerprint_fields["scan_identity"] = scan_identity
    fingerprint = _fingerprint(fingerprint_fields)
    existing = ProductionJob.objects.filter(creation_key=key).first()
    if existing is not None:
        return _replay_job(existing, fingerprint)
    try:
        with transaction.atomic():
            from apps.orders.quantities import allocated_and_processed
            from apps.orders.services import lock_order_for_job, lock_order_jobs
            from apps.quality.policy import policy_for_new_job
            order = None
            if order_id is not None:
                order = lock_order_for_job(order_id)
                if order.site_id != site_id or order.product_id != product.pk:
                    raise ApiError(
                        "The job's product and site must match the production order.",
                        code="order_mismatch", status_code=409, details={"field": "order"})
                if flow_step:
                    if (order.production_cell_id != station.production_cell_id
                            or order.flow_operation_id != operation.pk or cell_id != station.cell_id
                            or planned != order.current_planned_quantity):
                        raise ApiError("That job does not match the pull route.",
                                       code="order_mismatch", status_code=409)
                else:
                    if order.production_cell_id:
                        raise ApiError("Use that order's cell pull queue.",
                                       code="pull_queue_required", status_code=409)
                    lock_order_jobs(order.pk)
                    allocated, _processed = allocated_and_processed(order.pk)
                    if allocated + planned > order.current_planned_quantity:
                        raise ApiError(
                            "The jobs would be planned for more than the order.",
                            code="plan_exceeds_order", status_code=409,
                            details={
                                "allocated": allocated,
                                "order_plan": order.current_planned_quantity,
                                "job_plan": planned,
                            })
            job = ProductionJob.objects.create(
                site_id=site_id, job_number=job_number.strip(), product=product,
                operation=operation, station=station, cell=cell, order=order,
                quantity_mode=mode.value,
                planned_quantity=planned, external_reference=external_reference,
                creation_key=key, creation_fingerprint=fingerprint,
                scan_identity=scan_identity,
                step_sequence=station.step_sequence if flow_step else None,
                quality_policy=policy_for_new_job())
    except engine.Rejected as exc:
        raise _from_engine(exc) from exc
    except IntegrityError as exc:
        constraint = _constraint_name(exc)
        if constraint == _CREATION_CONSTRAINT:
            return _replay_job(ProductionJob.objects.get(creation_key=key), fingerprint)
        if constraint == _JOB_NUMBER_CONSTRAINT:
            raise ApiError("A job with this number already exists at the site.",
                           code="job_number_exists", status_code=409) from exc
        raise
    return CommandResult(created=True, job=job, session=None, events=())


def revise_job_plan(*, actor: Actor, idempotency_key: str, job_id, quantity, reason: str,
                    now=None) -> CommandResult:
    """Append a PLAN_REVISED event. The job's original planned quantity stays."""
    _require_actor(actor)
    if not actor.has_role("supervisor", "administrator"):
        raise ApiError("You are not allowed to revise a planned quantity.",
                       code="permission_denied", status_code=403)
    key = _check_key(idempotency_key)
    job_id = _uuid(job_id, "job")
    if ProductionJob.objects.filter(pk=job_id, step_sequence__isnull=False).exists():
        raise ApiError("Manage the quantity through the cell schedule.",
                       code="pull_queue_required", status_code=409)
    if type(quantity) is not int or not 1 <= quantity <= 2_147_483_647:
        raise _invalid("Quantity must be a whole number of at least 1.", field="quantity")
    if not isinstance(reason, str) or any(ord(char) < 32 for char in reason):
        raise _invalid("A reason is required.", field="reason")
    why = reason.strip()
    if not why or len(why) > 200:
        raise _invalid("A reason is required.", field="reason")
    fingerprint = _request_fingerprint("revise_job_plan", actor, {
        "job_id": str(job_id), "quantity": quantity, "reason": why,
    })
    if not ProductionJob.objects.filter(pk=job_id).exists():
        raise ApiError("Unknown job.", code="not_found", status_code=404, details={"field": "job"})
    order_id = ProductionJob.objects.filter(pk=job_id).values_list("order_id", flat=True).get()
    try:
        with transaction.atomic():
            from apps.orders.quantities import allocated_and_processed
            from apps.orders.services import lock_order_for_job, lock_order_jobs
            order = lock_order_for_job(order_id) if order_id is not None else None
            if order is not None:
                lock_order_jobs(order.pk)
            _lock_jobs([job_id])
            job = ProductionJob.objects.select_related("site", "product", "operation").get(
                pk=job_id)
            state = JobState.objects.get(job_id=job.pk)
            existing = ProductionEvent.objects.filter(idempotency_key=key).first()
            if existing is not None:
                if (existing.payload or {}).get("command_fingerprint") != fingerprint:
                    raise IdempotencyConflict(details={"event_id": str(existing.id)})
                return CommandResult(created=False, job=job, session=None, events=(existing,))
            if quantity == state.current_planned_quantity:
                raise ApiError("The planned quantity is already that value.",
                               code="plan_unchanged", status_code=400,
                               details={"field": "quantity"})
            if quantity < state.processed_total:
                raise ApiError(
                    "The planned quantity cannot be below the quantity already processed.",
                    code="plan_below_processed", status_code=409,
                    details={"processed": state.processed_total, "quantity": quantity})
            if order is not None:
                allocated, _processed = allocated_and_processed(order.pk)
                others = allocated - state.current_planned_quantity
                if others + quantity > order.current_planned_quantity:
                    raise ApiError(
                        "The jobs would be planned for more than the order.",
                        code="plan_exceeds_order", status_code=409,
                        details={
                            "allocated": others,
                            "order_plan": order.current_planned_quantity,
                            "quantity": quantity,
                        })
            moment = now or timezone.now()
            if moment.tzinfo is None:
                raise _invalid("The server clock must be timezone-aware.", field="occurred_at")
            result = record_event(
                idempotency_key=key, event_type="PLAN_REVISED", schema_version=1,
                occurred_at=moment, source="SUPERVISOR_UI", site=job.site,
                recorded_by=actor.user, job=job, product=job.product, operation=job.operation,
                payload={
                    "planned_quantity": quantity,
                    "previous_quantity": state.current_planned_quantity,
                    "reason": why,
                    "command_fingerprint": fingerprint,
                })
    except IntegrityError as exc:
        message = str(exc)
        if "already processed" in message or "below the quantity already processed" in message:
            raise ApiError(
                "The planned quantity cannot be below the quantity already processed.",
                code="plan_below_processed", status_code=409) from exc
        if "more than the order" in message:
            raise ApiError("The jobs would be planned for more than the order.",
                           code="plan_exceeds_order", status_code=409) from exc
        raise
    return CommandResult(created=result.created, job=job, session=None, events=(result.event,))


def split_remaining_plan(*, actor: Actor, idempotency_key: str, job_id, reason: str,
                         split_quantity=None, target_workstation_id=None, now=None
                         ) -> SplitResult:
    """Move remaining planned quantity onto a new job.

    The source job's current plan falls by ``split_quantity`` through one
    ``PLAN_REVISED`` event, the same revision record as ``revise_job_plan``.
    The original planned-quantity column stays. The new job is ``NOT_STARTED``
    with processed quantity 0. Scrap, rework, quality events, and production
    time stay on the source and are not copied. There is no merge.

    Allowed: a ``SUSPENDED`` or ``IN_PROGRESS`` job with processed quantity > 0
    and remaining quantity > 0 (a full split sets the source plan to the
    processed quantity), or a partial split of ``NOT_STARTED`` so the source
    keeps at least 1.

    Refused: ``COMPLETED`` (``split_not_allowed``), remaining <= 0
    (``nothing_to_split``), a full split of ``NOT_STARTED``, and a suspended
    or in-progress job that has not processed anything.

    ``split_quantity`` defaults to the full remainder. ``target_workstation_id``
    defaults to the source workstation and must be active at the same site.
    Supervisors and administrators only, the same roles as plan revision.
    The same idempotency key stores one source revision and one new job.
    """
    _require_actor(actor)
    if not actor.has_role("supervisor", "administrator"):
        raise ApiError("You are not allowed to split a planned quantity.",
                       code="permission_denied", status_code=403)
    key = _check_key(idempotency_key)
    job_id = _uuid(job_id, "job")
    if ProductionJob.objects.filter(pk=job_id, step_sequence__isnull=False).exists():
        raise ApiError("Manage the quantity through the cell schedule.",
                       code="pull_queue_required", status_code=409)
    if not isinstance(reason, str) or any(ord(char) < 32 for char in reason):
        raise _invalid("A reason is required.", field="reason")
    why = reason.strip()
    if not why or len(why) > 200:
        raise _invalid("A reason is required.", field="reason")
    if split_quantity is not None and (
            type(split_quantity) is not int or not 1 <= split_quantity <= 2_147_483_647):
        raise _invalid("Split quantity must be a whole number of at least 1.",
                       field="split_quantity")
    if target_workstation_id in (None, ""):
        target_workstation_id = None
    else:
        target_workstation_id = _uuid(target_workstation_id, "target_workstation_id")
    fingerprint = _request_fingerprint("split_remaining_plan", actor, {
        "job_id": str(job_id),
        "reason": why,
        "split_quantity": split_quantity,
        "target_workstation_id": (
            None if target_workstation_id is None else str(target_workstation_id)),
    })
    replay = _split_replay(key, fingerprint)
    if replay is not None:
        return replay
    if not ProductionJob.objects.filter(pk=job_id).exists():
        raise ApiError("Unknown job.", code="not_found", status_code=404, details={"field": "job"})
    order_id = ProductionJob.objects.filter(pk=job_id).values_list("order_id", flat=True).get()
    try:
        with transaction.atomic():
            from apps.orders.services import lock_order_for_job, lock_order_jobs
            if order_id is not None:
                lock_order_for_job(order_id)
                lock_order_jobs(order_id)
            _lock_jobs([job_id])
            replay = _split_replay(key, fingerprint)
            if replay is not None:
                return replay
            job = ProductionJob.objects.select_related(
                "site", "product", "operation", "station", "cell", "quality_policy", "order",
            ).get(pk=job_id)
            state = JobState.objects.get(job_id=job.pk)
            quantity, new_plan = _split_amount(state, split_quantity)
            station = _split_workstation(job, target_workstation_id)
            number = _split_job_number(job.site_id, job.job_number)
            new_id = uuid.uuid4()
            moment = now or timezone.now()
            if moment.tzinfo is None:
                raise _invalid("The server clock must be timezone-aware.", field="occurred_at")
            result = record_event(
                idempotency_key=key, event_type="PLAN_REVISED", schema_version=1,
                occurred_at=moment, source="SUPERVISOR_UI", site=job.site,
                recorded_by=actor.user, job=job, product=job.product, operation=job.operation,
                payload={
                    "planned_quantity": new_plan,
                    "previous_quantity": state.current_planned_quantity,
                    "reason": why,
                    "command_fingerprint": fingerprint,
                    "split_quantity": quantity,
                    "split_job_id": str(new_id),
                    "split_job_number": number,
                    "target_workstation_id": str(station.pk),
                })
            if not result.created:
                raise IdempotencyConflict(details={"event_id": str(result.event.id)})
            new_job = ProductionJob.objects.create(
                id=new_id, site_id=job.site_id, job_number=number, product=job.product,
                operation=job.operation, station=station, cell=job.cell, order=job.order,
                quantity_mode=job.quantity_mode, planned_quantity=quantity,
                external_reference="", creation_key=key, creation_fingerprint=fingerprint,
                scan_identity="", quality_policy=job.quality_policy)
            if job.order_id is not None:
                from apps.orders.quantities import allocated_and_processed
                allocated, _processed = allocated_and_processed(job.order_id)
                if allocated > job.order.current_planned_quantity:
                    raise ApiError(
                        "The jobs would be planned for more than the order.",
                        code="plan_exceeds_order", status_code=409,
                        details={
                            "allocated": allocated,
                            "order_plan": job.order.current_planned_quantity,
                        })
    except IntegrityError as exc:
        message = str(exc)
        if "already processed" in message or "below the quantity already processed" in message:
            raise ApiError(
                "The planned quantity cannot be below the quantity already processed.",
                code="plan_below_processed", status_code=409) from exc
        if "more than the order" in message:
            raise ApiError("The jobs would be planned for more than the order.",
                           code="plan_exceeds_order", status_code=409) from exc
        constraint = _constraint_name(exc)
        if constraint == _CREATION_CONSTRAINT:
            replay = _split_replay(key, fingerprint)
            if replay is not None:
                return replay
        if constraint == _JOB_NUMBER_CONSTRAINT:
            raise ApiError("A job with this number already exists at the site.",
                           code="job_number_exists", status_code=409) from exc
        raise
    return SplitResult(created=True, source_job=job, job=new_job, events=(result.event,))


def _split_amount(state, requested):
    """The quantity to move, and the source job's new current plan."""
    planned = state.current_planned_quantity
    processed = state.processed_total
    remaining = planned - processed
    if state.status == JobStatus.COMPLETED:
        raise ApiError("A completed job cannot be split.", code="split_not_allowed",
                       status_code=409, details={"status": state.status, "remaining": remaining})
    if remaining <= 0:
        raise ApiError("This job has no remaining planned quantity to split.",
                       code="nothing_to_split", status_code=409,
                       details={"remaining": remaining, "processed": processed, "planned": planned})
    quantity = remaining if requested is None else requested
    if quantity > remaining:
        raise ApiError(
            "The split quantity cannot be more than the remaining planned quantity.",
            code="split_quantity_invalid", status_code=409,
            details={"remaining": remaining, "split_quantity": quantity})
    full = quantity == remaining
    if state.status == JobStatus.NOT_STARTED:
        if processed != 0 or full:
            raise ApiError(
                "A job that has not started can only split part of its plan. "
                "The source job keeps at least 1.",
                code="split_not_allowed", status_code=409,
                details={"status": state.status, "remaining": remaining,
                         "split_quantity": quantity})
    elif state.status in (JobStatus.SUSPENDED, JobStatus.IN_PROGRESS):
        if processed <= 0:
            raise ApiError(
                "Split a suspended or in-progress job only after it has processed quantity.",
                code="split_not_allowed", status_code=409,
                details={"status": state.status, "processed": processed})
    else:
        raise ApiError("This job cannot be split.", code="split_not_allowed", status_code=409,
                       details={"status": state.status})
    new_plan = planned - quantity
    if new_plan < 1 or new_plan < processed:
        raise ApiError(
            "The planned quantity cannot be below the quantity already processed.",
            code="plan_below_processed", status_code=409,
            details={"processed": processed, "quantity": new_plan})
    return quantity, new_plan


def _split_workstation(job, target_id):
    """Active workstation at the job's site. Omitted means the source workstation."""
    if target_id is None:
        station = job.station
        if station is None:
            raise _invalid("Choose a workstation for the new job.", field="target_workstation_id")
    else:
        station = Station.objects.filter(pk=target_id).first()
        if station is None:
            raise ApiError("Unknown workstation.", code="not_found", status_code=404,
                           details={"field": "target_workstation_id"})
    if not station.is_active:
        raise ApiError("That workstation is not active.", code="workstation_inactive",
                       status_code=400, details={"field": "target_workstation_id"})
    if station.site_id != job.site_id:
        raise ApiError("That workstation is not at this job's site.",
                       code="workstation_not_authorised", status_code=403,
                       details={"field": "target_workstation_id"})
    return station


def _split_job_number(site_id, source_number):
    stem = source_number.strip() or "JOB"
    for number in range(1, 1001):
        suffix = f"-S{number}"
        candidate = f"{stem[:64 - len(suffix)]}{suffix}"
        if not ProductionJob.objects.filter(site_id=site_id, job_number=candidate).exists():
            return candidate
    raise ApiError("Could not allocate a job number.", code="validation_error", status_code=409,
                   details={"field": "job_number"})


def _split_replay(key, fingerprint):
    event = (ProductionEvent.objects.filter(idempotency_key=key)
             .select_related("job").first())
    created = ProductionJob.objects.filter(creation_key=key).first()
    if event is None and created is None:
        return None
    payload = (event.payload or {}) if event is not None else {}
    if (event is None or created is None or event.event_type != "PLAN_REVISED"
            or payload.get("command_fingerprint") != fingerprint
            or created.creation_fingerprint != fingerprint
            or payload.get("split_job_id") != str(created.pk)):
        details = {}
        if event is not None:
            details["event_id"] = str(event.id)
        if created is not None:
            details["job_id"] = str(created.id)
        raise IdempotencyConflict(details=details or None)
    return SplitResult(created=False, source_job=event.job, job=created, events=(event,))


def start_job(*, actor: Actor, idempotency_key: str, job_id, station_id,
              trigger: str = "MANUAL", occurred_at=None, now=None,
              make_up: bool = False) -> CommandResult:
    """Start a job, or resume a suspended job at this workstation.

    When the job is suspended and ``station_id`` is a different workstation, this
    is a transfer: the same job continues, the new session is at the destination,
    and ``JOB_STARTED`` names the workstation it left. Quantity is not copied.
    The destination must be active and at the job's site. The operator is put on
    that workstation's shift when they are not already on it. Closed participation
    at the earlier workstation is not rewritten.
    """
    _require_actor(actor)
    _require_production(actor)
    key = _check_key(idempotency_key)
    job_id, station_id = _uuid(job_id, "job"), _uuid(station_id, "station")
    fingerprint = _request_fingerprint("start", actor, {
        "job_id": str(job_id), "station_id": str(station_id), "trigger": trigger,
        "occurred_at": _client_time(occurred_at),
    })
    replay = _committed_replay(key, fingerprint)
    if replay is not None:
        return replay
    # Keep explicit and injected times unchanged; the server's own timestamp
    # belongs to the serialized start, not to the order requests reached the API.
    fixed_time = (_resolve_time(occurred_at, now)
                  if occurred_at is not None or now is not None else None)
    source = "SCANNER" if trigger == "SCAN" else "OPERATOR_UI"

    def body(station_ids, job_ids):
        from apps.orders.pull_flow import lock_for_job

        order = lock_for_job(job_id)
        if make_up and order is None:
            raise ApiError("Make-up work must use a pull-cell order.",
                           code="pull_queue_required", status_code=409)
        # Inactive destinations are distinguished from unknown ones after the
        # lock, so a transfer can say the workstation is inactive.
        station_rows, job_rows = _prepare(station_ids, job_ids, active=set(),
                                          key=key, fingerprint=fingerprint)
        job = _job(job_id)
        station = Station.objects.filter(pk=station_id).first()
        if station is None:
            raise ApiError("Unknown workstation.", code="not_found", status_code=404,
                           details={"field": "station"})
        if (order is not None and (job.station_id != station_id
                                   or station.production_cell_id != order.production_cell_id)
                or order is None and station.is_pull_step):
            raise ApiError("A pull step cannot be moved or entered from a standalone job.",
                           code="pull_queue_required", status_code=409)
        state_row = next(row for row in job_rows if row.job_id == job_id)
        source_id = _latest_session_station(job_id)
        transferring = source_id is not None and source_id != station.pk
        if transferring and state_row.status != JobStatus.SUSPENDED:
            raise ApiError(
                "Only a suspended job can be transferred to another workstation.",
                code="transfer_not_suspended", status_code=409,
                details={"field": "workstation", "status": state_row.status})
        if not station.is_active:
            if transferring:
                raise ApiError(
                    "That workstation is not active.",
                    code="workstation_inactive", status_code=400,
                    details={"field": "workstation"})
            raise ApiError("Unknown workstation.", code="not_found", status_code=404,
                           details={"field": "station"})
        if station.site_id != job.site_id:
            if transferring:
                raise ApiError(
                    "That workstation is not at this job's site.",
                    code="workstation_not_authorised", status_code=403,
                    details={"field": "workstation"})
            raise ApiError("The job and the workstation are not at the same site.",
                           code="site_mismatch", status_code=409)
        state = engine_state(job_rows, station_rows)
        # Lock widening or a retry may find another start already committed.
        at, late = fixed_time if fixed_time is not None else _resolve_time(None, None)
        session_id = uuid.uuid4()
        transferred_from = str(source_id) if transferring else None
        events = engine.decide(state, engine.Start(
            str(job_id), str(station_id), str(session_id), at, trigger,
            transferred_from, make_up=make_up), production_limits())
        stored = _persist(events, key=key, fingerprint=fingerprint, late=late, actor=actor,
                          source=source, job_rows=job_rows, station_rows=station_rows,
                          client_occurred_at=_client_time(occurred_at))
        if transferring:
            _ensure_target_shift(actor, station, job, at)
        return _result(stored, created=True)

    return _run(body, {station_id}, {job_id})


def pause_job(*, actor: Actor, idempotency_key: str, session_id, occurred_at=None,
              now=None) -> CommandResult:
    return _session_command(
        "pause", actor, idempotency_key, session_id, occurred_at, now,
        lambda session, at: engine.Pause(str(session.pk), str(uuid.uuid4()), at))


def resume_job(*, actor: Actor, idempotency_key: str, session_id, workstation_id=None,
               occurred_at=None, now=None) -> CommandResult:
    """Resume a paused session. A different workstation is not a transfer.

    A suspended job moves by ``start`` at the destination. Resume keeps the
    session at the workstation that opened it. Omitting ``workstation_id`` keeps
    the fingerprint used by existing retries.
    """
    if workstation_id in (None, ""):
        return _session_command(
            "resume", actor, idempotency_key, session_id, occurred_at, now,
            lambda session, at: engine.Resume(str(session.pk), at))
    _require_actor(actor)
    _require_production(actor)
    key = _check_key(idempotency_key)
    session_id = _uuid(session_id, "session")
    station_id = _uuid(workstation_id, "workstation")
    fingerprint = _request_fingerprint("resume", actor, {
        "session_id": str(session_id), "workstation_id": str(station_id),
        "occurred_at": _client_time(occurred_at),
    })
    replay = _committed_replay(key, fingerprint)
    if replay is not None:
        return replay
    at, late = _resolve_time(occurred_at, now)

    def build(session, moment):
        if session.station_id != station_id:
            status = session.job.state.status
            raise ApiError(
                "Only a suspended job can be transferred to another workstation. "
                "Resume continues this session where it is.",
                code="transfer_not_suspended", status_code=409,
                details={"field": "workstation", "status": status})
        return engine.Resume(str(session.pk), moment)

    return _run_session(key, fingerprint, session_id, at, late, actor, build,
                        client_occurred_at=_client_time(occurred_at))


def suspend_job(*, actor: Actor, idempotency_key: str, session_id, reason_id=None,
                reason_text=None, occurred_at=None, now=None) -> CommandResult:
    """End the session and keep the job open. The reason is stored on that event.

    It is not a pause classification and it is not a planned stop. Job switching
    does not call this: a switch still records ``reason`` ``SWITCH`` with no
    suspend reason.
    """
    _require_actor(actor)
    _require_production(actor)
    key = _check_key(idempotency_key)
    session_id = _uuid(session_id, "session")
    reason, reason_note = _resolve_suspend_reason(
        actor, reason_id, reason_text, session_id=session_id)
    fingerprint = _request_fingerprint("suspend", actor, {
        "session_id": str(session_id), "reason_id": str(reason.pk),
        "reason_note": reason_note or "",
        "occurred_at": _client_time(occurred_at),
    })
    replay = _committed_replay(key, fingerprint)
    if replay is not None:
        return replay
    at, late = _resolve_time(occurred_at, now)

    def build(session, moment):
        if reason.site_id != session.job.site_id:
            raise ApiError("The reason is not at this job's site.", code="site_mismatch",
                           status_code=409, details={"field": "reason"})
        return engine.Suspend(str(session.pk), moment, str(reason.pk), reason_note)

    return _run_session(key, fingerprint, session_id, at, late, actor, build,
                        client_occurred_at=_client_time(occurred_at))


def _resolve_suspend_reason(actor: Actor, reason_id, reason_text, *, session_id=None):
    site = None
    if session_id is not None:
        session = (
            ProductionSession.objects.select_related("job__site")
            .filter(pk=session_id)
            .first()
        )
        if session is not None:
            site = session.job.site
    if site is None:
        site = Site.objects.order_by("pk").first()
    if site is None:
        raise ApiError("No site is configured.", code="not_found", status_code=404)
    ensure_suspend_reasons(site)
    text = (reason_text or "").strip()
    if reason_id in (None, ""):
        if not text:
            raise _invalid("A reason is required to suspend the job.", field="reason")
        return other_suspend_reason(site), text
    reason = _suspend_reason(actor, reason_id)
    if text and reason.code == "S-OTH":
        return reason, text
    if text:
        raise _invalid("reason_text is only used with the Other suspend reason.",
                       field="reason_text")
    return reason, None


def _suspend_reason(actor: Actor, reason_id):
    if reason_id in (None, ""):
        raise _invalid("A reason is required to suspend the job.", field="reason")
    reason = ReasonCode.objects.filter(pk=_uuid(reason_id, "reason"), is_active=True).first()
    if reason is None:
        raise ApiError("Unknown reason.", code="not_found", status_code=404,
                       details={"field": "reason"})
    if reason.kind != ReasonCode.Kind.SUSPEND:
        raise ApiError("That is not a suspend reason.", code="reason_not_permitted",
                       status_code=403, details={"field": "reason"})
    if reason.is_planned_stop or reason.classification:
        raise ApiError("A suspend reason cannot classify time.", code="reason_not_permitted",
                       status_code=403, details={"field": "reason"})
    operator_only = (actor.has_role("operator")
                     and not actor.has_role("supervisor", "administrator"))
    if operator_only and not reason.operator_selectable:
        raise ApiError("That suspend reason is not available to operators.",
                       code="reason_not_permitted", status_code=403, details={"field": "reason"})
    return reason


def set_pause_reason(*, actor: Actor, idempotency_key: str, session_id, pause_event_id,
                     reason_id, occurred_at=None, now=None) -> CommandResult:
    """The classification comes from the reason code.

    Unplanned reasons are stored as operator-recorded and count in Availability.
    Planned reasons stay unverified until a calendar confirms them.
    """
    _require_actor(actor)
    _require_production(actor)
    key = _check_key(idempotency_key)
    session_id = _uuid(session_id, "session")
    pause_event_id = _uuid(pause_event_id, "pause_event")
    reason = ReasonCode.objects.filter(pk=_uuid(reason_id, "reason"), is_active=True).first()
    if reason is None:
        raise ApiError("Unknown reason.", code="not_found", status_code=404,
                       details={"field": "reason"})
    if reason.kind != ReasonCode.Kind.PAUSE:
        raise ApiError("That is not a pause reason.", code="reason_not_permitted",
                       status_code=403, details={"field": "reason"})
    operator_only = (actor.has_role("operator")
                     and not actor.has_role("supervisor", "administrator"))
    if operator_only and not reason.operator_selectable:
        raise ApiError("That pause reason is not available to operators.",
                       code="reason_not_permitted", status_code=403, details={"field": "reason"})
    pause_row = PauseInterval.objects.filter(
        pause_event_id=pause_event_id, session_id=session_id,
    ).only("reason_id").first()
    if pause_row is None:
        raise ApiError("No such pause in this session.", code="not_found", status_code=404,
                       details={"field": "pause_event"})
    fingerprint = _request_fingerprint("set_pause_reason", actor, {
        "session_id": str(session_id), "pause_event_id": str(pause_event_id),
        "reason_id": str(reason.pk), "occurred_at": _client_time(occurred_at),
    })
    replay = _committed_replay(key, fingerprint)
    if replay is not None:
        return replay
    replace_existing = False
    if pause_row.reason_id is not None:
        if operator_only:
            raise ApiError("A reason has already been set for this pause.",
                           code="reason_already_set", status_code=403,
                           details={"field": "reason"})
        replace_existing = True
    at, late = _resolve_time(occurred_at, now)
    classification = engine.PauseClassification(reason.classification)

    def build(session, moment):
        if reason.site_id != session.job.site_id:
            raise ApiError("The reason is not at this job's site.", code="site_mismatch",
                           status_code=409, details={"field": "reason"})
        return engine.SetPauseReason(
            str(session.pk), str(pause_event_id), str(reason.pk),
            classification, moment,
            replace_existing=replace_existing,
        )

    return _run_session(key, fingerprint, session_id, at, late, actor, build,
                        client_occurred_at=_client_time(occurred_at))


def record_quantity(*, actor: Actor, idempotency_key: str, session_id, method, value,
                    context: str = "DURING_JOB", confirm_over_production: bool = False,
                    occurred_at=None, now=None) -> CommandResult:
    _require_actor(actor)
    _require_production(actor)
    key = _check_key(idempotency_key)
    session_id = _uuid(session_id, "session")
    fingerprint = _request_fingerprint("record_quantity", actor, {
        "session_id": str(session_id), "method": method, "value": value, "context": context,
        "confirm_over_production": confirm_over_production,
        "occurred_at": _client_time(occurred_at),
    })
    replay = _committed_replay(key, fingerprint)
    if replay is not None:
        return replay
    at, late = _resolve_time(occurred_at, now)

    def build(session, moment):
        return engine.RecordQuantity(
            str(session.pk), engine.QuantityEntry(method, value), moment,
            context=context, confirm_over_production=confirm_over_production)

    return _run_session(key, fingerprint, session_id, at, late, actor, build,
                        client_occurred_at=_client_time(occurred_at))


def complete_job(*, actor: Actor, idempotency_key: str, session_id, final_quantity=None,
                 short_close_reason: str = "", confirm_over_production: bool = False,
                 occurred_at=None, now=None) -> CommandResult:
    """Complete a job or end the current block of downstream pull work.

    Short closure normally needs a reason and above plan needs confirmation.
    Neither changes the planned quantity.
    """
    _require_actor(actor)
    _require_production(actor)
    key = _check_key(idempotency_key)
    session_id = _uuid(session_id, "session")
    entry = None
    if final_quantity is not None:
        method, value = final_quantity
        entry = {"method": method, "value": value}
    fingerprint = _request_fingerprint("complete", actor, {
        "session_id": str(session_id), "final_quantity": entry,
        "short_close_reason": short_close_reason,
        "confirm_over_production": confirm_over_production,
        "occurred_at": _client_time(occurred_at),
    })
    replay = _committed_replay(key, fingerprint)
    if replay is not None:
        return replay
    at, late = _resolve_time(occurred_at, now)

    def build(session, moment):
        quantity = None
        if entry is not None:
            quantity = engine.QuantityEntry(entry["method"], entry["value"])
        return engine.Complete(str(session.pk), moment, final_quantity=quantity,
                               confirm_over_production=confirm_over_production,
                               short_close_reason=short_close_reason)

    return _run_session(key, fingerprint, session_id, at, late, actor, build,
                        client_occurred_at=_client_time(occurred_at))


# --- transaction -------------------------------------------------------------


def _session_command(name, actor, idempotency_key, session_id, occurred_at, now, build):
    _require_actor(actor)
    _require_production(actor)
    key = _check_key(idempotency_key)
    session_id = _uuid(session_id, "session")
    fingerprint = _request_fingerprint(name, actor, {
        "session_id": str(session_id), "occurred_at": _client_time(occurred_at),
    })
    replay = _committed_replay(key, fingerprint)
    if replay is not None:
        return replay
    at, late = _resolve_time(occurred_at, now)
    return _run_session(key, fingerprint, session_id, at, late, actor, build,
                        client_occurred_at=_client_time(occurred_at))


def _run_session(key, fingerprint, session_id, at, late, actor, build, *, client_occurred_at):
    # The session row is a projection. An upgraded database can have the events and
    # not the row; the rebuild inside the transaction creates it. The lock targets
    # come from the row when it exists, and from the events when it does not.
    session = ProductionSession.objects.filter(pk=session_id).first()
    event = (ProductionEvent.objects.filter(session_id=session_id).order_by("sequence").first())
    if session is None and event is None:
        raise ApiError("Unknown session.", code="not_found", status_code=404,
                       details={"field": "session"})
    station_id = session.station_id if session is not None else event.station_id
    job_id = session.job_id if session is not None else event.job_id

    def body(station_ids, job_ids):
        from apps.orders.pull_flow import final_upstream_quantity, lock_for_job, validate_production

        order = lock_for_job(job_id)
        station_rows, job_rows = _prepare(station_ids, job_ids, active=set(),
                                          key=key, fingerprint=fingerprint)
        current = ProductionSession.objects.select_related("job").filter(pk=session_id).first()
        if current is None:
            raise ApiError("Unknown session.", code="not_found", status_code=404,
                           details={"field": "session"})
        state = engine_state(job_rows, station_rows, extra_session_id=current.pk)
        command = build(current, at)
        if order is not None and current.job.step_sequence > 1 and isinstance(
                command, engine.Complete):
            command = replace(command, downstream_pull=True,
                              final_upstream_quantity=final_upstream_quantity(order, current.job))
        events = engine.decide(state, command, production_limits())
        validate_production(order, current.job, events)
        stored = _persist(events, key=key, fingerprint=fingerprint, late=late, actor=actor,
                          source="OPERATOR_UI", job_rows=job_rows, station_rows=station_rows,
                          client_occurred_at=client_occurred_at)
        return _result(stored, created=True)

    return _run(body, {station_id}, {job_id})


def _run(body, station_ids, job_ids):
    """Run ``body`` in a fresh transaction, widening locks or retrying conflicts.

    A deadlock or lock-timeout retry uses the same station and job sets and the
    same idempotency key closed over by ``body``. The previous transaction has
    already rolled back, so the retry cannot insert a second copy of an event
    the first attempt stored.
    """
    global lock_conflict_retries
    stations, jobs = set(station_ids), set(job_ids)
    widen = 0
    locks = 0
    while widen < WIDEN_ATTEMPTS:
        try:
            with transaction.atomic():
                return body(stations, jobs)
        except NeedWiderLock as need:
            widen += 1
            stations |= need.stations
            jobs |= need.jobs
        except OperationalError as exc:
            code = _lock_conflict(exc)
            if code is None:
                raise
            locks += 1
            lock_conflict_retries += 1
            if locks >= LOCK_ATTEMPTS:
                raise _lock_exhausted(code) from exc
            delay = LOCK_BACKOFF_SECONDS * (2 ** (locks - 1))
            logger.warning(
                "Production command hit %s; retrying the same request (%s/%s)",
                code, locks, LOCK_ATTEMPTS)
            if delay:
                time.sleep(delay)
        except _Replay as replay:
            return _committed_replay(replay.event.idempotency_key, replay.fingerprint)
        except ProjectionInconsistent as exc:
            logger.error(
                "Production history cannot be rebuilt: %s (job=%s station=%s expected=%s found=%s)",
                exc, exc.job, exc.station, exc.expected, exc.found)
            raise ApiError(str(exc), code="projection_inconsistent", status_code=500) from exc
        except engine.Rejected as exc:
            raise _from_engine(exc) from exc
    raise _fault("Could not lock every row this command needs.")


def _lock_conflict(exc: BaseException) -> str | None:
    """Return ``40P01`` or ``55P03`` from ``exc``'s cause chain, or ``None``."""
    cause: BaseException | None = exc
    seen = 0
    while cause is not None and seen < 6:
        code = getattr(cause, "pgcode", None) or getattr(cause, "sqlstate", None)
        if code in {"40P01", "55P03"}:
            return code
        cause = cause.__cause__
        seen += 1
    return None


def _lock_exhausted(code: str) -> ApiError:
    if code == "40P01":
        return ApiError(
            "This command conflicted with another update and did not complete. Try it again.",
            code="deadlock", status_code=503)
    return ApiError(
        "This command waited too long for another update and did not complete. Try it again.",
        code="lock_timeout", status_code=503)


def _prepare(station_ids, job_ids, *, active, key, fingerprint):
    """Lock, refuse a replay or a bare history, and rebuild a stale projection."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT set_config('lock_timeout', %s, true)", [LOCK_TIMEOUT])
    station_rows = _lock_stations(station_ids, active)
    job_rows = _lock_jobs(job_ids)
    replay = _locked_replay(key, fingerprint)
    if replay is not None:
        raise _Replay(replay, fingerprint)
    covered_stations, covered_jobs = _coverage(station_ids, job_ids, station_rows, job_rows)
    if covered_stations - set(station_ids) or covered_jobs - set(job_ids):
        raise NeedWiderLock(covered_stations, covered_jobs)
    if bare_production_events(job_ids, station_ids).exists():
        raise ProjectionInconsistent(
            "This job or workstation already has production events that cannot be "
            "rebuilt. They are not a job that has never been started.")
    if projection_is_stale(job_ids, station_ids):
        rebuild_locked(job_ids, station_ids)
        if projection_is_stale(job_ids, station_ids):
            raise ProjectionInconsistent(
                "Rebuilding the production events did not produce a current projection.")
    return station_rows, job_rows


def _coverage(station_ids, job_ids, station_rows, job_rows):
    event_jobs, event_stations = involved_ids(job_ids, station_ids)
    stations = set(station_ids) | event_stations
    jobs = set(job_ids) | event_jobs
    for row in station_rows:
        if row.current_session_id:
            session = ProductionSession.objects.get(pk=row.current_session_id)
            stations.add(session.station_id)
            jobs.add(session.job_id)
    for row in job_rows:
        if row.current_session_id:
            session = ProductionSession.objects.get(pk=row.current_session_id)
            stations.add(session.station_id)
            jobs.add(session.job_id)
    return stations, jobs


def _lock_stations(station_ids, active):
    rows = []
    for station_id in sorted(station_ids, key=str):
        station = Station.objects.filter(pk=station_id).first()
        if station is None or (station_id in active and not station.is_active):
            raise ApiError("Unknown workstation.", code="not_found", status_code=404,
                           details={"field": "station"})
        try:
            rows.append(WorkstationState.objects.select_for_update().get(station_id=station_id))
        except WorkstationState.DoesNotExist:
            raise _fault("Workstation state is missing.", station=str(station_id)) from None
    return rows


def _lock_jobs(job_ids):
    """Lock each job row, then its state row.

    ``shoestring_lock_job_plan`` and ``shoestring_copy_job_plan`` hold the job
    row and then update ``JobState``. Locking the state row first deadlocks
    with a plan edit. The job row is held through the event insert, so that
    check cannot miss an insert in another transaction. Workstations are
    already locked, and they stay first.
    """
    ordered = sorted(job_ids, key=str)
    locked = {
        row.pk: row
        for row in ProductionJob.objects.select_for_update().filter(
            pk__in=ordered).order_by("pk")
    }
    rows = []
    for job_id in ordered:
        if job_id not in locked:
            raise ApiError("Unknown job.", code="not_found", status_code=404,
                           details={"field": "job"})
        try:
            rows.append(JobState.objects.select_for_update().get(job_id=job_id))
        except JobState.DoesNotExist:
            raise _fault("Job state is missing. This is not an unknown job.",
                         job=str(job_id)) from None
    return rows


def _persist(events, *, key, fingerprint, late, actor, source, job_rows, station_rows,
             client_occurred_at):
    command_id = uuid.uuid4()
    by_job = {row.job_id: row for row in job_rows}
    by_station = {row.station_id: row for row in station_rows}
    for row in by_job.values():
        row.refresh_from_db(fields=["last_job_sequence"])
    for row in by_station.values():
        row.refresh_from_db(fields=["last_station_sequence"])
    stored = []
    for index, event in enumerate(events, start=1):
        job_row = by_job[uuid.UUID(str(event.job_id))]
        station_row = by_station[uuid.UUID(str(event.station_id))]
        job_row.last_job_sequence += 1
        station_row.last_station_sequence += 1
        job = ProductionJob.objects.get(pk=job_row.job_id)
        payload = dict(event.payload)
        payload["actor_method"] = SESSION_LOGIN
        payload["command_fingerprint"] = fingerprint
        # The client time that went into the fingerprint, or null when the server
        # assigned the clock. Stored with the idempotency key so a retry returns
        # this time and does not stamp a new one. The fingerprint itself is unchanged.
        payload["client_occurred_at"] = client_occurred_at
        if late:
            payload["late_submission"] = True
        fields = {
            "event_type": event.type.value,
            "occurred_at": event.occurred_at,
            "source": source,
            "site_id": job.site_id,
            "station_id": station_row.station_id,
            "recorded_by": actor.user,
            "job": job,
            "product_id": job.product_id,
            "operation_id": job.operation_id,
            "cell_id": job.cell_id,
            "payload": json.loads(json.dumps(payload, default=str)),
            "session_id": uuid.UUID(str(event.session_id)),
            "command_id": command_id,
            "command_index": index,
            "job_sequence": job_row.last_job_sequence,
            "station_sequence": station_row.last_station_sequence,
        }
        if event.quantity is not None:
            fields["quantity"] = event.quantity
            fields["quantity_category"] = "PROCESSED"
        if event.reason_id is not None:
            fields["reason_id"] = uuid.UUID(str(event.reason_id))
        if event.event_id is not None:
            fields["id"] = uuid.UUID(str(event.event_id))
        idempotency_key = key if index == 1 else f"{key}:{index}"
        result = record_event(idempotency_key=idempotency_key, **fields)
        if not result.created:
            raise _Replay(result.event, fingerprint)
        stored.append(result.event)
    return tuple(stored)


def _result(events, *, created: bool) -> CommandResult:
    job = ProductionJob.objects.get(pk=events[-1].job_id)
    session = ProductionSession.objects.filter(pk=events[-1].session_id).first()
    return CommandResult(created=created, job=job, session=session, events=events)


# --- idempotency -------------------------------------------------------------


def _committed_replay(key, fingerprint):
    existing = ProductionEvent.objects.filter(idempotency_key=key).first()
    if existing is None:
        return None
    return _replay_event(existing, fingerprint)


def _locked_replay(key, fingerprint):
    """The parent event, if this key was already accepted. Raises on a conflict."""
    existing = ProductionEvent.objects.filter(idempotency_key=key).first()
    if existing is None:
        return None
    stored = (existing.payload or {}).get("command_fingerprint")
    if stored != fingerprint:
        raise IdempotencyConflict(details={"event_id": str(existing.id)})
    return existing


def _replay_event(existing, fingerprint) -> CommandResult:
    stored = (existing.payload or {}).get("command_fingerprint")
    if stored != fingerprint:
        raise IdempotencyConflict(details={"event_id": str(existing.id)})
    if existing.command_id is None:
        events = (existing,)
    else:
        events = tuple(ProductionEvent.objects.filter(command_id=existing.command_id)
                       .order_by("command_index", "sequence"))
    return _result(events, created=False)


def _replay_job(job: ProductionJob, fingerprint: str) -> CommandResult:
    if job.creation_fingerprint != fingerprint:
        raise IdempotencyConflict(details={"job_id": str(job.id)})
    return CommandResult(created=False, job=job, session=None, events=())


def _request_fingerprint(command, actor, fields):
    body = {"command": command, "user_id": str(actor.user.pk), **fields}
    return _fingerprint(body)


def _fingerprint(fields) -> str:
    encoded = json.dumps(fields, sort_keys=True, separators=(",", ":"), default=_canonical)
    return hashlib.sha256(encoded.encode()).hexdigest()


def _canonical(value):
    if isinstance(value, datetime):
        return value.astimezone(UTC).isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    raise TypeError(f"Cannot fingerprint {value!r}")


# --- checks ------------------------------------------------------------------


def _require_actor(actor: Actor) -> None:
    if not isinstance(actor, Actor) or actor.method != SESSION_LOGIN:
        raise _invalid("Only a signed-in user can record production.", field="actor_method")
    user = actor.user
    if not getattr(user, "is_authenticated", False) or not getattr(user, "is_active", False):
        raise ApiError("You are not allowed to record production.", code="permission_denied",
                       status_code=403)


def _require_production(actor: Actor) -> None:
    if not actor.has_role("operator", "supervisor", "administrator"):
        raise ApiError("You are not allowed to record production.", code="permission_denied",
                       status_code=403)


def _require_creator(actor: Actor) -> None:
    if not any(actor.has_role(role) for role in settings.JOB_CREATION_ROLES):
        raise ApiError("You are not allowed to create jobs.", code="permission_denied",
                       status_code=403)


def _check_key(key) -> str:
    if not isinstance(key, str) or not 8 <= len(key) <= 120 or any(c.isspace() for c in key):
        raise ApiError("Idempotency-Key must be 8–120 characters.",
                       code="idempotency_key_required", status_code=400)
    return key


def _resolve_time(occurred_at, now):
    moment = now or timezone.now()
    if moment.tzinfo is None:
        raise _invalid("The server clock must be timezone-aware.", field="occurred_at")
    if occurred_at is None:
        return moment, False
    if not isinstance(occurred_at, datetime) or occurred_at.tzinfo is None:
        raise _invalid("occurred_at must be a timezone-aware time.", field="occurred_at")
    if occurred_at > moment + FUTURE_LIMIT:
        raise _invalid("occurred_at is too far in the future.", field="occurred_at")
    return occurred_at, occurred_at < moment - LATE_LIMIT


def _client_time(occurred_at):
    if occurred_at is None:
        return None
    if not isinstance(occurred_at, datetime) or occurred_at.tzinfo is None:
        raise _invalid("occurred_at must be a timezone-aware time.", field="occurred_at")
    return occurred_at.astimezone(UTC).isoformat()


def _uuid(value, field):
    if isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        raise _invalid(f"{field} must be an id.", field=field) from None


def _master(model, pk, field):
    record = model.objects.filter(pk=pk, is_active=True).first()
    if record is None:
        raise ApiError(f"Unknown {field}.", code="not_found", status_code=404,
                       details={"field": field})
    return record


def _job(job_id):
    job = ProductionJob.objects.filter(pk=job_id).first()
    if job is None:
        raise ApiError("Unknown job.", code="not_found", status_code=404, details={"field": "job"})
    return job


def _named_station(station_id):
    station = Station.objects.filter(pk=station_id, is_active=True).first()
    if station is None:
        raise ApiError("Unknown workstation.", code="not_found", status_code=404,
                       details={"field": "station"})
    return station


def _latest_session_station(job_id):
    """Workstation of the job's latest session, if it has been started."""
    return (ProductionSession.objects.filter(job_id=job_id)
            .order_by("-started_at", "-id")
            .values_list("station_id", flat=True)
            .first())


def _ensure_target_shift(actor, station, job, at):
    """Put the operator on the destination shift and on this job.

    An open interval already at this workstation is joined to the job. An
    operator with no open shift is started on the shift the calendar names,
    then joined. An open shift at another workstation is refused: one open
    shift per operator. Closed intervals are not loaded for update and are
    not rewritten.
    """
    from apps.participation.models import ParticipationInterval
    from apps.participation.services import (
        ParticipationError,
        join_job,
        start_shift,
        suggest_shift,
    )

    open_rows = list(
        ParticipationInterval.objects.select_for_update().filter(
            operator=actor.user, ended_at__isnull=True))
    on_target = [row for row in open_rows if row.workstation_id == station.pk]
    try:
        if on_target:
            join_job(operator=actor.user, job=job, workstation=station, at=at)
            return
        if open_rows:
            raise ApiError(
                "End the shift at the other workstation before transferring this job.",
                code="already_on_shift", status_code=409,
                details={"field": "workstation"})
        suggestion = suggest_shift(workstation=station, at=at)
        shift = suggestion.get("shift")
        if suggestion.get("status") != "ok" or not shift:
            raise ApiError(
                "No shift is scheduled at that workstation, so the job cannot be "
                "transferred there.",
                code="shift_not_open", status_code=409,
                details={"field": "workstation", "status": suggestion.get("status")})
        start_shift(operator=actor.user, workstation=station, shift_id=shift["id"], at=at)
        join_job(operator=actor.user, job=job, workstation=station, at=at)
    except ParticipationError as exc:
        raise ApiError(exc.message, code=exc.code, status_code=exc.status_code,
                       details=exc.details) from exc


def _same_site(job, station):
    if job.site_id != station.site_id:
        raise ApiError("The job and the workstation are not at the same site.",
                       code="site_mismatch", status_code=409)


def _constraint_name(exc: IntegrityError):
    diag = getattr(getattr(exc, "__cause__", None), "diag", None)
    return getattr(diag, "constraint_name", None)


def _invalid(message, **details):
    return ApiError(message, code="validation_error", status_code=400, details=details or None)


def _fault(message, **details):
    logger.error("Production command refused incomplete state: %s", message)
    return ApiError(message, code="engine_state_invalid", status_code=500, details=details or None)


def _from_engine(exc: engine.Rejected) -> ApiError:
    status = _STATUS.get(exc.code, 409)
    if exc.code == "engine_state_invalid":
        logger.error("Production command refused incomplete state: %s", exc.message)
    return ApiError(exc.message, code=exc.code, status_code=status, details=exc.details or None)
