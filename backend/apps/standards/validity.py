"""Valid observation counts and rolling cycle times for Target Learning."""

from __future__ import annotations

from datetime import timedelta

from django.conf import settings

from apps.standards.models import CycleTimeObservation, ObservationReview
from engines import learning as engine


def observation_is_valid(row: CycleTimeObservation) -> bool:
    accepted = set(ObservationReview.objects.filter(
        observation_id=row.id, decision=ObservationReview.Decision.ACCEPTED,
    ).values_list("flag", flat=True))
    flags = [flag for flag in (row.flags or []) if flag not in accepted]
    return engine.is_valid(row.completed_quantity, row.productive_seconds, flags)


def valid_rows(product_id, operation_id, cell_id, staffing):
    rows = CycleTimeObservation.objects.filter(
        product_id=product_id, operation_id=operation_id, cell_id=cell_id,
        staffing_arrangement=staffing,
    ).order_by("occurred_at", "slice_index")
    return [row for row in rows if observation_is_valid(row)]


def valid_count(product_id, operation_id, cell_id, staffing) -> int:
    return len(valid_rows(product_id, operation_id, cell_id, staffing))


def rolling_for(product_id, operation_id, cell_id, staffing, *, as_of=None):
    samples = _valid_cycles(product_id, operation_id, cell_id, staffing, as_of=as_of)
    return engine.rolling_milliseconds(
        samples, sample_size=settings.LEARNING_ROLLING_SAMPLE_SIZE,
        statistic=settings.LEARNING_STATISTIC)


def _valid_cycles(product_id, operation_id, cell_id, staffing, *, as_of):
    rows = valid_rows(product_id, operation_id, cell_id, staffing)
    if settings.LEARNING_WINDOW_DAYS and as_of is not None:
        cutoff = as_of - timedelta(days=settings.LEARNING_WINDOW_DAYS)
        rows = [row for row in rows if row.occurred_at >= cutoff]
    return [row.cycle_milliseconds for row in rows if row.cycle_milliseconds is not None]
