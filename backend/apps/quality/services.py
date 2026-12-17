"""Quality commands.

Same transaction as a production command: lock the workstation, then the job,
then the job state. The event has no production session and no job or station
sequence, so it is not a second production quantity. An identical retry returns
the stored event. A different body for the same key conflicts. A quantity that
does not fit the units already processed is rejected and nothing is stored.

A quality disposition is not a timed interval. The production clock is
unchanged, and this command does not add processed quantity. Identified rework
time is a separate marker (REWORK_TIME_STARTED / REWORK_TIME_ENDED). It does
not change these counts.
"""

from __future__ import annotations

import uuid

from django.utils import timezone

from apps.core.errors import ApiError
from apps.events.maintenance import event_maintenance
from apps.events.models import EventType, ProductionEvent, QuantityCategory
from apps.events.services import IdempotencyConflict, record_event
from apps.jobs.actor import SESSION_LOGIN
from apps.jobs.limits import production_limits
from apps.jobs.models import JobState, JobStatus
from apps.jobs.projector import ProjectionInconsistent
from apps.jobs.services import (
    CommandResult,
    _check_key,
    _client_time,
    _committed_replay,
    _invalid,
    _prepare,
    _Replay,
    _request_fingerprint,
    _require_actor,
    _require_production,
    _resolve_time,
    _result,
    _run,
    _same_site,
    _uuid,
)
from apps.masterdata.models import ReasonCode, Station
from apps.quality.models import JobQuality
from apps.quality.policy import EXPLICIT, GOOD_BY_DEFAULT
from apps.quality.projector import counts_of
from engines.quality import Counts, allocate, allocate_completed_rework

# command, event type, stored category, reason required, reason applies_to, policies
COMMANDS = {
    "first_pass_accepted": ("FIRST_PASS_ACCEPTED", "FIRST_PASS_GOOD", False, "FIRST_PASS_GOOD",
                            frozenset({EXPLICIT})),
    "scrap": ("SCRAP_RECORDED", "FIRST_PASS_SCRAP", True, "FIRST_PASS_SCRAP",
              frozenset({EXPLICIT, GOOD_BY_DEFAULT})),
    "rework_required": ("REWORK_RECORDED", "REWORK_REQUIRED", True, "REWORK_REQUIRED",
                        frozenset({EXPLICIT, GOOD_BY_DEFAULT})),
    "rework_accepted": ("REWORK_RECORDED", "REWORK_ACCEPTED", False, "REWORK_ACCEPTED",
                        frozenset({EXPLICIT, GOOD_BY_DEFAULT})),
    "rework_scrap": ("SCRAP_RECORDED", "REWORK_SCRAP", True, "REWORK_SCRAP",
                     frozenset({EXPLICIT, GOOD_BY_DEFAULT})),
    # One event. The projector moves both rework counters. The reason list is the
    # existing rework-required list, so example reasons do not need a new row.
    "rework_completed": ("REWORK_RECORDED", "REWORK_ACCEPTED", True, "REWORK_REQUIRED",
                         frozenset({GOOD_BY_DEFAULT})),
}
_REASON_KIND = {
    "FIRST_PASS_SCRAP": ReasonCode.Kind.SCRAP,
    "REWORK_SCRAP": ReasonCode.Kind.SCRAP,
    "REWORK_REQUIRED": ReasonCode.Kind.REWORK,
    "REWORK_ACCEPTED": ReasonCode.Kind.REWORK,
    "FIRST_PASS_GOOD": ReasonCode.Kind.REWORK,
}
_NOTES_LIMIT = 500


def record_disposition(*, command: str, actor, idempotency_key: str, job_id, station_id,
                       quantity, reason_id=None, notes: str = "", occurred_at=None,
                       now=None) -> CommandResult:
    if command not in COMMANDS:
        raise _invalid("Unknown quality command.", field="command")
    event_type, category, reason_required, reason_category, policies = COMMANDS[command]
    _require_actor(actor)
    _require_production(actor)
    key = _check_key(idempotency_key)
    job_id = _uuid(job_id, "job")
    station_id = _uuid(station_id, "workstation")
    if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity < 1:
        raise _invalid("Quantity must be a positive whole number.", field="quantity")
    if quantity > production_limits().max_per_entry:
        raise _invalid("Quantity is above the maximum for one entry.", field="quantity")
    if not isinstance(notes, str):
        raise _invalid("Notes must be text.", field="notes")
    if len(notes) > _NOTES_LIMIT:
        raise _invalid("Notes are too long.", field="notes")
    reason = _reason(reason_category, reason_id, reason_required, actor)
    fingerprint = _request_fingerprint(command, actor, {
        "job_id": str(job_id),
        "station_id": str(station_id),
        "quantity": quantity,
        "reason_id": None if reason is None else str(reason.pk),
        "notes": notes,
        "occurred_at": _client_time(occurred_at),
    })
    replay = _committed_replay(key, fingerprint)
    if replay is not None:
        return replay
    at, late = _resolve_time(occurred_at, now)
    client_occurred_at = _client_time(occurred_at)

    def body(station_ids, job_ids):
        from apps.orders.pull_flow import lock_for_job, validate_quality

        order = lock_for_job(job_id)
        _station_rows, job_rows = _prepare(
            station_ids, job_ids, active={station_id}, key=key, fingerprint=fingerprint)
        state = next(row for row in job_rows if row.job_id == job_id)
        station = Station.objects.get(pk=station_id)
        _same_site(state.job, station)
        if order is not None and state.job.station_id != station.pk:
            raise ApiError("Record quality at the step's assigned workstation.",
                           code="pull_queue_required", status_code=409)
        if state.status == JobStatus.COMPLETED:
            raise ApiError(
                "This job is already completed.",
                code="job_completed", status_code=409, details={"field": "job"})
        if reason is not None and reason.site_id != state.job.site_id:
            raise ApiError("The reason is not at this job's site.", code="site_mismatch",
                           status_code=409, details={"field": "reason"})
        policy = state.job.quality_policy
        if policy.code not in policies:
            raise ApiError(
                "That quality command is not part of this job's policy.",
                code="policy_command_not_permitted", status_code=409,
                details={"field": "command", "quality_policy": policy.code})
        _check_available(state, category, quantity, completed_rework=command == "rework_completed")
        event = _store(
            key=key, fingerprint=fingerprint, command=command, event_type=event_type,
            category=category, job=state.job, station_id=station_id, actor=actor,
            quantity=quantity, reason=reason, notes=notes, at=at, late=late,
            client_occurred_at=client_occurred_at, policy=policy)
        validate_quality(order, state.job)
        return _result((event,), created=True)

    return _run(body, {station_id}, {job_id})


def _reason(category, reason_id, required, actor):
    if reason_id in (None, ""):
        if required:
            raise _invalid("A reason is required.", field="reason")
        return None
    reason = ReasonCode.objects.filter(pk=_uuid(reason_id, "reason"), is_active=True).first()
    if reason is None:
        raise ApiError("Unknown reason.", code="not_found", status_code=404,
                       details={"field": "reason"})
    kind = _REASON_KIND[category]
    if reason.kind != kind or category not in (reason.applies_to or []):
        raise ApiError("That reason does not apply to this disposition.",
                       code="reason_not_permitted", status_code=403, details={"field": "reason"})
    operator_only = (actor.has_role("operator")
                     and not actor.has_role("supervisor", "administrator"))
    if operator_only and not reason.operator_selectable:
        raise ApiError("That reason is not available to operators.",
                       code="reason_not_permitted", status_code=403, details={"field": "reason"})
    return reason


def _check_available(state: JobState, category: str, quantity: int, *,
                     completed_rework: bool = False) -> None:
    row = JobQuality.objects.filter(job_id=state.job_id).first()
    if row is None:
        counts = Counts(processed=state.processed_total)
    else:
        if row.processed_total != state.processed_total:
            raise ProjectionInconsistent(
                "Quality processed total does not match the job.",
                job=str(state.job_id), expected=state.processed_total,
                found=row.processed_total)
        counts = counts_of(row)
    if completed_rework:
        allocate_completed_rework(counts, quantity)
    else:
        allocate(counts, category, quantity)


def _store(*, key, fingerprint, command, event_type, category, job, station_id, actor, quantity,
           reason, notes, at, late, client_occurred_at, policy):
    payload = {
        "disposition": category,
        "quality_command": command,
        "notes": notes,
        "actor_method": SESSION_LOGIN,
        "command_fingerprint": fingerprint,
        "client_occurred_at": client_occurred_at,
        "quality_policy": policy.code,
        "quality_definition": policy.version,
    }
    if late:
        payload["late_submission"] = True
    result = record_event(
        idempotency_key=key,
        id=uuid.uuid4(),
        event_type=event_type,
        occurred_at=at,
        source="OPERATOR_UI",
        site_id=job.site_id,
        station_id=station_id,
        recorded_by=actor.user,
        job=job,
        product_id=job.product_id,
        operation_id=job.operation_id,
        cell_id=job.cell_id,
        reason_id=None if reason is None else reason.pk,
        quantity=quantity,
        quantity_category=category,
        payload=payload,
        command_id=uuid.uuid4(),
        command_index=1,
    )
    if not result.created:
        raise _Replay(result.event, fingerprint)
    return result.event


def correct_scrap_reason(*, actor, idempotency_key: str, job_id, event_id, reason_id,
                         now=None) -> dict:
    """Supervisor or administrator: change the reason on one scrap disposition event."""

    _require_actor(actor)
    if not actor.has_role("supervisor", "administrator"):
        raise ApiError("You are not allowed to correct a scrap reason.",
                       code="permission_denied", status_code=403)
    key = _check_key(idempotency_key)
    job_id = _uuid(job_id, "job")
    event_id = _uuid(event_id, "event")
    reason = ReasonCode.objects.filter(pk=_uuid(reason_id, "reason"), is_active=True).first()
    if reason is None:
        raise ApiError("Unknown reason.", code="not_found", status_code=404,
                       details={"field": "reason"})
    target = (
        ProductionEvent.objects.filter(pk=event_id, job_id=job_id).select_related("job").first()
    )
    if target is None:
        raise ApiError("Unknown scrap event.", code="not_found", status_code=404,
                       details={"field": "event"})
    if target.quantity_category not in (QuantityCategory.FIRST_PASS_SCRAP,
                                        QuantityCategory.REWORK_SCRAP):
        raise ApiError("That event is not a scrap disposition.",
                       code="validation_error", status_code=400, details={"field": "event"})
    if reason.kind != ReasonCode.Kind.SCRAP or target.quantity_category not in (reason.applies_to
                                                                                or []):
        raise ApiError("That reason does not apply to this disposition.",
                       code="reason_not_permitted", status_code=403, details={"field": "reason"})
    if target.reason_id == reason.pk:
        return {
            "event_id": str(target.id),
            "reason": str(reason.pk),
            "corrected": False,
        }
    fingerprint = _request_fingerprint("correct_scrap_reason", actor, {
        "job_id": str(job_id),
        "event_id": str(event_id),
        "reason_id": str(reason.pk),
    })
    existing = ProductionEvent.objects.filter(idempotency_key=key).first()
    if existing is not None:
        stored = (existing.payload or {}).get("command_fingerprint")
        if stored != fingerprint:
            raise IdempotencyConflict(details={"event_id": str(existing.id)})
        target.refresh_from_db()
        return {
            "event_id": str(target.id),
            "reason": str(target.reason_id) if target.reason_id else None,
            "corrected": True,
            "audit_event": str(existing.pk),
            "previous_reason_id": (existing.payload or {}).get("previous_reason_id"),
        }
    at = now if now is not None else timezone.now()
    previous = str(target.reason_id) if target.reason_id else None
    audit_payload = {
        "correction_kind": "scrap_reason",
        "target_event_id": str(target.id),
        "previous_reason_id": previous,
        "new_reason_id": str(reason.pk),
        "quantity_category": target.quantity_category,
        "command_fingerprint": fingerprint,
    }
    audit = record_event(
        idempotency_key=key,
        id=uuid.uuid4(),
        event_type=EventType.EVENT_CORRECTED,
        occurred_at=at,
        source="OPERATOR_UI",
        site_id=target.job.site_id,
        station_id=target.station_id,
        recorded_by=actor.user,
        job=target.job,
        product_id=target.product_id,
        operation_id=target.operation_id,
        cell_id=target.cell_id,
        supersedes=target,
        payload=audit_payload,
        command_id=uuid.uuid4(),
        command_index=1,
    )
    with event_maintenance():
        ProductionEvent.objects.filter(pk=target.pk).update(reason_id=reason.pk)
    return {
        "event_id": str(target.id),
        "reason": str(reason.pk),
        "corrected": True,
        "audit_event": str(audit.event.pk),
        "previous_reason_id": previous,
    }
