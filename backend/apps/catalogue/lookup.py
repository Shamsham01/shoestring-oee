"""Resolve an item number to a product and the unfinished jobs for that item.

The item number is ``Product.code``. A job number is a different identifier: one
execution of work. This lookup does not start, merge, or cancel a job, and it
is not scan-to-start. A later milestone can call ``unfinished_jobs`` when
someone scans an item and needs to choose an existing execution.
"""

from apps.jobs.models import JobState, JobStatus, ProductionJob
from apps.masterdata.models import Product


def product_for_item(site, item_number):
    """One product at this site, or None. Codes stay unique per site."""
    code = (item_number or "").strip()
    if not code:
        return None
    return Product.objects.filter(site=site, code=code).select_related("family").first()


def unfinished_jobs(product):
    """Jobs for this product that are not completed, job number order.

    A job with no recorded state is included. Nothing here changes a job.
    """
    completed = JobState.objects.filter(status=JobStatus.COMPLETED).values("job_id")
    return (
        ProductionJob.objects.filter(product=product)
        .exclude(pk__in=completed)
        .select_related("state")
        .order_by("job_number")
    )


def job_status(job):
    try:
        return job.state.status
    except JobState.DoesNotExist:
        return None
