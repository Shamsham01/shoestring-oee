"""Order quantity summary. Nothing here is stored as a second plan.

Processed quantity is the production count. It is not accepted quantity.
Scrap is not fulfilled demand. Each job keeps the quality policy it was given,
and that policy decides what "final accepted" means for that job. The order's
original and current quantities are the order's own columns, not the sum of
the job plans. The sum of the job plans is allocated quantity.
"""

from __future__ import annotations

from apps.jobs.models import JobState, ProductionJob
from apps.orders.models import OrderStatus
from apps.quality.models import JobQuality
from apps.quality.policy import GOOD_BY_DEFAULT
from apps.quality.projector import counts_of
from engines.quality import account, account_good_by_default


def quantity_summary(order) -> dict:
    jobs = ProductionJob.objects.filter(order_id=order.pk).select_related(
        "state", "quality", "quality_policy")
    if order.production_cell_id:
        return _pull_quantity_summary(order, jobs)
    allocated = 0
    processed = 0
    scrap = 0
    final_accepted = 0
    for job in jobs:
        state = job.state
        allocated += state.current_planned_quantity
        processed += state.processed_total
        accepted, scrapped = _accepted_and_scrap(job, state)
        final_accepted += accepted
        scrap += scrapped
    current = order.current_planned_quantity
    # A cancelled order keeps its jobs. The unfulfilled remainder is cancelled
    # quantity, so outstanding does not stay open after the import marks it cancelled.
    if order.status == OrderStatus.CANCELLED:
        cancelled = max(0, current - final_accepted)
    else:
        cancelled = 0
    return {
        "original_ordered": order.planned_quantity,
        "current_ordered": current,
        "allocated": allocated,
        "processed": processed,
        "final_accepted": final_accepted,
        "scrap": scrap,
        "outstanding": current - final_accepted - cancelled,
        "cancelled": cancelled,
    }


def allocated_and_processed(order_id) -> tuple[int, int]:
    """Plans and processed totals of the jobs already locked for this order."""
    rows = JobState.objects.filter(job__order_id=order_id)
    allocated = 0
    processed = 0
    for current, done in rows.values_list("current_planned_quantity", "processed_total"):
        allocated += current
        processed += done
    return allocated, processed


def _accepted_and_scrap(job, state) -> tuple[int, int]:
    try:
        row = job.quality
    except JobQuality.DoesNotExist:
        row = None
    if row is None:
        if job.quality_policy.code == GOOD_BY_DEFAULT:
            return state.processed_total, 0
        return 0, 0
    counts = counts_of(row)
    if job.quality_policy.code == GOOD_BY_DEFAULT:
        report = account_good_by_default(counts)
    else:
        report = account(counts)
    return report["final_accepted"], report["scrap"]

def _pull_quantity_summary(order, jobs):
    from apps.orders.pull_flow import quantities

    allocated = processed = scrap = final_accepted = 0
    for job in jobs.select_related("station"):
        done, accepted, loss = quantities(job)
        scrap += loss
        if job.step_sequence == 1:
            allocated += job.state.current_planned_quantity
        if job.station and job.station.is_output_station:
            processed += done
            final_accepted += accepted
    current = order.current_planned_quantity
    outstanding = max(0, current - final_accepted)
    cancelled = outstanding if order.status == OrderStatus.CANCELLED else 0
    return {
        "original_ordered": order.planned_quantity, "current_ordered": current,
        "allocated": allocated, "processed": processed, "final_accepted": final_accepted,
        "scrap": scrap, "outstanding": outstanding - cancelled, "cancelled": cancelled,
    }
