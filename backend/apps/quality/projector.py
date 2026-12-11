"""Fold processed quantities and quality dispositions onto one row per job.

The jobs projector runs first (it is registered by an earlier app). A processed
quantity event is copied from the job state when this row does not exist yet, so
a rebuild and a live command agree: the job state already includes that event.
Later processed events are added, and the two totals must still match.

A quality event never changes processed quantity. If it asks for more units than
the remaining bucket, the event is not stored.
"""

from apps.events.models import EventType, QuantityCategory
from apps.jobs.models import JobState
from apps.jobs.projector import ProjectionInconsistent, is_service_event
from apps.quality.models import JobQuality
from apps.quality.policy import EXPLICIT, GOOD_BY_DEFAULT
from engines.production import Rejected
from engines.quality import Counts, allocate, allocate_completed_rework

QUALITY_EVENTS = (
    EventType.FIRST_PASS_ACCEPTED,
    EventType.REWORK_RECORDED,
    EventType.SCRAP_RECORDED,
)
def counts_of(row: JobQuality) -> Counts:
    return Counts(
        processed=row.processed_total,
        first_pass_good=row.first_pass_good,
        rework_required=row.rework_required,
        first_pass_scrap=row.first_pass_scrap,
        rework_accepted=row.rework_accepted,
        rework_scrap=row.rework_scrap,
    )


class QualityProjector:
    name = "quality"

    def reset(self):
        JobQuality.objects.all().delete()

    def apply(self, event):
        # Only a production command changes processed quantity. A quantity row
        # inserted outside the command service is not folded into job state,
        # and copying it here would make the two projections disagree.
        if (event.event_type == EventType.QUANTITY_RECORDED
                and event.quantity_category == QuantityCategory.PROCESSED
                and is_service_event(event)):
            _add_processed(event)
        elif event.event_type in QUALITY_EVENTS:
            _apply_disposition(event)


def _job_state(event):
    if event.job_id is None:
        raise ProjectionInconsistent("A quantity event has no job.")
    state = JobState.objects.filter(job_id=event.job_id).first()
    if state is None:
        raise ProjectionInconsistent("A quantity event refers to a job with no state row.")
    return state


def _add_processed(event):
    if event.quantity is None:
        raise ProjectionInconsistent("A processed quantity event has no quantity.")
    state = _job_state(event)
    row = JobQuality.objects.filter(job_id=event.job_id).first()
    if row is None:
        JobQuality.objects.create(job_id=event.job_id, processed_total=state.processed_total)
        return
    row.processed_total += event.quantity
    if row.processed_total != state.processed_total:
        raise ProjectionInconsistent(
            "Quality processed total does not match the job.",
            job=str(event.job_id), expected=state.processed_total, found=row.processed_total)
    row.save(update_fields=["processed_total"])


def _apply_disposition(event):
    if event.quantity is None or event.quantity_category not in {
            QuantityCategory.FIRST_PASS_GOOD, QuantityCategory.REWORK_REQUIRED,
            QuantityCategory.FIRST_PASS_SCRAP, QuantityCategory.REWORK_ACCEPTED,
            QuantityCategory.REWORK_SCRAP}:
        raise ProjectionInconsistent("A quality event has no disposition quantity.")
    state = _job_state(event)
    row = JobQuality.objects.filter(job_id=event.job_id).first()
    if row is None:
        row = JobQuality(job_id=event.job_id, processed_total=state.processed_total)
    elif row.processed_total != state.processed_total:
        raise ProjectionInconsistent(
            "Quality processed total does not match the job.",
            job=str(event.job_id), expected=state.processed_total, found=row.processed_total)
    try:
        if _completed_rework(event):
            updated = allocate_completed_rework(counts_of(row), event.quantity)
        else:
            updated = allocate(counts_of(row), event.quantity_category, event.quantity)
    except Rejected as exc:
        raise ProjectionInconsistent(
            "The quality event does not fit the units already processed.") from exc
    row.processed_total = updated.processed
    row.first_pass_good = updated.first_pass_good
    row.rework_required = updated.rework_required
    row.first_pass_scrap = updated.first_pass_scrap
    row.rework_accepted = updated.rework_accepted
    row.rework_scrap = updated.rework_scrap
    row.last_event = event
    row.save()


def _completed_rework(event) -> bool:
    """Good by Default one-shot rework uses both counters in one command."""
    if event.quantity_category != QuantityCategory.REWORK_ACCEPTED:
        return False
    if _event_policy(event) != GOOD_BY_DEFAULT:
        return False
    payload = event.payload if isinstance(event.payload, dict) else {}
    return payload.get("quality_command") == "rework_completed"


def _event_policy(event) -> str:
    payload = event.payload if isinstance(event.payload, dict) else {}
    code = payload.get("quality_policy")
    if isinstance(code, str) and code:
        return code
    from apps.jobs.models import ProductionJob
    job = (ProductionJob.objects.filter(pk=event.job_id)
           .select_related("quality_policy").first())
    if job is not None and job.quality_policy_id:
        return job.quality_policy.code
    return EXPLICIT


quality_projector = QualityProjector()
