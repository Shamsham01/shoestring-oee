"""Quality policy versions, and one quality projection row per job.

A policy row is append-only. A job stores the row in force when the job was
created. Selecting a later policy inserts a new row. It does not change a job
that already has a stamp, and it does not change the projection counters.

The projection row is derived from events and may be deleted when projections
are rebuilt. It is not an event and it is not a second record of production
quantity.
"""

import uuid

from django.db import models

from apps.events.models import ProductionEvent
from apps.jobs.models import ProductionJob


class QualityPolicy(models.Model):
    """One version of a quality policy, effective from one moment onward."""

    class Code(models.TextChoices):
        EXPLICIT_CONFIRMATION = "EXPLICIT_CONFIRMATION", "Explicit confirmation"
        GOOD_BY_DEFAULT = "GOOD_BY_DEFAULT", "Good by Default"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code = models.CharField(max_length=32, choices=Code.choices)
    version = models.CharField(max_length=32)
    effective_at = models.DateTimeField(unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "quality_policy"
        ordering = ["-effective_at"]
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(code="EXPLICIT_CONFIRMATION", version="FPY_V1")
                    | models.Q(code="GOOD_BY_DEFAULT", version="GOOD_BY_DEFAULT_V1")
                ),
                name="quality_policy_version_matches_code",
            ),
        ]

    def __str__(self):
        return f"{self.code} {self.version} from {self.effective_at:%Y-%m-%d %H:%M}"


class JobQuality(models.Model):
    job = models.OneToOneField(ProductionJob, on_delete=models.PROTECT, primary_key=True,
                               related_name="quality")
    processed_total = models.PositiveIntegerField(default=0)
    first_pass_good = models.PositiveIntegerField(default=0)
    rework_required = models.PositiveIntegerField(default=0)
    first_pass_scrap = models.PositiveIntegerField(default=0)
    rework_accepted = models.PositiveIntegerField(default=0)
    rework_scrap = models.PositiveIntegerField(default=0)
    last_event = models.ForeignKey(ProductionEvent, on_delete=models.PROTECT, null=True,
                                   blank=True, related_name="+")

    class Meta:
        db_table = "job_quality"

    def __str__(self):
        return f"Quality for {self.job_id}"
