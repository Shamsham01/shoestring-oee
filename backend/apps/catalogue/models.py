"""Audit row for one catalogue import. The file itself is not stored."""

import uuid

from django.conf import settings
from django.db import models

from apps.masterdata.models import Site


class CatalogueImport(models.Model):
    """Who imported which file, and how many rows changed. Not the file bytes."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    site = models.ForeignKey(Site, on_delete=models.PROTECT)
    file_name = models.CharField(max_length=255)
    checksum = models.CharField(max_length=64)
    imported_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    idempotency_key = models.CharField(max_length=120, unique=True)
    started_at = models.DateTimeField()
    finished_at = models.DateTimeField()
    status = models.CharField(max_length=16)
    created_count = models.PositiveIntegerField(default=0)
    updated_count = models.PositiveIntegerField(default=0)
    unchanged_count = models.PositiveIntegerField(default=0)
    families_created_count = models.PositiveIntegerField(default=0)
    error_count = models.PositiveIntegerField(default=0)
    warning_count = models.PositiveIntegerField(default=0)
    summary = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-started_at"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(status__in=["completed", "rejected"]),
                name="catalogue_import_status_known",
            ),
        ]

    def __str__(self):
        return f"{self.file_name} ({self.status})"
