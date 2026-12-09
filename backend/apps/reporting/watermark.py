"""Safe incremental extraction watermark for append-only tables.

Why not a bigserial or timestamp? Sequence values and ``received_at`` are
assigned when a row is inserted, but rows become visible when their transaction
commits. A transaction that inserts id 101 and commits after id 102 was
exported would be skipped forever by "WHERE id > last_seen".

Approach: every event row stores ``txid``, the 64-bit id of the transaction that
inserted it (stamped by trigger). At extraction time we read
``pg_snapshot_xmin(pg_current_snapshot())``: every transaction with an id below
that value has already committed or aborted. So the range
``previous_xmin <= txid < current_xmin`` is final: nothing can still appear in
it. Rows from transactions still in flight have ``txid >= current_xmin`` and are
picked up by a later extraction. Late commits can delay rows but never skip them.

The watermark token also carries the cluster's ``system_identifier``. A restore
into a new cluster changes it, which tells consumers to do a full reload instead
of comparing transaction ids from two unrelated id spaces. Event ``id`` values are
stable UUIDs, so consumers can de-duplicate after a reload.

Phase 2 provides only this mechanism; the reporting export API is a later phase.
"""

from __future__ import annotations

from dataclasses import dataclass

from django.db import connection

from apps.events.models import ProductionEvent


class WatermarkEpochChanged(Exception):
    """The database cluster changed (for example after restore); do a full reload."""


@dataclass(frozen=True)
class Watermark:
    epoch: str
    xmin: int

    def token(self) -> str:
        return f"{self.epoch}:{self.xmin}"

    @classmethod
    def parse(cls, token: str) -> Watermark:
        epoch, _, xmin = token.partition(":")
        if not epoch or not xmin.isdigit():
            raise ValueError("Malformed watermark token")
        return cls(epoch=epoch, xmin=int(xmin))


def current_watermark() -> Watermark:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT (SELECT system_identifier::text FROM pg_control_system()),"
            " pg_snapshot_xmin(pg_current_snapshot())::text::bigint"
        )
        epoch, xmin = cursor.fetchone()
    return Watermark(epoch=epoch, xmin=xmin)


def extract_events(since: str | None):
    """Return (events, next_token) for events that became final since ``since``.

    ``since=None`` performs a full extraction. Raises WatermarkEpochChanged when the
    token belongs to a different database cluster.
    """
    upper = current_watermark()
    queryset = ProductionEvent.objects.filter(txid__lt=upper.xmin)
    if since is not None:
        lower = Watermark.parse(since)
        if lower.epoch != upper.epoch:
            raise WatermarkEpochChanged(lower.epoch)
        queryset = queryset.filter(txid__gte=lower.xmin)
    events = list(queryset.order_by("txid", "received_at", "id"))
    return events, upper.token()
