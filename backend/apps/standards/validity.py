"""Valid observation counts and rolling cycle times for Target Learning."""

from __future__ import annotations

from collections import defaultdict
from datetime import timedelta

from django.conf import settings

from apps.standards.models import CycleTimeObservation, ObservationReview
from engines import learning as engine


def observation_is_valid(row: CycleTimeObservation) -> bool:
    accepted = set(ObservationReview.objects.filter(
        observation_id=row.id, decision=ObservationReview.Decision.ACCEPTED,
    ).values_list("flag", flat=True))
    return _is_valid(row, accepted)


def _is_valid(row, accepted) -> bool:
    flags = [flag for flag in (row.flags or []) if flag not in accepted]
    return engine.is_valid(row.completed_quantity, row.productive_seconds, flags)


def valid_rows(product_id, operation_id, cell_id, station_id=None):
    rows = CycleTimeObservation.objects.filter(
        product_id=product_id, operation_id=operation_id, cell_id=cell_id,
        learning_station_id=station_id,
        staffing_arrangement__in=engine.STAFFED_LABELS,
    )
    # Older captures sometimes split one confirmation into multiple rows. Keep
    # the longest valid slice rather than inflating the sample or rewriting audit data.
    rows = list(rows.order_by(
        "occurred_at", "closing_event_id", "-productive_seconds", "slice_index"))
    reviewable = [row.id for row in rows if engine.EXCLUSION_FLAGS.intersection(row.flags or [])]
    accepted = defaultdict(set)
    if reviewable:
        for observation_id, flag in ObservationReview.objects.filter(
                observation_id__in=reviewable, decision=ObservationReview.Decision.ACCEPTED,
        ).values_list("observation_id", "flag"):
            accepted[observation_id].add(flag)
    chosen = {}
    for row in rows:
        if row.closing_event_id not in chosen and _is_valid(row, accepted.get(row.id, ())):
            chosen[row.closing_event_id] = row
    return list(chosen.values())


def valid_count(product_id, operation_id, cell_id, station_id=None) -> int:
    return len(valid_rows(product_id, operation_id, cell_id, station_id))


def rolling_for(product_id, operation_id, cell_id, station_id=None, *, as_of=None):
    rows = valid_rows(product_id, operation_id, cell_id, station_id)
    if settings.LEARNING_WINDOW_DAYS and as_of is not None:
        cutoff = as_of - timedelta(days=settings.LEARNING_WINDOW_DAYS)
        rows = [row for row in rows if row.occurred_at >= cutoff]
    samples = [row.cycle_milliseconds for row in rows if row.cycle_milliseconds is not None]
    return engine.rolling_milliseconds(
        samples, sample_size=settings.LEARNING_ROLLING_SAMPLE_SIZE,
        statistic=settings.LEARNING_STATISTIC)
