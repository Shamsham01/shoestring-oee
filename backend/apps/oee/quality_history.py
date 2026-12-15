"""One read of the event history that a quality window charge needs.

The OEE window charge (:mod:`apps.oee.assemble`) and the quality Paretos
(:mod:`apps.oee.pareto`) walk the same rows: processed quantities and quality
dispositions, in time order, from the start of each job up to the end of the
window. Reading that history again for every workstation and every hourly
bucket was the largest single cost of the live overview.

``quality_window`` answers "which jobs does this window touch, and what is their
history" and reuses a previously loaded history that already covers the window
and the stations asked for. One load therefore serves the site rollup, every
hourly bucket that falls inside it, and the Paretos for the same period.

Nothing here calculates a figure. The charging itself stays in the engine.
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar

from django.db.models import Q

from apps.events.models import EventType, ProductionEvent, QuantityCategory
from apps.jobs.models import ProductionJob
from apps.jobs.projector import SERVICE_ACTOR
from apps.quality.models import JobQuality
from apps.quality.projector import QUALITY_EVENTS


def quality_relevant_events() -> Q:
    """Processed quantities and quality dispositions: the rows both readers charge."""

    return Q(
        event_type=EventType.QUANTITY_RECORDED,
        quantity_category=QuantityCategory.PROCESSED,
        session_id__isnull=False,
        payload__actor_method=SERVICE_ACTOR,
    ) | Q(event_type__in=QUALITY_EVENTS)


def is_processed(event) -> bool:
    return (
        event.event_type == EventType.QUANTITY_RECORDED
        and event.quantity_category == QuantityCategory.PROCESSED
    )


def event_sort_key(event):
    """Time order. A processed quantity comes before a disposition at the same instant."""

    return (event.occurred_at, 0 if is_processed(event) else 1, event.pk)


def quantity_kind(event) -> str:
    if is_processed(event):
        return "PROCESSED"
    return event.quantity_category


class _History:
    """Every relevant event before ``end`` for the jobs a station set touches in a window."""

    def __init__(self, station_ids, start, end, scope):
        self.station_ids = frozenset(station_ids)
        self.start = start
        self.end = end
        self.scope = scope
        self._job_ids = None
        self._events = None
        self._projections = {}
        self._policies = {}

    def job_ids(self):
        if self._job_ids is None:
            touched = ProductionEvent.objects.filter(
                station_id__in=self.station_ids,
                occurred_at__gte=self.start,
                occurred_at__lt=self.end,
            ).filter(quality_relevant_events())
            if self.scope is not None and self.scope.active:
                touched = self.scope.filter_events(touched)
            self._job_ids = tuple(
                job_id for job_id in touched.values_list("job_id", flat=True).distinct()
                if job_id is not None
            )
        return self._job_ids

    def events(self):
        """Every relevant event of those jobs before ``end``, in charge order."""

        if self._events is None:
            job_ids = self.job_ids()
            if not job_ids:
                self._events = ()
            else:
                rows = (
                    ProductionEvent.objects
                    .filter(job_id__in=job_ids, occurred_at__lt=self.end)
                    .filter(quality_relevant_events())
                    .select_related("job", "job__quality_policy")
                )
                self._events = tuple(sorted(rows, key=event_sort_key))
        return self._events

    def projections(self, job_ids):
        missing = [job_id for job_id in job_ids if job_id not in self._projections]
        if missing:
            for row in JobQuality.objects.filter(job_id__in=missing):
                self._projections[row.job_id] = row
            for job_id in missing:
                self._projections.setdefault(job_id, None)
        return {
            job_id: self._projections[job_id]
            for job_id in job_ids if self._projections.get(job_id) is not None
        }

    def policies(self, job_ids):
        missing = [job_id for job_id in job_ids if job_id not in self._policies]
        if missing:
            for job_id, code in (
                ProductionJob.objects.filter(pk__in=missing)
                .values_list("pk", "quality_policy__code")
            ):
                self._policies[job_id] = code
            for job_id in missing:
                self._policies.setdefault(job_id, "")
        return {job_id: self._policies[job_id] for job_id in job_ids}


class QualityWindow:
    """The jobs one window touches, charged from a history that covers it."""

    def __init__(self, history: _History, station_ids, start, end):
        self._history = history
        self.station_ids = frozenset(station_ids)
        self.start = start
        self.end = end

    def job_ids(self):
        """Jobs with a relevant event at these stations inside the window."""

        found = []
        seen = set()
        for event in self._history.events():
            if event.job_id is None or event.job_id in seen:
                continue
            if event.station_id not in self.station_ids:
                continue
            if not self.start <= event.occurred_at < self.end:
                continue
            seen.add(event.job_id)
            found.append(event.job_id)
        return tuple(found)

    def station_job_pairs(self):
        """``(job_id, station_id)`` pairs with a relevant event inside the window."""

        found = []
        seen = set()
        for event in self._history.events():
            if event.job_id is None:
                continue
            if event.station_id not in self.station_ids:
                continue
            if not self.start <= event.occurred_at < self.end:
                continue
            pair = (event.job_id, event.station_id)
            if pair in seen:
                continue
            seen.add(pair)
            found.append(pair)
        return found

    def events_for(self, job_ids):
        """Relevant events of ``job_ids`` before the window end, in charge order."""

        wanted = set(job_ids)
        if not wanted:
            return ()
        return tuple(
            event for event in self._history.events()
            if event.job_id in wanted and event.occurred_at < self.end
        )

    def projections(self, job_ids):
        return self._history.projections(job_ids)

    def policies(self, job_ids):
        return self._history.policies(job_ids)

    def window(self, start, end, station_ids=None):
        """A narrower window over the same history. No further query."""

        return QualityWindow(
            self._history,
            self.station_ids if station_ids is None else station_ids,
            start,
            end,
        )


_HISTORIES: ContextVar[tuple | None] = ContextVar("quality_histories", default=None)


@contextmanager
def quality_histories_cached():
    """Keep each loaded history for the length of one read."""

    token = _HISTORIES.set(())
    try:
        yield
    finally:
        _HISTORIES.reset(token)


def _covering(cache, station_ids, start, end, scope):
    for history in cache:
        if history.scope != scope:
            continue
        if not history.station_ids >= station_ids:
            continue
        if history.start <= start and history.end >= end:
            return history
    return None


def quality_window(station_ids, start, end, scope=None) -> QualityWindow:
    """Quality history for this window, reusing any load that already covers it."""

    stations = frozenset(station_ids)
    cache = _HISTORIES.get()
    if cache is None:
        history = _History(stations, start, end, scope)
        return QualityWindow(history, stations, start, end)
    covering = _covering(cache, stations, start, end, scope)
    if covering is None:
        covering = _History(stations, start, end, scope)
        _HISTORIES.set((*cache, covering))
    return QualityWindow(covering, stations, start, end)
