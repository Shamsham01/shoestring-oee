import uuid

from django.db import models


class WatermarkGeneration(models.Model):
    """Single row whose value is part of every watermark token.

    It is rotated by ``restamp_event_txids`` after a logical restore, so reporting
    consumers holding a token from before the restore are told to reload fully.
    """

    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    generation = models.UUIDField(default=uuid.uuid4)
    rotated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(id=1), name="watermark_generation_singleton")
        ]

    def __str__(self):
        return str(self.generation)
