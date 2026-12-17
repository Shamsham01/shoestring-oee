"""Preview and commit a schedule CSV onto production orders.

Preview writes nothing. Commit is one transaction for the whole file. Any invalid
row rejects the file. The natural key is the order number at the site. A second
commit of the same order updates plan fields and does not create another order.

A row that names an operation and a workstation creates or updates one not-started
job. The import does not start that job and does not write a production event.
A job that already has a production event keeps its product, operation, workstation,
processed quantity, and quality. The order quantity cannot fall below the quantity
already processed, or below the quantity already allocated when the job plan cannot
move. Cancelling an order does not delete its jobs.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime
from zoneinfo import ZoneInfo

from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.catalogue.csvimport import read_upload
from apps.core.errors import ApiError
from apps.events.models import ProductionEvent
from apps.jobs.actor import Actor
from apps.jobs.models import ProductionJob
from apps.jobs.services import _check_key, _fingerprint, create_job
from apps.masterdata.models import Operation, Product, Site, Station
from apps.orders.csvimport import file_name_of, parse_schedule
from apps.orders.models import OrderSource, OrderStatus, ProductionOrder, ScheduleImport
from apps.orders.services import revise_order

SAMPLE_LIMIT = 20
ERROR_SAMPLE_LIMIT = 100
COMMIT_MODE = "reject_file"
_NO_JOB = (
    "No planned job will be created. Operation and workstation were blank, "
    "and creating a job stays a separate action."
)
_HISTORY = (
    "This job already has production history. The import will not change its "
    "product, operation, workstation, processed quantity, or quality."
)


@dataclass
class _Change:
    row: object
    kind: str
    product: Product | None = None
    existing: ProductionOrder | None = None
    planned_start: datetime | None = None
    field_changes: list[str] = field(default_factory=list)
    job_action: str = "none"
    job: ProductionJob | None = None
    job_number: str = ""
    operation: Operation | None = None
    station: Station | None = None
    resize_job: bool = False
    marks_cancelled: bool = False


@dataclass
class _Plan:
    parsed: object
    changes: list[_Change] = field(default_factory=list)
    samples: dict = field(default_factory=lambda: {
        "new": [], "updates": [], "unchanged": [], "errors": [], "warnings": [],
    })
    created: int = 0
    updated: int = 0
    unchanged: int = 0
    jobs_created: int = 0
    jobs_updated: int = 0
    cancelled: int = 0
    warning_count: int = 0
    error_count: int = 0

    def as_counts(self):
        return {
            "commit_mode": COMMIT_MODE,
            "created": self.created,
            "updated": self.updated,
            "unchanged": self.unchanged,
            "jobs_created": self.jobs_created,
            "jobs_updated": self.jobs_updated,
            "cancelled": self.cancelled,
            "errors": self.error_count,
            "warnings": self.warning_count,
            "row_count": len(self.parsed.rows),
            "samples": self.samples,
            "committable": self.error_count == 0,
        }


def installation_site():
    ids = list(Site.objects.order_by("pk").values_list("pk", flat=True)[:2])
    if len(ids) > 1:
        raise ApiError(
            "This installation has more than one site. Schedule import stays off "
            "until only one site remains.",
            code="multiple_sites", status_code=409)
    if not ids:
        raise ApiError("There is no site to import into.", code="not_found", status_code=404)
    return Site.objects.get(pk=ids[0])


def _lock_site(site_id):
    key = int.from_bytes(site_id.bytes[:8], "big", signed=True)
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [key])


def _stable(prefix, *parts):
    digest = hashlib.sha256("\n".join(str(part) for part in parts).encode()).hexdigest()
    return f"{prefix}-{digest}"


def _sample(bucket, item, *, limit):
    if len(bucket) < limit:
        bucket.append(item)


def _resolve_start(raw, zone):
    if len(raw) == 10:
        day = datetime.strptime(raw, "%Y-%m-%d").date()
        return datetime(day.year, day.month, day.day, tzinfo=zone)
    parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=zone)
    return parsed


def _job_number(order_number, taken):
    base = order_number[:64]
    if base not in taken:
        return base
    suffix = "-" + hashlib.sha256(order_number.encode()).hexdigest()[:6]
    trimmed = order_number[:64 - len(suffix)] + suffix
    if trimmed not in taken:
        return trimmed
    return ""


def _totals(jobs):
    processed = 0
    allocated = 0
    for job in jobs:
        processed += job.state.processed_total
        allocated += job.state.current_planned_quantity
    return allocated, processed


def _covers_order(job, order):
    return job.state.current_planned_quantity == order.current_planned_quantity


def _same_place(job, operation, station):
    if job.operation_id != operation.pk:
        return False
    return job.station_id == station.pk


def _row_fields(row, start, *, changes=None, job_action="none", message=None):
    body = {
        "row": row.line,
        "order_number": row.order_number,
        "item_number": row.item_number,
        "planned_quantity": row.planned_quantity,
        "operation": row.operation or None,
        "workstation": row.workstation or None,
        "due_date": row.due_date.isoformat() if row.due_specified else None,
        "priority": row.priority if row.priority_specified else None,
        "planned_start": start.isoformat() if start is not None else None,
        "cancelled": row.cancelled,
        "job": job_action,
    }
    if changes is not None:
        body["changes"] = changes
    if message is not None:
        body["message"] = message
    return body


def _load_codes(model, site, codes):
    if not codes:
        return {}
    return {row.code: row for row in model.objects.filter(site=site, code__in=codes)}


def build_plan(site, parsed):
    plan = _Plan(parsed)
    for message in parsed.file_errors:
        _sample(plan.samples["errors"], {
            "row": None, "order_number": "", "item_number": "", "message": message,
        }, limit=ERROR_SAMPLE_LIMIT)
    if parsed.file_errors:
        plan.error_count = parsed.error_count
        return plan

    zone = ZoneInfo(site.time_zone)
    numbers = {row.order_number for row in parsed.rows if row.order_number}
    orders = {
        order.order_number: order
        for order in ProductionOrder.objects.filter(site=site, order_number__in=numbers)
        .select_related("product")
    }
    order_ids = [order.pk for order in orders.values()]
    jobs_by_order = {}
    all_jobs = list(
        ProductionJob.objects.filter(order_id__in=order_ids)
        .select_related("state", "operation", "station", "product")) if order_ids else []
    for job in all_jobs:
        jobs_by_order.setdefault(job.order_id, []).append(job)
    event_ids = set()
    if all_jobs:
        event_ids = set(ProductionEvent.objects.filter(
            job_id__in=[job.pk for job in all_jobs]).values_list("job_id", flat=True))
    products = _load_codes(
        Product, site, {row.item_number for row in parsed.rows if row.item_number})
    operations = _load_codes(
        Operation, site, {row.operation for row in parsed.rows if row.operation})
    stations = _load_codes(
        Station, site, {row.workstation for row in parsed.rows if row.workstation})
    taken = set(ProductionJob.objects.filter(site=site).values_list("job_number", flat=True))

    for row in parsed.rows:
        for message in row.errors:
            _sample(plan.samples["errors"], _row_fields(row, None, message=message),
                    limit=ERROR_SAMPLE_LIMIT)
        change = _classify(
            row, zone, orders.get(row.order_number), jobs_by_order, event_ids,
            products, operations, stations, taken)
        for message in row.warnings:
            plan.warning_count += 1
            _sample(plan.samples["warnings"], _row_fields(
                row, change.planned_start, message=message, job_action=change.job_action),
                limit=SAMPLE_LIMIT)
        for message in row.errors:
            if message not in [item.get("message") for item in plan.samples["errors"]
                               if item.get("row") == row.line]:
                _sample(plan.samples["errors"], _row_fields(
                    row, change.planned_start, message=message), limit=ERROR_SAMPLE_LIMIT)
        if row.errors:
            continue
        plan.changes.append(change)
        if change.job_number:
            taken.add(change.job_number)
        _count(plan, change)
    plan.error_count = parsed.error_count
    return plan


def _classify(row, zone, existing, jobs_by_order, event_ids, products, operations, stations,
              taken):
    change = _Change(row=row, kind="invalid", existing=existing)
    if row.planned_start and not any(error.startswith("Planned start") for error in row.errors):
        change.planned_start = _resolve_start(row.planned_start, zone)
    if row.errors and not row.order_number:
        return change

    product = products.get(row.item_number) if row.item_number else None
    change.product = product
    if row.item_number and product is None:
        row.errors.append(f"Unknown item number {row.item_number}.")
    elif product is not None and existing is not None and existing.product_id != product.pk:
        row.errors.append(
            f"Order {row.order_number} is already for item {existing.product.code}, "
            f"not {row.item_number}.")
    elif product is not None and existing is None and not product.is_active:
        row.errors.append(f"Item {row.item_number} is inactive.")

    if existing is not None and existing.production_cell_id:
        row.errors.append("Manage this pull order in the cell schedule instead.")
    order_jobs = [] if existing is None else list(jobs_by_order.get(existing.pk, []))
    operation = None
    station = None
    if row.operation and row.workstation:
        operation = operations.get(row.operation)
        station = stations.get(row.workstation)
        if operation is None:
            row.errors.append(f"Unknown operation {row.operation}.")
        if station is None:
            row.errors.append(f"Unknown workstation {row.workstation}.")
        change.operation = operation
        if station is not None and station.is_pull_step:
            row.errors.append("A pull workstation is fed by its cell schedule, not this import.")
        change.station = station

    protected = None
    if len(order_jobs) == 1 and order_jobs[0].pk in event_ids:
        protected = order_jobs[0]
    if protected is not None and operation is not None and station is not None:
        if not _same_place(protected, operation, station):
            row.errors.append(f"Job {protected.job_number}: {_HISTORY}")

    resize = False
    if (existing is not None and len(order_jobs) == 1 and protected is None
            and _covers_order(order_jobs[0], existing)):
        resize = True

    if (existing is not None and row.planned_quantity is not None
            and row.planned_quantity != existing.current_planned_quantity):
        allocated, processed = _totals(order_jobs)
        if row.planned_quantity < processed:
            row.errors.append(
                "The planned quantity cannot be below the quantity already processed "
                f"({processed}).")
        elif not resize and row.planned_quantity < allocated:
            row.errors.append(
                "The planned quantity cannot be below the quantity already allocated "
                f"to jobs ({allocated}).")

    if row.errors:
        return change

    change.resize_job = (
        resize and row.planned_quantity != existing.current_planned_quantity)
    change.job = order_jobs[0] if len(order_jobs) == 1 else None
    _decide_job(change, order_jobs, protected, operation, station, taken)
    _decide_fields(change, existing)
    if change.kind == "create":
        change.marks_cancelled = row.cancelled is True
    elif existing is not None and "status" in change.field_changes and row.cancelled is True:
        change.marks_cancelled = True
    if change.marks_cancelled:
        row.warnings.append("The order will be cancelled. Linked jobs are not deleted.")
    return change


def _decide_job(change, order_jobs, protected, operation, station, taken):
    row = change.row
    if not row.operation:
        change.job_action = "none"
        if not order_jobs:
            row.warnings.append(_NO_JOB)
        return
    if operation is None or station is None:
        return
    if len(order_jobs) > 1:
        change.job_action = "none"
        row.warnings.append("This order has more than one job. Those jobs are left unchanged.")
        return
    if protected is not None:
        change.job_action = "none"
        if row.planned_quantity != change.existing.current_planned_quantity:
            row.warnings.append(
                "The order plan will change. The job that already has production history "
                "keeps its product, operation, processed quantity, and quality.")
        return
    if len(order_jobs) == 1:
        job = order_jobs[0]
        moving = not _same_place(job, operation, station)
        if moving and not operation.is_active:
            row.errors.append(f"Operation {row.operation} is inactive.")
        if moving and not station.is_active:
            row.errors.append(f"Workstation {row.workstation} is inactive.")
        if moving or change.resize_job:
            change.job_action = "update"
        elif (job.state.current_planned_quantity != change.existing.current_planned_quantity
              and row.planned_quantity != change.existing.current_planned_quantity):
            row.warnings.append(
                "The existing job plan was left unchanged because it does not cover "
                "the whole order.")
        return
    if not operation.is_active:
        row.errors.append(f"Operation {row.operation} is inactive.")
    if not station.is_active:
        row.errors.append(f"Workstation {row.workstation} is inactive.")
    number = _job_number(row.order_number, taken)
    if not number:
        row.errors.append(
            f"A job number for order {row.order_number} is already used at this site.")
        return
    change.job_action = "create"
    change.job_number = number


def _decide_fields(change, existing):
    row = change.row
    if row.errors:
        change.kind = "invalid"
        return
    if existing is None:
        change.kind = "create"
        return
    if row.due_specified and row.due_date != existing.due_date:
        change.field_changes.append("due_date")
    if row.priority_specified and row.priority != existing.priority:
        change.field_changes.append("priority")
    if row.planned_start and change.planned_start != existing.planned_start:
        change.field_changes.append("planned_start")
    if row.cancelled is True and existing.status != OrderStatus.CANCELLED:
        change.field_changes.append("status")
    elif row.cancelled is False and existing.status != OrderStatus.OPEN:
        change.field_changes.append("status")
    if row.planned_quantity != existing.current_planned_quantity:
        change.field_changes.append("planned_quantity")
    if change.field_changes or change.job_action in {"create", "update"}:
        change.kind = "update"
    else:
        change.kind = "unchanged"


def _count(plan, change):
    row = change.row
    if change.kind == "create":
        plan.created += 1
        _sample(plan.samples["new"], _row_fields(
            row, change.planned_start, job_action=change.job_action), limit=SAMPLE_LIMIT)
    elif change.kind == "update":
        plan.updated += 1
        _sample(plan.samples["updates"], _row_fields(
            row, change.planned_start, changes=change.field_changes,
            job_action=change.job_action), limit=SAMPLE_LIMIT)
    else:
        plan.unchanged += 1
        _sample(plan.samples["unchanged"], _row_fields(
            row, change.planned_start, job_action=change.job_action), limit=SAMPLE_LIMIT)
    if change.job_action == "create":
        plan.jobs_created += 1
    elif change.job_action == "update":
        plan.jobs_updated += 1
    if change.marks_cancelled:
        plan.cancelled += 1


def _payload(plan, checksum, file_name, audit=None, replay=False):
    body = {
        "file_name": file_name,
        "checksum": checksum,
        "replayed": replay,
        **plan.as_counts(),
    }
    if audit is not None:
        body.update({
            "id": str(audit.id),
            "status": audit.status,
            "started_at": audit.started_at.isoformat(),
            "finished_at": audit.finished_at.isoformat(),
            "imported_by": audit.imported_by.username,
        })
    return body


def _stored_payload(audit, replay):
    summary = audit.summary or {}
    return {
        "id": str(audit.id),
        "file_name": audit.file_name,
        "checksum": audit.checksum,
        "status": audit.status,
        "started_at": audit.started_at.isoformat(),
        "finished_at": audit.finished_at.isoformat(),
        "imported_by": audit.imported_by.username,
        "commit_mode": summary.get("commit_mode", COMMIT_MODE),
        "created": audit.created_count,
        "updated": audit.updated_count,
        "unchanged": audit.unchanged_count,
        "jobs_created": audit.jobs_created_count,
        "jobs_updated": audit.jobs_updated_count,
        "cancelled": audit.cancelled_count,
        "errors": audit.error_count,
        "warnings": audit.warning_count,
        "row_count": summary.get("row_count", 0),
        "samples": summary.get("samples") or {
            "new": [], "updates": [], "unchanged": [], "errors": [], "warnings": [],
        },
        "committable": audit.status == "completed",
        "replayed": replay,
    }


def preview_schedule(*, uploaded):
    site = installation_site()
    raw, checksum = read_upload(uploaded)
    parsed = parse_schedule(raw, file_name_of(uploaded))
    plan = build_plan(site, parsed)
    return _payload(plan, checksum, parsed.file_name)


def commit_schedule(*, user, uploaded, idempotency_key):
    key = _check_key(idempotency_key)
    site = installation_site()
    raw, checksum = read_upload(uploaded)
    file_name = file_name_of(uploaded)
    started = timezone.now()
    try:
        with transaction.atomic():
            _lock_site(site.pk)
            existing = ScheduleImport.objects.filter(idempotency_key=key).first()
            if existing is not None:
                if existing.checksum != checksum:
                    raise ApiError(
                        "This idempotency key was already used for a different file.",
                        code="idempotency_conflict", status_code=409,
                        details={"field": "Idempotency-Key"})
                return _stored_payload(existing, replay=True), existing.status
            parsed = parse_schedule(raw, file_name)
            plan = build_plan(site, parsed)
            finished = timezone.now()
            status = "completed" if plan.error_count == 0 else "rejected"
            audit = ScheduleImport.objects.create(
                site=site,
                file_name=file_name,
                checksum=checksum,
                imported_by=user,
                idempotency_key=key,
                started_at=started,
                finished_at=finished,
                status=status,
                created_count=plan.created,
                updated_count=plan.updated,
                unchanged_count=plan.unchanged,
                jobs_created_count=plan.jobs_created,
                jobs_updated_count=plan.jobs_updated,
                cancelled_count=plan.cancelled,
                error_count=plan.error_count,
                warning_count=plan.warning_count,
                summary={
                    "samples": plan.samples,
                    "row_count": len(parsed.rows),
                    "commit_mode": COMMIT_MODE,
                },
            )
            if status == "completed":
                _apply(site, plan, user, key)
            return _payload(plan, checksum, file_name, audit, replay=False), status
    except IntegrityError as exc:
        existing = ScheduleImport.objects.filter(idempotency_key=key).first()
        if existing is None:
            raise
        if existing.checksum != checksum:
            raise ApiError(
                "This idempotency key was already used for a different file.",
                code="idempotency_conflict", status_code=409,
                details={"field": "Idempotency-Key"}) from exc
        return _stored_payload(existing, replay=True), existing.status


def _apply(site, plan, user, import_key):
    actor = Actor(user)
    for change in plan.changes:
        if change.kind == "create":
            order = _insert_order(site, change, user)
            if change.job_action == "create":
                _insert_job(actor, order, change)
        elif change.kind == "update":
            _update_order(change, actor, import_key)


def _insert_order(site, change, user):
    row = change.row
    status = OrderStatus.CANCELLED if row.cancelled else OrderStatus.OPEN
    return ProductionOrder.objects.create(
        site=site,
        order_number=row.order_number,
        product=change.product,
        planned_quantity=row.planned_quantity,
        current_planned_quantity=row.planned_quantity,
        status=status,
        source=OrderSource.SYSTEM,
        due_date=row.due_date if row.due_specified else None,
        planned_start=change.planned_start if row.planned_start else None,
        priority=row.priority if row.priority_specified else 0,
        created_by=user,
        creation_key=_stable("schedord", site.pk, row.order_number),
        creation_fingerprint=_fingerprint({
            "command": "schedule_import_order",
            "order_number": row.order_number,
            "product_id": str(change.product.pk),
            "planned_quantity": row.planned_quantity,
        }),
    )


def _update_order(change, actor, import_key):
    row = change.row
    order = ProductionOrder.objects.select_for_update().get(pk=change.existing.pk)
    fields = []
    if "due_date" in change.field_changes:
        order.due_date = row.due_date
        fields.append("due_date")
    if "priority" in change.field_changes:
        order.priority = row.priority
        fields.append("priority")
    if "planned_start" in change.field_changes:
        order.planned_start = change.planned_start
        fields.append("planned_start")
    if "status" in change.field_changes:
        order.status = (OrderStatus.CANCELLED if row.cancelled else OrderStatus.OPEN)
        fields.append("status")
    if fields:
        order.save(update_fields=fields)
    new_qty = row.planned_quantity
    if new_qty != order.current_planned_quantity:
        if change.resize_job and new_qty < order.current_planned_quantity:
            _set_job_plan(change.job, new_qty)
            _revise(actor, order, new_qty, import_key)
        else:
            _revise(actor, order, new_qty, import_key)
            if change.resize_job:
                _set_job_plan(change.job, new_qty)
    if change.job_action == "create":
        _insert_job(actor, order, change)
    elif change.job_action == "update":
        _move_job(change)


def _revise(actor, order, quantity, import_key):
    revise_order(
        actor=actor,
        idempotency_key=_stable("schedrev", import_key, order.order_number),
        order_id=order.pk,
        quantity=quantity,
        reason="Schedule import",
    )


def _set_job_plan(job, quantity):
    if job.planned_quantity == quantity:
        return
    job.planned_quantity = quantity
    job.save(update_fields=["planned_quantity", "updated_at"])


def _move_job(change):
    job = change.job
    fields = []
    if job.operation_id != change.operation.pk:
        job.operation = change.operation
        fields.append("operation")
    if job.station_id != change.station.pk:
        job.station = change.station
        job.cell_id = change.station.cell_id
        fields.extend(["station", "cell"])
    if fields:
        fields.append("updated_at")
        job.save(update_fields=fields)


def _insert_job(actor, order, change):
    create_job(
        actor=actor,
        idempotency_key=_stable("schedjob", order.pk),
        site_id=order.site_id,
        job_number=change.job_number,
        product_id=order.product_id,
        operation_id=change.operation.pk,
        station_id=change.station.pk,
        cell_id=change.station.cell_id,
        quantity_mode=order.product.quantity_mode,
        planned_quantity=change.row.planned_quantity,
        order_id=order.pk,
    )
