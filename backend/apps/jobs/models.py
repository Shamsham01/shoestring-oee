"""Production job definitions.

A job is what should be produced (product, operation, planned quantity). What
has happened to it (started, paused, quantities recorded) is derived from
production events by the jobs projection, which arrives in Phase 3.
"""

import uuid

from django.db import models

from apps.masterdata.models import AssemblyCell, Operation, Product, Site


class ProductionJob(models.Model):
    class QuantityMode(models.TextChoices):
        SINGLE_UNIT = "SINGLE_UNIT", "Single unit"
        BATCH = "BATCH", "Batch"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    site = models.ForeignKey(Site, on_delete=models.PROTECT)
    job_number = models.CharField(max_length=64)
    product = models.ForeignKey(Product, on_delete=models.PROTECT)
    operation = models.ForeignKey(Operation, on_delete=models.PROTECT)
    cell = models.ForeignKey(AssemblyCell, on_delete=models.PROTECT, null=True, blank=True,
                             help_text="Planned cell; the cell actually used is on each event.")
    quantity_mode = models.CharField(max_length=16, choices=QuantityMode.choices)
    planned_quantity = models.PositiveIntegerField()
    external_reference = models.CharField(max_length=120, blank=True,
                                          help_text="Order or ERP reference, if any.")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["site", "job_number"], name="uniq_job_site_number"),
            models.CheckConstraint(condition=models.Q(planned_quantity__gte=1),
                                   name="job_planned_quantity_positive"),
            models.CheckConstraint(
                condition=~models.Q(quantity_mode="SINGLE_UNIT") | models.Q(planned_quantity=1),
                name="job_single_unit_quantity_is_one",
            ),
        ]

    def __str__(self):
        return self.job_number
