"""One read scope for a dashboard request.

A dashboard read asks for the same rows many times: every hourly trend bucket
wants the calendar of the same workstation and the job history behind the same
quality window. Reading them again for each bucket is what made the live
overview slow on a small server.

``read_scope`` opens those caches for the length of one read. Outside one — a
single workstation read, a management command, a test that calls a function
directly — nothing is kept and every call reads its own rows, exactly as
before. Only read-only rows are kept, and the block that opens the scope never
writes to them.
"""

from __future__ import annotations

from contextlib import ExitStack, contextmanager
from contextvars import ContextVar

from apps.calendar.services import calendar_rows_cached
from apps.oee.quality_history import quality_histories_cached
from apps.participation.models import ParticipationInterval

_OPEN: ContextVar[bool] = ContextVar("dashboard_read_scope", default=False)
_PRESENCE: ContextVar[dict | None] = ContextVar("dashboard_presence", default=None)
_MEMO: ContextVar[dict | None] = ContextVar("dashboard_memo", default=None)


@contextmanager
def read_scope():
    """Share calendar rows, quality history, and participation across one dashboard read."""

    if _OPEN.get():
        yield
        return
    token = _OPEN.set(True)
    presence = _PRESENCE.set({})
    memo = _MEMO.set({})
    try:
        with ExitStack() as stack:
            stack.enter_context(calendar_rows_cached())
            stack.enter_context(quality_histories_cached())
            yield
    finally:
        _MEMO.reset(memo)
        _PRESENCE.reset(presence)
        _OPEN.reset(token)


def memo(key, load):
    """Remember ``load()`` under ``key`` for the rest of the read.

    Outside :func:`read_scope` this always calls ``load``, so a caller that has
    not asked for a shared read keeps the old one-query-per-call behaviour.
    """

    cache = _MEMO.get()
    if cache is None:
        return load()
    if key not in cache:
        cache[key] = load()
    return cache[key]


def participation_for(job_ids):
    """Participation rows of these jobs, by job id. One query per uncovered job set."""

    wanted = {job_id for job_id in job_ids if job_id is not None}
    cache = _PRESENCE.get()
    if cache is None:
        return _presence_group(
            ParticipationInterval.objects.filter(job_id__in=wanted) if wanted else [])
    missing = wanted - cache.keys()
    if missing:
        for job_id in missing:
            cache[job_id] = []
        for row in ParticipationInterval.objects.filter(job_id__in=missing):
            cache[row.job_id].append(row)
    return {job_id: cache[job_id] for job_id in wanted}


def _presence_group(rows):
    grouped: dict = {}
    for row in rows:
        grouped.setdefault(row.job_id, []).append(row)
    return grouped
