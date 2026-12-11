"""Rework-time markers, flag review, and manual standard approval.

A rework marker stores a time interval. It does not add processed quantity and
it does not change quality counts. Approving a proposal inserts the next
version. It does not change an earlier version and it does not resolve a
standard onto a job.
"""

from __future__ import annotations

import uuid

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.core.errors import ApiError
from apps.events.services import record_event
from apps.jobs.actor import SESSION_LOGIN
from apps.jobs.models import ProductionSession, SessionState
from apps.jobs.services import (
    _check_key,
    _client_time,
    _invalid,
    _prepare,
    _Replay,
    _request_fingerprint,
    _require_actor,
    _require_production,
    _resolve_time,
    _result,
    _run,
    _uuid,
)
from apps.standards.capture import _ensure_proposal, observation_is_valid, rolling_for, valid_count
from apps.standards.models import (
    CycleTimeObservation,
    ObservationReview,
    ProposedStandard,
    ReworkInterval,
    StandardVersion,
)
from engines.learning import EXCLUSION_FLAGS


def start_rework_time(*, actor, idempotency_key: str, session_id, occurred_at=None, now=None):
    _require_actor(actor)
    _require_production(actor)
    key = _check_key(idempotency_key)
    session_id = _uuid(session_id, "session")
    fingerprint = _request_fingerprint("rework_time_start", actor, {
        "session_id": str(session_id),
        "occurred_at": _client_time(occurred_at),
    })
    at, late = _resolve_time(occurred_at, now)
    session = ProductionSession.objects.filter(pk=session_id).first()
    if session is None:
        raise ApiError("Unknown session.", code="not_found", status_code=404,
                       details={"field": "session"})

    def body(station_ids, job_ids):
        _prepare(station_ids, job_ids, active=set(), key=key, fingerprint=fingerprint)
        current = ProductionSession.objects.select_related("job").filter(pk=session_id).first()
        if current is None:
            raise ApiError("Unknown session.", code="not_found", status_code=404,
                           details={"field": "session"})
        if current.state != SessionState.ACTIVE:
            raise ApiError(
                "Rework time can be started while the job is running.",
                code="invalid_state", status_code=409, details={"field": "session"})
        if at < current.started_at:
            raise _invalid("The start is before this session.", field="occurred_at")
        if ReworkInterval.objects.filter(session_id=current.id, ended_at__isnull=True).exists():
            raise ApiError("Rework time is already open on this session.",
                           code="rework_time_open", status_code=409)
        if _closed_overlap(current.id, at, at):
            raise ApiError("That time is already marked as rework.",
                           code="rework_time_overlap", status_code=409)
        event = _store(
            key=key, fingerprint=fingerprint, event_type="REWORK_TIME_STARTED",
            job=current.job, station_id=current.station_id, actor=actor, at=at, late=late,
            client_occurred_at=_client_time(occurred_at),
            payload_extra={"session_id": str(current.id)})
        return _result((event,), created=True)

    return _run(body, {session.station_id}, {session.job_id})


def end_rework_time(*, actor, idempotency_key: str, session_id, occurred_at=None, now=None):
    _require_actor(actor)
    _require_production(actor)
    key = _check_key(idempotency_key)
    session_id = _uuid(session_id, "session")
    fingerprint = _request_fingerprint("rework_time_end", actor, {
        "session_id": str(session_id),
        "occurred_at": _client_time(occurred_at),
    })
    at, late = _resolve_time(occurred_at, now)
    session = ProductionSession.objects.filter(pk=session_id).first()
    if session is None:
        raise ApiError("Unknown session.", code="not_found", status_code=404,
                       details={"field": "session"})

    def body(station_ids, job_ids):
        _prepare(station_ids, job_ids, active=set(), key=key, fingerprint=fingerprint)
        current = ProductionSession.objects.select_related("job").filter(pk=session_id).first()
        if current is None:
            raise ApiError("Unknown session.", code="not_found", status_code=404,
                           details={"field": "session"})
        open_row = ReworkInterval.objects.filter(
            session_id=current.id, ended_at__isnull=True).first()
        if open_row is None:
            raise ApiError("There is no open rework time on this session.",
                           code="rework_time_not_open", status_code=409)
        if at <= open_row.started_at:
            raise _invalid("The end is not after the start.", field="occurred_at")
        if current.ended_at is not None and at > current.ended_at:
            raise _invalid("The end is after this session.", field="occurred_at")
        if _closed_overlap(current.id, open_row.started_at, at):
            raise ApiError("That time is already marked as rework.",
                           code="rework_time_overlap", status_code=409)
        event = _store(
            key=key, fingerprint=fingerprint, event_type="REWORK_TIME_ENDED",
            job=current.job, station_id=current.station_id, actor=actor, at=at, late=late,
            client_occurred_at=_client_time(occurred_at),
            payload_extra={
                "session_id": str(current.id),
                "start_event_id": str(open_row.start_event_id),
            })
        return _result((event,), created=True)

    return _run(body, {session.station_id}, {session.job_id})


def review_observation(*, actor, idempotency_key: str, observation_id, flag: str,
                       decision: str, reason: str = ""):
    _require_actor(actor)
    if not actor.has_role("supervisor", "administrator"):
        raise ApiError("A supervisor reviews observation flags.",
                       code="permission_denied", status_code=403)
    key = _check_key(idempotency_key)
    observation_id = _uuid(observation_id, "observation")
    if decision not in {ObservationReview.Decision.ACCEPTED, ObservationReview.Decision.REJECTED}:
        raise _invalid("decision must be ACCEPTED or REJECTED.", field="decision")
    if not isinstance(flag, str) or not flag:
        raise _invalid("flag is required.", field="flag")
    if not isinstance(reason, str) or len(reason) > 200:
        raise _invalid("reason must be text of at most 200 characters.", field="reason")
    existing = ObservationReview.objects.filter(approval_key=key).first()
    if existing is not None:
        if existing.observation_id != observation_id or existing.flag != flag:
            raise ApiError("This idempotency key was already used for a different command.",
                           code="idempotency_conflict", status_code=409)
        return existing, False
    row = CycleTimeObservation.objects.filter(pk=observation_id).first()
    if row is None:
        raise ApiError("Unknown observation.", code="not_found", status_code=404,
                       details={"field": "observation"})
    if flag not in (row.flags or []):
        raise _invalid("That flag is not on this observation.", field="flag")
    prior = ObservationReview.objects.filter(observation_id=row.id, flag=flag).first()
    if prior is not None:
        raise ApiError("That flag already has a review. The observation is still stored.",
                       code="already_reviewed", status_code=409)
    review = ObservationReview.objects.create(
        observation_id=row.id, flag=flag, decision=decision, reviewer=actor.user,
        reason=reason.strip(), approval_key=key)
    if decision == ObservationReview.Decision.ACCEPTED and flag in EXCLUSION_FLAGS:
        _ensure_proposal(row)
    return review, True


def approve_proposal(*, actor, idempotency_key: str, proposal_id):
    """Insert the next version from the current rolling value. The previous version stays."""
    _require_actor(actor)
    if not actor.has_role("supervisor", "administrator"):
        raise ApiError("A supervisor approves a standard.",
                       code="permission_denied", status_code=403)
    if settings.LEARNING_APPROVAL_POLICY != "MANUAL":
        raise ApiError(
            "Only manual approval is enabled.", code="permission_denied", status_code=403)
    key = _check_key(idempotency_key)
    proposal_id = _uuid(proposal_id, "proposal")
    with transaction.atomic():
        existing = StandardVersion.objects.filter(approval_key=key).first()
        if existing is not None:
            if existing.proposal_id != proposal_id:
                raise ApiError("This idempotency key was already used for a different command.",
                               code="idempotency_conflict", status_code=409)
            return existing, False
        proposal = (ProposedStandard.objects.select_for_update()
                    .filter(pk=proposal_id).first())
        if proposal is None:
            raise ApiError("Unknown proposal.", code="not_found", status_code=404,
                           details={"field": "proposal"})
        if proposal.status != ProposedStandard.Status.PROPOSED:
            raise ApiError("This proposal is not waiting for approval.",
                           code="invalid_state", status_code=409)
        count = valid_count(
            proposal.product_id, proposal.operation_id, proposal.cell_id,
            proposal.staffing_arrangement)
        if count < settings.LEARNING_MIN_OBSERVATIONS:
            raise ApiError("There are not enough valid observations to approve.",
                           code="not_ready", status_code=409)
        rolling = rolling_for(
            proposal.product_id, proposal.operation_id, proposal.cell_id,
            proposal.staffing_arrangement)
        if rolling is None:
            raise ApiError("There is no rolling value to approve.",
                           code="not_ready", status_code=409)
        previous = (StandardVersion.objects.filter(
            product_id=proposal.product_id, operation_id=proposal.operation_id,
            cell_id=proposal.cell_id, staffing_arrangement=proposal.staffing_arrangement,
        ).order_by("-version_number").first())
        version_number = 1 if previous is None else previous.version_number + 1
        now = timezone.now()
        sample = _sample_ids(proposal)
        version = StandardVersion.objects.create(
            product_id=proposal.product_id,
            operation_id=proposal.operation_id,
            cell_id=proposal.cell_id,
            staffing_arrangement=proposal.staffing_arrangement,
            version_number=version_number,
            cycle_milliseconds=rolling,
            effective_from=now,
            approved_by=actor.user,
            approved_at=now,
            policy="MANUAL",
            observation_ids=sample,
            proposal=proposal,
            approval_key=key,
        )
        proposal.status = ProposedStandard.Status.SUPERSEDED
        proposal.save(update_fields=["status"])
    return version, True


def _sample_ids(proposal) -> list[str]:
    rows = CycleTimeObservation.objects.filter(
        product_id=proposal.product_id, operation_id=proposal.operation_id,
        cell_id=proposal.cell_id, staffing_arrangement=proposal.staffing_arrangement,
    ).order_by("occurred_at", "slice_index")
    valid = [row for row in rows if observation_is_valid(row)]
    chosen = valid[-settings.LEARNING_ROLLING_SAMPLE_SIZE:]
    return [str(row.id) for row in chosen]


def _closed_overlap(session_id, start, end) -> bool:
    for row in ReworkInterval.objects.filter(session_id=session_id, ended_at__isnull=False):
        if start < row.ended_at and end > row.started_at:
            return True
    return False


def _store(*, key, fingerprint, event_type, job, station_id, actor, at, late,
           client_occurred_at, payload_extra):
    payload = {
        "actor_method": SESSION_LOGIN,
        "command_fingerprint": fingerprint,
        "client_occurred_at": client_occurred_at,
        "marker": "rework_time",
        **payload_extra,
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
        payload=payload,
        command_id=uuid.uuid4(),
        command_index=1,
    )
    if not result.created:
        raise _Replay(result.event, fingerprint)
    return result.event
