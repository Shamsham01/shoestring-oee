"""Activate a proposed standard into an immutable version.

The first standard for a scope can be activated automatically once the minimum
number of valid observations is reached. Later recalibration proposals stay on
the manual supervisor path.
"""

from __future__ import annotations

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.events.models import EventType, ProductionEvent, QuantityCategory
from apps.jobs.models import JobState, JobStatus, ProductionSession
from apps.masterdata.models import Product
from apps.standards.models import (
    CycleTimeObservation,
    ProposedStandard,
    StandardVersion,
)
from apps.standards.validity import rolling_for, valid_count, valid_rows
from engines.learning import STAFFED

AUTO_APPROVAL_KEY_PREFIX = "auto-activate:"

_OPEN_JOB_STATUSES = (
    JobStatus.NOT_STARTED,
    JobStatus.IN_PROGRESS,
    JobStatus.SUSPENDED,
)


def system_user():
    User = get_user_model()
    user, created = User.objects.get_or_create(
        username="system-target-learning",
        defaults={"is_active": False},
    )
    if created:
        user.set_unusable_password()
        user.save(update_fields=["password"])
    return user


def auto_approval_key(proposal_id) -> str:
    return f"{AUTO_APPROVAL_KEY_PREFIX}{proposal_id}"


def sample_ids(proposal) -> list[str]:
    valid = valid_rows(proposal.product_id, proposal.operation_id, proposal.cell_id,
                       proposal.station_id)
    chosen = valid[-settings.LEARNING_ROLLING_SAMPLE_SIZE:]
    return [str(row.id) for row in chosen]


def initial_auto_effective_from(
        *,
        product_id,
        operation_id,
        station_id=None,
        observation_ids: list[str],
        now,
):
    """Earliest timestamp that v1 AUTO must cover so mid-job outputs resolve a standard."""
    earliest = None
    if observation_ids:
        obs_at = (
            CycleTimeObservation.objects.filter(id__in=observation_ids)
            .order_by("occurred_at")
            .values_list("occurred_at", flat=True)
            .first()
        )
        if obs_at is not None:
            earliest = obs_at
    open_jobs = JobState.objects.filter(
        status__in=_OPEN_JOB_STATUSES,
        job__product_id=product_id,
        job__operation_id=operation_id,
    )
    open_sessions = ProductionSession.objects.filter(job_id__in=open_jobs.values("job_id"))
    if station_id is not None:
        open_sessions = open_sessions.filter(station_id=station_id)
    job_ids = open_jobs.values("job_id") if station_id is None else open_sessions.values("job_id")
    if job_ids:
        event_at = (
            ProductionEvent.objects.filter(
                job_id__in=job_ids,
                event_type=EventType.QUANTITY_RECORDED,
                quantity_category=QuantityCategory.PROCESSED,
            )
            .filter(**({"station_id": station_id} if station_id else {}))
            .order_by("occurred_at")
            .values_list("occurred_at", flat=True)
            .first()
        )
        if event_at is not None:
            earliest = event_at if earliest is None else min(earliest, event_at)
        session_at = (
            open_sessions
            .order_by("started_at")
            .values_list("started_at", flat=True)
            .first()
        )
        if session_at is not None:
            earliest = session_at if earliest is None else min(earliest, session_at)
    if earliest is None:
        return now
    return min(now, earliest)


def activate_proposal(*, proposal_id, approved_by, policy: str, approval_key: str,
                      initial_only: bool = False) -> tuple[StandardVersion | None, bool]:
    """Create the next standard version from a proposed row.

    ``initial_only`` limits automatic activation to the first version for a scope.
    Returns ``(None, False)`` when activation is not applicable.
    """
    with transaction.atomic():
        existing = StandardVersion.objects.filter(approval_key=approval_key).first()
        if existing is not None:
            return existing, False
        product_id = ProposedStandard.objects.filter(pk=proposal_id).values_list(
            "product_id", flat=True).first()
        if product_id is None:
            return None, False
        # Capture and manual approval share this lock, even for old proposal labels.
        Product.objects.select_for_update(no_key=True).get(pk=product_id)
        existing = StandardVersion.objects.filter(approval_key=approval_key).first()
        if existing is not None:
            return existing, False
        proposal = ProposedStandard.objects.filter(pk=proposal_id).first()
        if proposal is None:
            return None, False
        if proposal.status != ProposedStandard.Status.PROPOSED:
            linked = StandardVersion.objects.filter(proposal_id=proposal.id).first()
            if linked is not None:
                return linked, False
            return None, False
        scope = dict(product_id=product_id, operation_id=proposal.operation_id,
                     cell_id=proposal.cell_id, station_id=proposal.station_id)
        previous = StandardVersion.objects.filter(**scope).order_by("-version_number").first()
        if initial_only and previous is not None:
            return None, False
        count = valid_count(**scope)
        if count < settings.LEARNING_MIN_OBSERVATIONS:
            return None, False
        rolling = rolling_for(**scope)
        if rolling is None:
            return None, False
        version_number = 1 if previous is None else previous.version_number + 1
        now = timezone.now()
        observations = sample_ids(proposal)
        if version_number == 1 and policy == "AUTO":
            effective_from = initial_auto_effective_from(
                product_id=proposal.product_id,
                operation_id=proposal.operation_id,
                station_id=proposal.station_id,
                observation_ids=observations,
                now=now,
            )
        else:
            effective_from = now
        try:
            with transaction.atomic():
                version = StandardVersion.objects.create(
                    product_id=proposal.product_id,
                    operation_id=proposal.operation_id,
                    cell_id=proposal.cell_id,
                    station_id=proposal.station_id,
                    staffing_arrangement=STAFFED,
                    version_number=version_number,
                    cycle_milliseconds=rolling,
                    effective_from=effective_from,
                    approved_by=approved_by,
                    approved_at=now,
                    policy=policy,
                    observation_ids=observations,
                    proposal=proposal,
                    approval_key=approval_key,
                )
        except IntegrityError:
            raced = StandardVersion.objects.filter(
                product_id=proposal.product_id, operation_id=proposal.operation_id,
                cell_id=proposal.cell_id, station_id=proposal.station_id,
                staffing_arrangement=STAFFED,
                version_number=version_number,
            ).first()
            if raced is not None:
                return raced, False
            raced = StandardVersion.objects.filter(approval_key=approval_key).first()
            if raced is not None:
                return raced, False
            raise
        # Old databases may have two open proposals for the same target.
        open_proposals(**scope).update(status=ProposedStandard.Status.SUPERSEDED)
        return version, True


def open_proposals(*, product_id, operation_id, cell_id, station_id=None):
    return ProposedStandard.objects.filter(
        product_id=product_id, operation_id=operation_id, cell_id=cell_id, station_id=station_id,
        status=ProposedStandard.Status.PROPOSED,
    ).order_by("opened_at", "id")


def try_auto_activate_initial_standard(
        *, product_id, operation_id, cell_id, station_id=None) -> None:
    """Activate once per product and operation within the area or pull step."""
    scope = dict(product_id=product_id, operation_id=operation_id, cell_id=cell_id,
                 station_id=station_id)
    if StandardVersion.objects.filter(**scope).exists():
        return
    proposal = open_proposals(**scope).first()
    if proposal is None:
        return
    activate_proposal(
        proposal_id=proposal.id,
        approved_by=system_user(),
        policy="AUTO",
        approval_key=auto_approval_key(proposal.id),
        initial_only=True,
    )
