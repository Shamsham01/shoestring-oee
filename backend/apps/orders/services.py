"""Production order commands.

An order is locked before its jobs. Job commands that already hold a job do not
lock the order afterwards, so the two paths cannot deadlock. Quantity commands
lock the workstation, then the job, and do not lock the order. A revision locks
the order and then those jobs, in id order, before it reads the totals.

The original quantity is not updated. A revision is a new row. The current plan
is updated only to that row's quantity. The command does not enable event
maintenance.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import date, datetime

from django.db import IntegrityError, transaction

from apps.core.errors import ApiError
from apps.events.services import IdempotencyConflict
from apps.jobs.actor import SESSION_LOGIN, Actor
from apps.jobs.models import JobState, ProductionJob
from apps.jobs.services import _check_key, _constraint_name, _fingerprint
from apps.masterdata.models import Product
from apps.orders.models import OrderSource, OrderStatus, ProductionOrder, ProductionOrderRevision
from apps.orders.quantities import allocated_and_processed
from apps.orders.references import next_reference

_MAX_QUANTITY = 2_147_483_647


@dataclass(frozen=True)
class OrderResult:
    created: bool
    order: ProductionOrder
    revision: ProductionOrderRevision | None = None


def create_order(*, actor: Actor, idempotency_key: str, product_id, order_number: str | None,
                 planned_quantity, source: str = OrderSource.MANUAL, external_reference: str = "",
                 due_date: date | None = None, priority: int = 0,
                 production_cell=None, flow_operation=None) -> OrderResult:
    _require_supervisor(actor, "You are not allowed to manage production orders.")
    key = _check_key(idempotency_key)
    generated = order_number is None and production_cell is not None
    number = None if generated else _text(order_number, "order_number", 64)
    quantity = _quantity(planned_quantity, "planned_quantity")
    origin = _source(source)
    reference = _optional_text(external_reference, "external_reference", 120)
    when = _due_date(due_date)
    rank = _priority(priority)
    product = _product(product_id)
    flow = {}
    if production_cell is not None:
        if not flow_operation or not (
                product.site_id == flow_operation.site_id == production_cell.site_id):
            raise ApiError("The item, operation and cell must be at the same site.",
                           code="site_mismatch", status_code=409)
        flow = {"production_cell_id": str(production_cell.pk),
                "flow_operation_id": str(flow_operation.pk)}
    fingerprint_fields = {
        **flow,
        "command": "create_order", "user_id": str(actor.user.pk),
        "product_id": str(product.pk), "order_number": number, "planned_quantity": quantity,
        "source": origin, "external_reference": reference,
        "due_date": None if when is None else when.isoformat(), "priority": rank,
    }
    fingerprint = _fingerprint(fingerprint_fields)
    legacy_fingerprint = None
    if generated:
        # Old scan retries sent a deterministic key-derived reference. An exact
        # replay must return that original order, not allocate a second one.
        old_suffix = hashlib.sha256(key.encode()).hexdigest()[:20]
        legacy_fingerprint = _fingerprint(
            {**fingerprint_fields, "order_number": f"CELL-{old_suffix}"})
    existing = ProductionOrder.objects.filter(creation_key=key).first()
    if existing is not None:
        return OrderResult(
            created=False, order=_same_order(existing, fingerprint, legacy_fingerprint))

    for attempt in range(4):
        try:
            with transaction.atomic():
                if generated:
                    stem = production_cell.code.strip()[:28].rstrip("- ") or "CELL"
                    number = next_reference(
                        ProductionOrder, "order_number", product.site_id, stem, numbered=True)
                order = ProductionOrder.objects.create(
                    site_id=product.site_id, order_number=number, product=product,
                    planned_quantity=quantity, current_planned_quantity=quantity,
                    status=OrderStatus.OPEN, source=origin, external_reference=reference,
                    due_date=when, priority=rank, created_by=actor.user,
                    creation_key=key, creation_fingerprint=fingerprint, **flow)
        except IntegrityError as exc:
            constraint = _constraint_name(exc)
            if constraint == "orders_productionorder_creation_key_key":
                return OrderResult(created=False, order=_same_order(
                    ProductionOrder.objects.get(creation_key=key), fingerprint, legacy_fingerprint))
            if constraint == "uniq_order_site_number":
                if generated and attempt < 3:
                    # A manual order/import can still claim the same number.
                    # Roll back the insert savepoint and choose the next one.
                    continue
                raise ApiError("An order with this number already exists at the site.",
                               code="order_number_exists", status_code=409) from exc
            raise
        return OrderResult(created=True, order=order)


def revise_order(*, actor: Actor, idempotency_key: str, order_id, quantity, reason: str
                 ) -> OrderResult:
    """Append one authorised plan revision. The original quantity stays."""
    _require_supervisor(actor, "You are not allowed to revise a planned quantity.")
    key = _check_key(idempotency_key)
    order_id = _uuid(order_id, "order")
    revised = _quantity(quantity, "quantity")
    why = _text(reason, "reason", 200)
    fingerprint = _fingerprint({
        "command": "revise_order", "user_id": str(actor.user.pk), "order_id": str(order_id),
        "quantity": revised, "reason": why,
    })
    try:
        with transaction.atomic():
            order = _lock_order(order_id)
            if order.production_cell_id and order.jobs.exists():
                raise ApiError("Quantity cannot be changed after the first pull.",
                               code="pull_flow_conflict", status_code=409)
            _lock_order_jobs(order.pk)
            stored = ProductionOrderRevision.objects.filter(idempotency_key=key).first()
            if stored is not None:
                return OrderResult(created=False, order=order,
                                   revision=_same_revision(stored, fingerprint))
            _reject_order_quantity(order, revised)
            revision = ProductionOrderRevision.objects.create(
                order=order, previous_quantity=order.current_planned_quantity, quantity=revised,
                reason=why, revised_by=actor.user, idempotency_key=key,
                request_fingerprint=fingerprint)
            order.current_planned_quantity = revised
            order.save(update_fields=["current_planned_quantity"])
    except IntegrityError as exc:
        mapped = _balance_error(exc)
        if mapped is None:
            raise
        raise mapped from exc
    return OrderResult(created=True, order=order, revision=revision)


def lock_order_for_job(order_id):
    """Lock an order before the job that points at it. Caller holds the transaction."""
    return _lock_order(order_id)


def lock_order_jobs(order_id):
    """Lock the order's jobs in id order, then their state rows."""
    return _lock_order_jobs(order_id)


def _lock_order(order_id):
    order = ProductionOrder.objects.select_for_update().filter(pk=order_id).first()
    if order is None:
        raise ApiError("Unknown production order.", code="not_found", status_code=404,
                       details={"field": "order"})
    return order


def _lock_order_jobs(order_id):
    job_ids = list(ProductionJob.objects.filter(order_id=order_id).order_by("pk")
                   .values_list("pk", flat=True))
    if not job_ids:
        return []
    list(ProductionJob.objects.select_for_update().filter(pk__in=job_ids).order_by("pk"))
    return list(JobState.objects.select_for_update().filter(job_id__in=job_ids).order_by("job_id"))


def _reject_order_quantity(order, quantity):
    if quantity == order.current_planned_quantity:
        raise ApiError("The planned quantity is already that value.", code="plan_unchanged",
                       status_code=400, details={"field": "quantity"})
    allocated, processed = allocated_and_processed(order.pk)
    if quantity < processed:
        raise ApiError("The planned quantity cannot be below the quantity already processed.",
                       code="plan_below_processed", status_code=409,
                       details={"processed": processed, "quantity": quantity})
    if quantity < allocated:
        raise ApiError("The planned quantity cannot be below the quantity already "
                       "allocated to jobs.",
                       code="plan_below_allocated", status_code=409,
                       details={"allocated": allocated, "quantity": quantity})


def _same_order(order, fingerprint, legacy_fingerprint=None):
    if (order.creation_fingerprint != fingerprint
            and (legacy_fingerprint is None or order.creation_fingerprint != legacy_fingerprint)):
        raise IdempotencyConflict(details={"order_id": str(order.id)})
    return order


def _same_revision(revision, fingerprint):
    if revision.request_fingerprint != fingerprint:
        raise IdempotencyConflict(details={"revision_id": str(revision.id)})
    return revision


def _balance_error(exc: IntegrityError):
    message = str(exc)
    if "already processed" in message:
        return ApiError("The planned quantity cannot be below the quantity already processed.",
                        code="plan_below_processed", status_code=409)
    if "already allocated" in message or "more than the order" in message:
        return ApiError("The planned quantity cannot be below the quantity already "
                        "allocated to jobs.",
                        code="plan_below_allocated", status_code=409)
    return None


def _require_supervisor(actor: Actor, message: str) -> None:
    if not isinstance(actor, Actor) or actor.method != SESSION_LOGIN:
        raise ApiError("Only a signed-in user can manage production orders.",
                       code="validation_error", status_code=400, details={"field": "actor_method"})
    user = actor.user
    if not getattr(user, "is_authenticated", False) or not getattr(user, "is_active", False):
        raise ApiError(message, code="permission_denied", status_code=403)
    if not actor.has_role("supervisor", "administrator"):
        raise ApiError(message, code="permission_denied", status_code=403)


def _product(product_id):
    product = Product.objects.filter(pk=_uuid(product_id, "product"), is_active=True).first()
    if product is None:
        raise ApiError("Unknown product.", code="not_found", status_code=404,
                       details={"field": "product"})
    return product


def _source(value):
    if value not in OrderSource.values:
        raise ApiError("Source must be MANUAL or SYSTEM.", code="validation_error",
                       status_code=400, details={"field": "source"})
    return value


def _quantity(value, field):
    if type(value) is not int or not 1 <= value <= _MAX_QUANTITY:
        raise ApiError("Quantity must be a whole number of at least 1.", code="validation_error",
                       status_code=400, details={"field": field})
    return value


def _priority(value):
    if type(value) is not int or not -1_000_000 <= value <= 1_000_000:
        raise ApiError("Priority must be a whole number.", code="validation_error",
                       status_code=400, details={"field": "priority"})
    return value


def _due_date(value):
    if value is None:
        return None
    if isinstance(value, datetime) or not isinstance(value, date):
        raise ApiError("The due date must be a date.", code="validation_error", status_code=400,
                       details={"field": "due_date"})
    return value


def _text(value, field, limit):
    if not isinstance(value, str) or any(ord(char) < 32 for char in value):
        raise ApiError("The value must be text.", code="validation_error", status_code=400,
                       details={"field": field})
    cleaned = value.strip()
    if not cleaned or len(cleaned) > limit:
        raise ApiError("The value is missing or too long.", code="validation_error",
                       status_code=400, details={"field": field})
    return cleaned


def _optional_text(value, field, limit):
    if value in (None, ""):
        return ""
    if not isinstance(value, str) or any(ord(char) < 32 for char in value) or len(value) > limit:
        raise ApiError("The value must be text.", code="validation_error", status_code=400,
                       details={"field": field})
    return value


def _uuid(value, field):
    import uuid
    if isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        raise ApiError(f"{field} must be an id.", code="validation_error", status_code=400,
                       details={"field": field}) from None
