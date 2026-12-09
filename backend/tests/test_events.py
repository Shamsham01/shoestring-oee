"""Production event constraints: idempotency, immutability, transactions, projections."""

import threading
import uuid

import pytest
from django.db import IntegrityError, connection, transaction

from apps.events import projections
from apps.events.maintenance import event_maintenance
from apps.events.models import ProductionEvent
from apps.events.services import (
    IdempotencyConflict,
    InvalidEvent,
    rebuild_projections,
    record_event,
)


def key():
    return str(uuid.uuid4())


def test_record_event_sets_identity_and_time_fields(event_fields):
    result = record_event(idempotency_key=key(), **event_fields())
    event = ProductionEvent.objects.get(pk=result.event.pk)
    assert result.created is True
    assert isinstance(event.id, uuid.UUID)
    assert event.received_at is not None
    assert event.occurred_at.isoformat() == "2026-12-09T08:00:00+00:00"
    assert event.txid is not None and event.txid > 0
    assert len(event.request_fingerprint) == 64


def test_same_key_same_command_returns_original(event_fields):
    k = key()
    first = record_event(idempotency_key=k, **event_fields())
    second = record_event(idempotency_key=k, **event_fields())
    assert second.created is False
    assert second.event.pk == first.event.pk
    assert ProductionEvent.objects.count() == 1


def test_same_key_different_command_conflicts(event_fields):
    k = key()
    record_event(idempotency_key=k, **event_fields())
    with pytest.raises(IdempotencyConflict):
        record_event(idempotency_key=k, **event_fields(quantity=6))
    assert ProductionEvent.objects.count() == 1


@pytest.mark.parametrize("overrides, message", [
    ({"quantity": None}, "together"),
    ({"quantity_category": None}, "together"),
    ({"quantity": 0}, "positive"),
    ({"event_type": "EVENT_VOIDED", "quantity": None, "quantity_category": None}, "supersede"),
])
def test_service_validation(event_fields, overrides, message):
    with pytest.raises(InvalidEvent, match=message):
        record_event(idempotency_key=key(), **event_fields(**overrides))


def test_naive_timestamp_rejected(event_fields):
    from datetime import datetime
    with pytest.raises(InvalidEvent):
        record_event(idempotency_key=key(), **event_fields(occurred_at=datetime(2026, 1, 1)))


@pytest.mark.parametrize("overrides", [
    {"quantity": 3, "quantity_category": None},
    {"quantity": None, "quantity_category": "PROCESSED"},
    {"quantity": 0, "quantity_category": "PROCESSED"},
    {"event_type": "EVENT_CORRECTED", "quantity": None, "quantity_category": None},
])
def test_database_check_constraints(event_fields, overrides):
    fields = event_fields(**overrides)
    with pytest.raises(IntegrityError), transaction.atomic():
        ProductionEvent.objects.create(idempotency_key=key(), request_fingerprint="x" * 64,
                                       **fields)


def test_correction_event_supersedes_original(event_fields):
    original = record_event(idempotency_key=key(), **event_fields()).event
    void = record_event(idempotency_key=key(), **event_fields(
        event_type="EVENT_VOIDED", quantity=None, quantity_category=None,
        supersedes=original)).event
    assert void.supersedes_id == original.id
    assert list(original.superseded_by.all()) == [void]


def test_update_is_blocked(event_fields):
    event = record_event(idempotency_key=key(), **event_fields()).event
    with pytest.raises(IntegrityError, match="append-only"), transaction.atomic():
        ProductionEvent.objects.filter(pk=event.pk).update(quantity=99)


def test_delete_is_blocked(event_fields):
    event = record_event(idempotency_key=key(), **event_fields()).event
    with pytest.raises(IntegrityError, match="append-only"), transaction.atomic():
        ProductionEvent.objects.filter(pk=event.pk).delete()


@pytest.mark.django_db(transaction=True)
def test_truncate_is_blocked(event_fields):
    record_event(idempotency_key=key(), **event_fields())
    with pytest.raises(IntegrityError, match="append-only"), transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("truncate events_productionevent cascade")
    assert ProductionEvent.objects.count() == 1


def test_txid_cannot_be_forged_on_insert(event_fields):
    event = ProductionEvent.objects.create(idempotency_key=key(), request_fingerprint="x" * 64,
                                           txid=1, **event_fields())
    event.refresh_from_db()
    assert event.txid != 1


def test_maintenance_mode_allows_update_and_is_transaction_local(event_fields):
    event = record_event(idempotency_key=key(), **event_fields()).event
    with event_maintenance():
        ProductionEvent.objects.filter(pk=event.pk).update(payload={"migrated": True})
    event.refresh_from_db()
    assert event.payload == {"migrated": True}
    with pytest.raises(IntegrityError), transaction.atomic():
        ProductionEvent.objects.filter(pk=event.pk).update(payload={})


class CountingProjector:
    name = "test-counter"

    def __init__(self, fail_on=None):
        self.applied = []
        self.fail_on = fail_on

    def reset(self):
        self.applied.clear()

    def apply(self, event):
        if self.fail_on is not None and event.quantity == self.fail_on:
            raise RuntimeError("projector failure")
        self.applied.append(event.id)


@pytest.fixture
def projector():
    p = CountingProjector(fail_on=13)
    projections.register(p)
    yield p
    projections.unregister(p.name)


def test_projector_failure_rolls_back_event(event_fields, projector):
    with pytest.raises(RuntimeError):
        record_event(idempotency_key=key(), **event_fields(quantity=13))
    assert ProductionEvent.objects.count() == 0
    assert projector.applied == []


def test_projector_runs_once_per_new_event_not_on_replay(event_fields, projector):
    k = key()
    record_event(idempotency_key=k, **event_fields())
    record_event(idempotency_key=k, **event_fields())
    assert len(projector.applied) == 1


def test_rebuild_projections_replays_in_recording_order(event_fields, projector):
    """A backdated event is replayed where it was recorded, not where its clock puts it."""
    from datetime import UTC, datetime
    first = record_event(idempotency_key=key(), **event_fields(
        occurred_at=datetime(2026, 12, 9, 10, tzinfo=UTC))).event
    backdated = record_event(idempotency_key=key(), **event_fields(
        occurred_at=datetime(2026, 12, 9, 9, tzinfo=UTC))).event
    assert first.sequence < backdated.sequence
    projector.applied.append("stale")
    report = rebuild_projections()
    assert report.replayed == 2
    assert report.folded == 0
    assert report.incompatible == (str(first.id), str(backdated.id))
    assert projector.applied == [first.id, backdated.id]


@pytest.mark.django_db(transaction=True)
def test_concurrent_requests_with_same_key_create_one_event(event_fields):
    fields = event_fields()
    k = key()
    barrier = threading.Barrier(6)
    results, errors = [], []

    def worker():
        try:
            barrier.wait()
            results.append(record_event(idempotency_key=k, **fields))
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)
        finally:
            connection.close()

    threads = [threading.Thread(target=worker) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert errors == []
    assert ProductionEvent.objects.filter(idempotency_key=k).count() == 1
    assert sum(r.created for r in results) == 1
    assert len({r.event.pk for r in results}) == 1
