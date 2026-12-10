"""One quality projection row per job.

The row is derived from events and may be deleted when projections are rebuilt.
It is not an event and it is not a second record of production quantity.
"""

from django.db import models

from apps.events.models import ProductionEvent
from apps.jobs.models import ProductionJob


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
