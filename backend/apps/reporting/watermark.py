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

The token's epoch combines the cluster's ``system_identifier`` with a stored
generation (``WatermarkGeneration``). A logical restore (pg_restore) creates the
event trigger only after loading data, so restored rows keep transaction ids from
the old cluster, which may be larger than the new cluster's counter and would stay
hidden. scripts/restore.sh therefore runs ``restamp_event_txids``, which gives every
event the restore transaction's id and rotates the generation. Any token issued
before the restore then raises WatermarkEpochChanged and the consumer reloads in
full, dropping events that the restored database no longer contains. Event ``id``
values are stable UUIDs, so consumers can de-duplicate after a reload.

The public extract is ``GET /api/v1/export/events/`` and ``manage.py export
--dataset events``. Both call ``extract_events``. Consumers upsert by event id.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from django.db import connection

from apps.events.maintenance import event_maintenance
from apps.events.models import ProductionEvent

from .models import WatermarkGeneration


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
    generation, _ = WatermarkGeneration.objects.get_or_create(id=1)
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT (SELECT system_identifier::text FROM pg_control_system()),"
            " pg_snapshot_xmin(pg_current_snapshot())::text::bigint"
        )
        system_identifier, xmin = cursor.fetchone()
    return Watermark(epoch=f"{system_identifier}-{generation.generation.hex}", xmin=xmin)


def restamp_after_restore() -> int:
    """Re-stamp every event with the current transaction id and rotate the epoch.

    Run once after a logical restore, before the application takes traffic.
    Returns the number of events re-stamped.
    """
    with event_maintenance():
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE events_productionevent SET txid = pg_current_xact_id()::text::bigint"
            )
            count = cursor.rowcount
        WatermarkGeneration.objects.update_or_create(id=1, defaults={"generation": uuid.uuid4()})
    return count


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
    # Within a batch, recording order. Across batches a later batch can hold a lower
    # sequence (a transaction that committed late), which is why txid bounds the batch.
    events = list(queryset.order_by("sequence"))
    return events, upper.token()
