"""In-app notifications for every signed-in user. No email is sent."""

import uuid

from django.conf import settings
from django.db import models


class Notification(models.Model):
    class Kind(models.TextChoices):
        IDLE_GAP = "idle_gap", "Unexplained idle time"
        CHAT_MENTION = "chat_mention", "Mentioned in location chat"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                  related_name="notifications")
    kind = models.CharField(max_length=32, choices=Kind.choices)
    title = models.CharField(max_length=200)
    body = models.CharField(max_length=500, blank=True, default="")
    # In-app path the bell opens, for example /interruptions/unexplained?...
    link = models.CharField(max_length=500, blank=True, default="")
    workstation = models.ForeignKey("masterdata.Station", on_delete=models.SET_NULL,
                                    null=True, blank=True, related_name="+")
    gap_start = models.DateTimeField(null=True, blank=True)
    gap_end = models.DateTimeField(null=True, blank=True)
    # The site-local timeline day the gap belongs to (a night shift belongs to its start day).
    gap_date = models.DateField(null=True, blank=True)
    unexplained_seconds = models.PositiveIntegerField(default=0)
    # Generic reference to what the notification is about (for example a chat message).
    subject_id = models.UUIDField(null=True, blank=True)
    # One row per recipient and subject: detection runs repeatedly and never duplicates.
    dedupe_key = models.CharField(max_length=200)
    escalated = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    # Set when the detector stops tracking an idle-gap alert because its shift ended
    # more than about 48 hours ago and the gap is still unexplained. The alert leaves
    # the bell and the Home card; the gap itself stays unexplained in the queue.
    stale_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["recipient", "dedupe_key"],
                                               name="uniq_notification_recipient_key")]
        indexes = [models.Index(fields=["recipient", "read_at"], name="notif_recipient_read_idx"),
                   models.Index(fields=["kind", "resolved_at"], name="notif_kind_resolved_idx")]

    def __str__(self):
        return f"{self.kind} for {self.recipient_id}: {self.title}"
