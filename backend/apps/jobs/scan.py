"""Resolve a scan, then create one job from it.

The idempotency key is the scan text plus the resolved item or order. It is
not the operator's click count. While that scan has an open job, a repeat
selects the job and does not start it again. Creating for the operator's
schedule can leave the new job not started.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field

from django.db import connection, transaction
from django.db.models import Q

from apps.core.errors import ApiError
from apps.jobs.models import JobStatus, ProductionJob
from apps.jobs.services import (
    _invalid,
    _master,
    _require_actor,
    _require_creator,
    _require_production,
    _uuid,
    create_job,
    start_job,
)
from apps.masterdata.models import Operation, Product, Station
from apps.orders.models import ProductionOrder
from apps.orders.quantities import allocated_and_processed

_OPEN = (JobStatus.NOT_STARTED, JobStatus.IN_PROGRESS, JobStatus.SUSPENDED)
_HERE = "This scan already has an open job at this workstation."


@dataclass
class ResolvedScan:
    outcome: str
    message: str
    code: str
    job: ProductionJob | None = None
    product: Product | None = None
    order: ProductionOrder | None = None
    choices: list = field(default_factory=list)
    operation: Operation | None = None
    operations: list = field(default_factory=list)
    quantity_mode: str | None = None
    suggested_quantity: int | None = None
    can_create: bool = False


@dataclass
class ScanCommand:
    outcome: str
    message: str
    created: bool
    started: bool
    job: ProductionJob
    session: object
    events: tuple


def resolve_scan(*, code: str, station_id) -> ResolvedScan:
    """Read-only. A job number wins. Otherwise an item, an order, or neither."""
    text = _code(code)
    station = _station(station_id)
    if station.is_pull_step:
        job = ProductionJob.objects.filter(
            station=station, step_sequence=station.step_sequence, state__status__in=_OPEN,
        ).filter(Q(job_number__iexact=text) | Q(order__order_number__iexact=text)).first()
        return ResolvedScan(
            outcome="job" if job else "none", job=job, code=text, can_create=False,
            message="Use the pull queue for this workstation.")
    jobs = list(ProductionJob.objects.filter(
        job_number=text, step_sequence__isnull=True).select_related(
        "state", "state__current_session", "product", "operation", "station",
        "quality_policy")[:2])
    if len(jobs) > 1:
        raise ApiError("More than one job has that number.", code="validation_error",
                       status_code=400, details={"field": "code"})
    products = _products(station.site_id, text)
    orders = _orders(station.site_id, text)
    if len(jobs) == 1:
        named = jobs[0]
        scanned = _scan_match(text, named.scan_identity, products, orders)
        if scanned is None:
            return ResolvedScan(
                outcome="job", message="", code=text, job=named, can_create=False)
        product, order = scanned
        if named.state.status in _OPEN:
            return _item_scan(text, station, product, order)
        if named.state.status != JobStatus.COMPLETED:
            return ResolvedScan(
                outcome="job", message="", code=text, job=named, can_create=False)
    if len(products) + len(orders) > 1:
        return ResolvedScan(
            outcome="choose",
            message="That code matches more than one record. Choose one.",
            code=text, choices=[_choice(row) for row in (*products, *orders)],
            can_create=False)
    if len(products) == 1:
        return _item_scan(text, station, products[0], order=None)
    if len(orders) == 1:
        return _item_scan(text, station, orders[0].product, order=orders[0])
    operation, operations = _infer_operation(station.site_id, None, station.pk)
    return ResolvedScan(
        outcome="none",
        message=f"Nothing matches {text}. Choose the product from the catalogue.",
        code=text, operation=operation, operations=operations, can_create=False)


def create_and_start_from_scan(*, actor, code: str, station_id, target: str,
                               product_id=None, order_id=None, planned_quantity=None,
                               operation_id=None) -> ScanCommand:
    """Create the job for this scan and start it, unless that scan is already open."""
    return create_from_scan(
        actor=actor, code=code, station_id=station_id, target=target,
        product_id=product_id, order_id=order_id, planned_quantity=planned_quantity,
        operation_id=operation_id, start=True)


def create_from_scan(*, actor, code: str, station_id, target: str,
                     product_id=None, order_id=None, planned_quantity=None,
                     operation_id=None, start: bool = True) -> ScanCommand:
    """Create the job for this scan. Start it only when ``start`` is true.

    A repeat while that scan has an open job selects the job and does not start
    it again. ``start`` false leaves a new job not started.
    """
    _require_actor(actor)
    _require_creator(actor)
    _require_production(actor)
    text = _code(code)
    if target not in {"item", "order"}:
        raise _invalid("Choose an item or an order.", field="target")
    station = _station(station_id)
    if station.is_pull_step:
        raise ApiError("Start a pull-cell job from its workstation's pull queue.",
                       code="pull_queue_required", status_code=409)
    product, order = _checked_target(
        station.site_id, text, target, product_id, order_id)
    mode = product.quantity_mode
    if mode == "BATCH":
        if type(planned_quantity) is not int:
            raise _invalid("Enter the batch quantity.", field="planned_quantity")
        quantity = planned_quantity
    else:
        quantity = planned_quantity if type(planned_quantity) is int else None
    operation = _chosen_operation(station, product, operation_id)
    kind = "order" if order is not None else "item"
    target_id = order.pk if order is not None else product.pk
    identity = _identity(text, kind, target_id)
    with transaction.atomic():
        _lock_identity(identity)
        existing = _open_job(identity)
        if existing is not None:
            return _selected(existing, station)
        named = ProductionJob.objects.filter(
            site_id=station.site_id, job_number=text).only("scan_identity").first()
        if named is not None and named.scan_identity != identity:
            raise ApiError("That scan is an existing job.", code="validation_error",
                           status_code=400, details={"field": "code"})
        number = _job_number(station.site_id, text)
        creation_key = _creation_key(identity)
        cell_id = station.cell_id if getattr(station.cell, "is_active", False) else None
        created = create_job(
            actor=actor, idempotency_key=creation_key, site_id=station.site_id,
            job_number=number, product_id=product.pk, operation_id=operation.pk,
            station_id=station.pk, cell_id=cell_id, quantity_mode=mode,
            planned_quantity=quantity, order_id=None if order is None else order.pk,
            scan_identity=identity)
        job = ProductionJob.objects.select_related(
            "state", "state__current_session", "station").get(pk=created.job.pk)
        if not created.created or job.state.status != JobStatus.NOT_STARTED:
            if job.state.status == JobStatus.COMPLETED:
                raise ApiError(
                    "This scan already finished a job and could not open another.",
                    code="validation_error", status_code=409, details={"field": "code"})
            return _selected(job, station)
        if not start:
            return ScanCommand(
                outcome="created", message="", created=True, started=False,
                job=job, session=None, events=created.events)
        started = start_job(
            actor=actor, idempotency_key=f"{creation_key}:s", job_id=job.pk,
            station_id=station.pk, trigger="SCAN")
    return ScanCommand(
        outcome="created", message="", created=True, started=True,
        job=started.job, session=started.session, events=started.events)


def _item_scan(code, station, product, order):
    kind = "order" if order is not None else "item"
    target_id = order.pk if order is not None else product.pk
    existing = _open_job(_identity(code, kind, target_id))
    operation, operations = _infer_operation(station.site_id, product.pk, station.pk)
    remaining = None if order is None else _remaining(order)
    blocked = order is not None and remaining < 1
    mode = product.quantity_mode
    suggested = None
    if not blocked:
        if mode == "SINGLE_UNIT":
            suggested = 1
        elif remaining is not None and remaining > 0:
            suggested = remaining
        elif mode == "BATCH":
            suggested = 1
    if existing is not None:
        return ResolvedScan(
            outcome="already_open", message=_open_message(existing, station), code=code,
            job=existing, product=product, order=order, operation=operation,
            operations=operations, quantity_mode=mode, suggested_quantity=suggested,
            can_create=False)
    message = ""
    if blocked:
        message = "This order has no quantity left to plan."
    return ResolvedScan(
        outcome="order" if order is not None else "item", message=message, code=code,
        product=product, order=order, operation=operation, operations=operations,
        quantity_mode=mode, suggested_quantity=suggested, can_create=not blocked)


def _checked_target(site_id, code, target, product_id, order_id):
    products = _products(site_id, code)
    orders = _orders(site_id, code)
    if target == "order":
        if order_id is None:
            raise _invalid("Choose the order.", field="order")
        order = (ProductionOrder.objects.filter(pk=_uuid(order_id, "order"), site_id=site_id)
                 .select_related("product").first())
        if order is None or not order.product.is_active:
            raise ApiError("Unknown production order.", code="not_found", status_code=404,
                           details={"field": "order"})
        if not any(row.pk == order.pk for row in orders):
            raise ApiError("That scan is not this order.", code="validation_error",
                           status_code=400, details={"field": "order"})
        if _remaining(order) < 1:
            raise ApiError("This order has no quantity left to plan.",
                           code="plan_exceeds_order", status_code=409, details={"field": "order"})
        return order.product, order
    if product_id is None:
        raise _invalid("Choose the product.", field="product")
    product = Product.objects.filter(
        pk=_uuid(product_id, "product"), site_id=site_id, is_active=True).first()
    if product is None:
        raise ApiError("Unknown product.", code="not_found", status_code=404,
                       details={"field": "product"})
    if orders and not products:
        raise ApiError("That scan is an order.", code="validation_error",
                       status_code=400, details={"field": "product"})
    if products and not any(row.pk == product.pk for row in products):
        raise ApiError("That scan is a different item.", code="validation_error",
                       status_code=400, details={"field": "product"})
    return product, None


def _chosen_operation(station, product, operation_id):
    if operation_id:
        operation = _master(Operation, _uuid(operation_id, "operation"), "operation")
        if operation.site_id != station.site_id:
            raise ApiError("The job's records are not all at one site.", code="site_mismatch",
                           status_code=409, details={"field": "operation"})
        return operation
    operation, operations = _infer_operation(station.site_id, product.pk, station.pk)
    if operation is None:
        if not operations:
            raise ApiError("No operation is set up. Ask a supervisor.", code="not_found",
                           status_code=404, details={"field": "operation"})
        raise _invalid("Choose the operation.", field="operation")
    return operation


def _infer_operation(site_id, product_id, station_id):
    if product_id is not None:
        latest = (ProductionJob.objects.filter(
            site_id=site_id, product_id=product_id, operation__is_active=True)
            .select_related("operation").order_by("-created_at").first())
        if latest is not None:
            return latest.operation, []
    at_station = (ProductionJob.objects.filter(
        station_id=station_id, operation__is_active=True)
        .select_related("operation").order_by("-created_at").first())
    if at_station is not None:
        return at_station.operation, []
    operations = list(Operation.objects.filter(site_id=site_id, is_active=True).order_by("code"))
    if len(operations) == 1:
        return operations[0], []
    return None, operations


def _scan_match(code, identity, products, orders):
    """The item or order this job was created from, when the scan is that same code."""
    if not identity:
        return None
    for product in products:
        if identity == _identity(code, "item", product.pk):
            return product, None
    for order in orders:
        if identity == _identity(code, "order", order.pk):
            return order.product, order
    return None


def _products(site_id, code):
    return list(Product.objects.filter(site_id=site_id, is_active=True).filter(
        Q(code__iexact=code) | (Q(barcode__iexact=code) & ~Q(barcode=""))
    ).order_by("code")[:3])


def _orders(site_id, code):
    return list(ProductionOrder.objects.filter(
        site_id=site_id, order_number__iexact=code, production_cell__isnull=True)
                .select_related("product").order_by("order_number")[:3])


def _open_job(identity):
    return (ProductionJob.objects.filter(
        scan_identity=identity, state__status__in=_OPEN, step_sequence__isnull=True)
            .select_related("state", "state__current_session", "station", "product",
                            "operation", "quality_policy")
            .order_by("created_at").first())


def _selected(job, station):
    session = job.state.current_session
    return ScanCommand(
        outcome="already_open", message=_open_message(job, station),
        created=False, started=False, job=job, session=session, events=())


def _open_message(job, station):
    if job.station_id == station.pk:
        return _HERE
    where = job.station.name if job.station_id else "another workstation"
    return f"This scan already has an open job at {where}. It was not created again."


def _remaining(order):
    allocated, _processed = allocated_and_processed(order.pk)
    return order.current_planned_quantity - allocated


def _identity(code, kind, target_id):
    return f"{code.casefold()}|{kind}|{target_id}"


def _creation_key(identity):
    base = "scan-" + hashlib.sha256(identity.encode()).hexdigest()[:32]
    completed = ProductionJob.objects.filter(
        scan_identity=identity, state__status=JobStatus.COMPLETED).count()
    if completed == 0:
        return base
    return f"{base}-{completed + 1}"


def _job_number(site_id, seed):
    raw = re.sub(r"[^A-Za-z0-9._-]+", "-", seed.strip()).strip("-") or "JOB"
    raw = raw[:64]
    for number in range(1, 1001):
        if number == 1:
            candidate = raw
        else:
            suffix = f"-{number}"
            candidate = f"{raw[:64 - len(suffix)]}{suffix}"
        if not ProductionJob.objects.filter(site_id=site_id, job_number=candidate).exists():
            return candidate
    raise ApiError("Could not allocate a job number.", code="validation_error", status_code=409)


def _lock_identity(identity):
    digest = hashlib.sha256(identity.encode()).digest()
    key_one = int.from_bytes(digest[:4], "big", signed=True)
    key_two = int.from_bytes(digest[4:8], "big", signed=True)
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s, %s)", [key_one, key_two])


def _choice(row):
    if isinstance(row, ProductionOrder):
        return {
            "kind": "order", "id": row.pk, "code": row.order_number,
            "name": row.product.name, "quantity_mode": row.product.quantity_mode,
            "product": row.product_id,
        }
    return {
        "kind": "item", "id": row.pk, "code": row.code, "name": row.name,
        "quantity_mode": row.quantity_mode, "product": row.pk,
    }


def _code(value):
    from apps.masterdata.item_codes import require_item_code

    return require_item_code(value, field="code")


def _station(station_id):
    station = Station.objects.filter(
        pk=_uuid(station_id, "station"), is_active=True,
    ).select_related("cell", "production_cell").first()
    if station is None:
        raise ApiError("Unknown workstation.", code="not_found", status_code=404,
                       details={"field": "station"})
    return station
