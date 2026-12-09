"""The reporting watermark must never skip rows from late-committing transactions."""

import threading
import uuid

import pytest
from django.db import connection, transaction

from apps.events.maintenance import event_maintenance
from apps.events.services import record_event
from apps.reporting.watermark import (
    Watermark,
    WatermarkEpochChanged,
    current_watermark,
    extract_events,
    restamp_after_restore,
)


@pytest.mark.django_db(transaction=True)
def test_late_commit_is_delayed_not_skipped(event_fields):
    fields = event_fields()
    inserted, release, done = threading.Event(), threading.Event(), threading.Event()
    slow = {}

    def slow_writer():
        try:
            with transaction.atomic():
                slow["event"] = record_event(idempotency_key=str(uuid.uuid4()), **fields).event
                inserted.set()
                release.wait(timeout=30)
        finally:
            connection.close()
            done.set()

    thread = threading.Thread(target=slow_writer)
    thread.start()
    assert inserted.wait(timeout=30)

    # A second transaction starts later, inserts and commits first.
    fast = record_event(idempotency_key=str(uuid.uuid4()), **fields).event
    assert fast.txid > slow["event"].txid
    # A received_at or insertion-order watermark taken now would point past the
    # slow row, which is not yet visible, and would skip it forever.
    assert fast.received_at > slow["event"].received_at

    first_batch, token1 = extract_events(None)
    assert first_batch == []  # fast row is held back while the older tx is in flight

    release.set()
    assert done.wait(timeout=30)
    thread.join()

    second_batch, token2 = extract_events(token1)
    assert {e.id for e in second_batch} == {slow["event"].id, fast.id}

    third_batch, _ = extract_events(token2)
    assert third_batch == []


@pytest.mark.django_db(transaction=True)
def test_restamp_after_restore_exposes_rows_and_forces_full_reload(event_fields):
    event = record_event(idempotency_key=str(uuid.uuid4()), **event_fields()).event
    # Simulate pg_restore into a fresh cluster: the row keeps a txid from the old
    # cluster that is far ahead of the new cluster's transaction counter.
    with event_maintenance(), connection.cursor() as cursor:
        cursor.execute("UPDATE events_productionevent SET txid = %s", [2**62])
    hidden, old_token = extract_events(None)
    assert hidden == []

    assert restamp_after_restore() == 1
    visible, _ = extract_events(None)
    assert [e.id for e in visible] == [event.id]
    with pytest.raises(WatermarkEpochChanged):
        extract_events(old_token)


@pytest.mark.django_db
def test_watermark_token_round_trip_and_epoch_check(event_fields):
    mark = current_watermark()
    assert Watermark.parse(mark.token()) == mark
    with pytest.raises(WatermarkEpochChanged):
        extract_events(f"0:{mark.xmin}")
    with pytest.raises(ValueError):
        Watermark.parse("garbage")
