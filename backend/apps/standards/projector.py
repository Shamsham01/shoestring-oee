"""Fold rework-time markers and quantity confirmations.

The jobs projector runs first. A rework marker has no production session id,
so it does not move job state, processed quantity, or quality counts.
"""

from apps.events.models import EventType
from apps.jobs.projector import ProjectionInconsistent
from apps.standards.capture import capture_quantity
from apps.standards.models import CycleTimeObservation, ReworkInterval


class LearningProjector:
    name = "learning"

    def reset(self) -> None:
        CycleTimeObservation.objects.all().delete()
        ReworkInterval.objects.all().delete()

    def apply(self, event) -> None:
        if event.event_type == EventType.REWORK_TIME_STARTED:
            _open_rework(event)
            return
        if event.event_type == EventType.REWORK_TIME_ENDED:
            _close_rework(event)
            return
        capture_quantity(event)


def _open_rework(event) -> None:
    payload = event.payload or {}
    session_id = payload.get("session_id")
    if event.job_id is None or event.station_id is None or not session_id:
        raise ProjectionInconsistent("A rework-time marker names a job, workstation, and session.")
    ReworkInterval.objects.update_or_create(
        start_event=event,
        defaults={
            "id": event.id,
            "job_id": event.job_id,
            "session_id": session_id,
            "station_id": event.station_id,
            "started_at": event.occurred_at,
            "ended_at": None,
            "end_event": None,
            "recorded_by_id": event.recorded_by_id,
        },
    )


def _close_rework(event) -> None:
    payload = event.payload or {}
    start_id = payload.get("start_event_id")
    if not start_id:
        raise ProjectionInconsistent("A rework-time end names the start.")
    row = ReworkInterval.objects.filter(start_event_id=start_id).first()
    if row is None:
        raise ProjectionInconsistent("A rework-time end has no open interval.")
    if event.occurred_at <= row.started_at:
        raise ProjectionInconsistent("A rework-time end is not after its start.")
    row.ended_at = event.occurred_at
    row.end_event = event
    row.save(update_fields=["ended_at", "end_event"])


learning_projector = LearningProjector()
