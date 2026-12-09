"""Recording production events: the single write path into the event store."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime

from django.db import IntegrityError, transaction

from apps.core.errors import ApiError

from . import projections
from .models import CORRECTION_TYPES, ProductionEvent

IDEMPOTENCY_CONSTRAINT = "events_productionevent_idempotency_key_key"

# Fields that define "the same command". Server-assigned fields are excluded.
FINGERPRINT_FIELDS = (
    "event_type", "occurred_at", "source", "site_id", "station_id", "recorded_by_id",
    "job_id", "product_id", "operation_id", "cell_id", "reason_id", "quantity",
    "quantity_category", "supersedes_id", "payload", "schema_version",
)


class IdempotencyConflict(ApiError):
    status_code = 409
    default_code = "idempotency_conflict"
    default_detail = "This idempotency key was already used for a different command."


class InvalidEvent(ApiError):
    status_code = 400
    default_code = "invalid_event"


@dataclass(frozen=True)
class RecordResult:
    event: ProductionEvent
    created: bool


def _canonical(value):
    if isinstance(value, datetime):
        return value.astimezone(UTC).isoformat()
    return value


def fingerprint(fields: dict) -> str:
    data = {name: _canonical(fields.get(name)) for name in FINGERPRINT_FIELDS}
    encoded = json.dumps(data, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode()).hexdigest()


def _normalise(fields: dict) -> dict:
    out = dict(fields)
    for name in ("site", "station", "recorded_by", "job", "product", "operation", "cell",
                 "reason", "supersedes"):
        if name in out:
            obj = out.pop(name)
            out[f"{name}_id"] = obj.pk if obj is not None else None
    out.setdefault("payload", {})
    out.setdefault("schema_version", 1)
    return out


def _validate(fields: dict) -> None:
    occurred_at = fields.get("occurred_at")
    if not isinstance(occurred_at, datetime) or occurred_at.tzinfo is None:
        raise InvalidEvent("occurred_at must be a timezone-aware datetime.")
    if (fields.get("quantity") is None) != (fields.get("quantity_category") is None):
        raise InvalidEvent("quantity and quantity_category must be given together.")
    if fields.get("quantity") is not None and fields["quantity"] < 1:
        raise InvalidEvent("quantity must be a positive whole number.")
    if fields.get("event_type") in CORRECTION_TYPES and not fields.get("supersedes_id"):
        raise InvalidEvent("Correction events must reference the event they supersede.")


def _is_idempotency_violation(exc: IntegrityError) -> bool:
    diag = getattr(getattr(exc, "__cause__", None), "diag", None)
    return getattr(diag, "constraint_name", None) == IDEMPOTENCY_CONSTRAINT


def record_event(*, idempotency_key: str, **fields) -> RecordResult:
    """Store one event and update projections atomically, at most once per key.

    Concurrency: two requests with the same key race on the unique index. The
    loser blocks until the winner commits, then gets a unique violation and
    returns the winner's event. If the winner rolls back, the loser's insert
    proceeds. Reusing a key for a different command raises IdempotencyConflict.
    """
    if not idempotency_key or len(idempotency_key) > 128:
        raise InvalidEvent("idempotency_key must be 1–128 characters.")
    fields = _normalise(fields)
    _validate(fields)
    digest = fingerprint(fields)

    try:
        with transaction.atomic():
            event = ProductionEvent.objects.create(
                idempotency_key=idempotency_key, request_fingerprint=digest, **fields
            )
            # txid, received_at and sequence are assigned by the database.
            event.refresh_from_db(fields=["txid", "received_at", "sequence"])
            for projector in projections.registered():
                projector.apply(event)
        return RecordResult(event=event, created=True)
    except IntegrityError as exc:
        if not _is_idempotency_violation(exc):
            raise
    existing = ProductionEvent.objects.get(idempotency_key=idempotency_key)
    if existing.request_fingerprint != digest:
        raise IdempotencyConflict(details={"event_id": str(existing.id)})
    return RecordResult(event=existing, created=False)


@dataclass(frozen=True)
class RebuildReport:
    """What one rebuild did. Events themselves are never rewritten.

    ``replayed`` is every event passed to projectors, in ``sequence`` order.
    ``folded`` is how many of those the jobs projector applied. ``skipped``
    events are not engine production events. ``incompatible`` events are engine
    history the projector cannot rebuild (no session and no ``actor_method``).
    They are not counted as reconstructed. ``trusted`` is false when any
    incompatible event remains: the jobs those rows touch must not be treated
    as rebuilt.
    """

    replayed: int
    folded: int
    skipped: tuple[str, ...]
    incompatible: tuple[str, ...]

    @property
    def trusted(self) -> bool:
        return not self.incompatible


def rebuild_projections() -> RebuildReport:
    """Reset every projector and replay all events in recording (``sequence``) order.

    Never by ``occurred_at``: one command's events share timestamps, and a
    backdated event must not move ahead of the events it was decided after.
    Incompatible events are reported and left as they are. This function does
    not raise for them and does not invent session ids or sequences: a command
    that later touches one of those jobs is refused, and the management command
    exits non-zero when the report is not trusted.
    """
    from apps.jobs.projector import classify_event

    replayed = 0
    folded = 0
    skipped: list[str] = []
    incompatible: list[str] = []
    with transaction.atomic():
        for projector in projections.registered():
            projector.reset()
        events = ProductionEvent.objects.order_by("sequence")
        for event in events.iterator(chunk_size=2000):
            kind = classify_event(event)
            for projector in projections.registered():
                projector.apply(event)
            replayed += 1
            if kind == "folded":
                folded += 1
            elif kind == "incompatible":
                incompatible.append(str(event.id))
            else:
                skipped.append(str(event.id))
    return RebuildReport(replayed, folded, tuple(skipped), tuple(incompatible))
