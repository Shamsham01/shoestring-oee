"""Linear, incremental cell flow. Every credit/spend is serialized on the order."""

import hashlib
from collections import defaultdict

from django.db import transaction
from django.db.models import Case, Exists, F, IntegerField, OuterRef, When
from django.db.models.functions import Coalesce

from apps.core.errors import ApiError
from apps.events.models import EventType
from apps.jobs.limits import production_limits
from apps.jobs.models import JobStatus, ProductionJob
from apps.jobs.services import (
    _check_key,
    _committed_replay,
    _invalid,
    _request_fingerprint,
    _require_production,
    create_job,
    start_job,
)
from apps.masterdata.models import ProductionCell, Station
from apps.orders.models import OrderStatus, ProductionOrder
from apps.orders.quantities import _accepted_and_scrap
from apps.orders.references import next_reference
from apps.quality.policy import GOOD_BY_DEFAULT


def conflict(message, code="pull_flow_conflict", **details):
    raise ApiError(message, code=code, status_code=409, details=details or None)


def lock_for_job(job_id):
    """Order lock precedes station/job locks, including for quality changes."""
    order_id = ProductionJob.objects.filter(
        pk=job_id, step_sequence__isnull=False).values_list("order_id", flat=True).first()
    if order_id is None:
        return None
    return ProductionOrder.objects.select_for_update(no_key=True).get(pk=order_id)


def _steps(cell):
    return list(cell.stations.filter(is_active=True).order_by("step_sequence", "id"))


def route(cell):
    steps = _steps(cell)
    if (not steps or [row.step_sequence for row in steps] != list(range(1, len(steps) + 1))
            or any(row.is_output_station != (i == len(steps)) for i, row in enumerate(steps, 1))):
        conflict("Configure consecutive steps starting at 1 and mark only the last step as output.",
                 "pull_route_incomplete")
    return steps


def _ref(row):
    return {"id": row.pk, "code": row.code, "name": row.name}


def _station_ref(row):
    return {**_ref(row), "step_sequence": row.step_sequence}


def station_for(station_id, site):
    row = Station.objects.select_related("production_cell").filter(
        pk=station_id, site=site, is_active=True, production_cell__is_active=True,
        production_cell__flow_mode=ProductionCell.FlowMode.PULL).first()
    if row is None:
        raise ApiError("Unknown pull workstation.", code="not_found", status_code=404)
    return row


def cell_for(cell_id, site, *, lock=False):
    rows = ProductionCell.objects.filter(
        pk=cell_id, site=site, area__is_active=True, is_active=True,
        flow_mode=ProductionCell.FlowMode.PULL)
    if lock:
        rows = rows.select_for_update(of=("self",), no_key=True)
    cell = rows.first()
    if cell is None:
        raise ApiError("Unknown pull cell.", code="not_found", status_code=404)
    return cell


def step_jobs(order_ids):
    return ProductionJob.objects.filter(
        order_id__in=order_ids, step_sequence__isnull=False,
    ).select_related("state", "quality", "quality_policy")


def quantities(job):
    if job is None:
        return (0, 0, 0)
    good, scrap = _accepted_and_scrap(job, job.state)
    # Good-by-default reports pending rework separately; it is not released as WIP.
    quality = getattr(job, "quality", None)
    if quality is not None:
        pending_rework = quality.rework_required - quality.rework_accepted - quality.rework_scrap
        good = min(good, job.state.processed_total - scrap - pending_rework)
    return job.state.processed_total, max(0, good), scrap


def _available(order, number, by_step):
    processed = quantities(by_step.get(number))[0]
    if number == 1:
        # Each scrapped part leaves the flow exactly once. Pending inspection,
        # pending rework and good WIP already in the cell do not free capacity.
        losses = sum(quantities(job)[2] for job in by_step.values())
        return max(0, order.current_planned_quantity + losses - processed)
    return max(0, quantities(by_step.get(number - 1))[1] - processed)


def _can_resume(job):
    return job is not None and job.state.status == JobStatus.SUSPENDED


def _can_reopen_to_close(order, number, by_step):
    """Legacy UI hint; this does not govern whether a step can resume."""
    job = by_step.get(number)
    if not _can_resume(job):
        return False
    if number == 1:
        return _available(order, number, by_step) == 0
    upstream = by_step.get(number - 1)
    return bool(upstream and upstream.state.status == JobStatus.COMPLETED
                and 0 < quantities(job)[0] == quantities(upstream)[1])


def _order_ref(order):
    return {
        "id": order.pk, "order_number": order.order_number,
        "product_id": order.product_id, "product_code": order.product.code,
        "product_name": order.product.name, "operation_id": order.flow_operation_id,
        "planned_quantity": order.current_planned_quantity, "priority": order.priority,
        "status": order.status,
    }


def scheduled_orders(cell, steps, *, resume_step=None):
    """Active schedule rows and their step jobs, loaded in two queries."""
    # Filter fulfilled final steps in SQL so an accumulating order history
    # doesn't get loaded on each poll. This is the good-count rule in quantities():
    # default-good subtracts first-pass scrap and unaccepted rework;
    # explicit inspection counts accepted dispositions only.
    def count(field):
        return Coalesce(f"quality__{field}", 0, output_field=IntegerField())

    finished = ProductionJob.objects.filter(
        order_id=OuterRef("pk"), step_sequence=len(steps), state__status=JobStatus.COMPLETED,
    ).alias(accepted=Case(
        When(quality_policy__code=GOOD_BY_DEFAULT, then=(
            F("state__processed_total") - count("first_pass_scrap")
            - count("rework_required") + count("rework_accepted")
        )),
        default=count("first_pass_good") + count("rework_accepted"),
        output_field=IntegerField(),
    )).filter(accepted__gte=OuterRef("current_planned_quantity"))
    visible = ~Exists(finished)
    if resume_step is not None:
        # A fulfilled order is no longer new work, but an already-suspended
        # upstream step must remain reachable for the operator to close it.
        suspended = ProductionJob.objects.filter(
            order_id=OuterRef("pk"), step_sequence=resume_step,
            state__status=JobStatus.SUSPENDED,
        )
        visible |= Exists(suspended)
    orders = list(cell.orders.filter(visible, status=OrderStatus.OPEN)
                  .select_related("product").order_by("-priority", "created_at", "id"))
    by_order = defaultdict(dict)
    for job in step_jobs([order.pk for order in orders]):
        by_order[job.order_id][job.step_sequence] = job
    return orders, by_order


def board(cell, number=None):
    steps = route(cell)
    orders, by_order = scheduled_orders(cell, steps, resume_step=number)
    links = [{"from": _station_ref(left), "to": _station_ref(right), "available_quantity": 0}
             for left, right in zip(steps, steps[1:], strict=False)]
    items = []
    for order in orders:
        by_step = by_order[order.pk]
        if number is None:
            wip = [_available(order, step.step_sequence, by_step) for step in steps[1:]]
            items.append({**_order_ref(order), "wip": wip})
        else:
            job = by_step.get(number)
            available = _available(order, number, by_step)
            if available or (job is not None and job.state.status not in
                             {JobStatus.COMPLETED, JobStatus.NOT_STARTED}):
                items.append({
                    **_order_ref(order), "job_id": None if job is None else job.pk,
                    "job_number": None if job is None else job.job_number,
                    "step_sequence": number,
                    "step_processed": quantities(job)[0], "available_quantity": available,
                    "can_resume": _can_resume(job),
                    "can_reopen_to_close": _can_reopen_to_close(order, number, by_step),
                    "can_make_up": available > 0 and job is not None
                    and job.state.status == JobStatus.COMPLETED,
                    "status": order.status if job is None else job.state.status,
                })
        for i, link in enumerate(links, 2):
            link["available_quantity"] += _available(order, i, by_step)
    result = {"production_cell": _ref(cell), "steps": [_station_ref(row) for row in steps],
              "links": links, "items": items}
    if number is not None:
        result["station"] = _station_ref(steps[number - 1])
        result["upstream"] = _station_ref(steps[number - 2]) if number > 1 else None
    return result


@transaction.atomic
def pull(*, actor, station, order_id, key, join=True):
    _require_production(actor)
    # A fixed-length key leaves room for the production command's event suffix.
    key = "pull-start:" + hashlib.sha256(_check_key(key).encode()).hexdigest()[:40]
    order = ProductionOrder.objects.select_for_update(of=("self",), no_key=True).filter(
        pk=order_id, production_cell_id=station.production_cell_id, site_id=station.site_id,
    ).select_related("product").first()
    if order is None:
        raise ApiError("Unknown order in this cell.", code="not_found", status_code=404)
    steps = route(station.production_cell)
    number = station.step_sequence
    if not number or number > len(steps) or steps[number - 1].pk != station.pk:
        conflict("The workstation is not part of the active route.")
    by_step = {job.step_sequence: job for job in step_jobs([order.pk])}
    job = by_step.get(number)
    if job is not None:
        fingerprint = _request_fingerprint("start", actor, {
            "job_id": str(job.pk), "station_id": str(station.pk), "trigger": "MANUAL",
            "occurred_at": None,
        })
        replay = _committed_replay(key, fingerprint)
        if replay is not None:
            return replay
    if order.status != OrderStatus.OPEN:
        conflict("This order is no longer open.")
    final = by_step.get(len(steps))
    if (not _can_resume(job) and final is not None and final.state.status == JobStatus.COMPLETED
            and quantities(final)[1] >= order.current_planned_quantity):
        conflict("This order already has the full quantity of good output.", "order_fulfilled")
    make_up = job is not None and job.state.status == JobStatus.COMPLETED
    if not _can_resume(job) and _available(order, number, by_step) < 1:
        conflict("Nothing is available to pull at this step.", "no_wip")
    if job is None:
        job = _create_step_job(actor, station, order, number, key)
    result = start_job(actor=actor, idempotency_key=key, job_id=job.pk, station_id=station.pk,
                       make_up=make_up)
    if join:
        _join_if_on_shift(actor, job, station, result.session.started_at)
    return result


def _create_step_job(actor, station, order, number, key):
    item = order.product.code.strip()[:40].rstrip("- ") or "ITEM"
    stem = f"{item}-WS{number}"
    for attempt in range(4):
        job_number = next_reference(ProductionJob, "job_number", station.site_id, stem)
        try:
            return create_job(
                actor=actor, idempotency_key=f"{key}:job", site_id=station.site_id,
                job_number=job_number, product_id=order.product_id,
                operation_id=order.flow_operation_id, station_id=station.pk,
                cell_id=station.cell_id,
                quantity_mode=order.product.quantity_mode,
                planned_quantity=order.current_planned_quantity, order_id=order.pk,
                flow_step=True).job
        except ApiError as exc:
            if exc.get_codes() != "job_number_exists" or attempt == 3:
                raise


def _join_if_on_shift(actor, job, station, at):
    from apps.participation.models import ParticipationInterval
    from apps.participation.services import join_job

    if (ParticipationInterval.objects.filter(
            operator=actor.user, workstation=station, ended_at__isnull=True).exists()
            and not ParticipationInterval.objects.filter(
                operator=actor.user, job=job, ended_at__isnull=True).exists()):
        join_job(operator=actor.user, job=job, workstation=station, at=at)


def final_upstream_quantity(order, job):
    """Known final supply for a downstream step, or None if more could arrive.

    Only used under the cell order lock. This determines whether a short step
    can finish permanently, not whether the operator can end today's session.
    """
    upstream = step_jobs([order.pk]).filter(step_sequence=job.step_sequence - 1).first()
    if upstream is not None and upstream.state.status == JobStatus.COMPLETED:
        return quantities(upstream)[1]
    return None


def validate_production(order, job, events):
    if order is None:
        return
    number = job.step_sequence
    rows = step_jobs([order.pk])
    if number > 1:
        rows = rows.filter(step_sequence__in=[number - 1, number])
    neighbours = {item.step_sequence: item for item in rows}
    here = neighbours[number]
    addition = sum(event.quantity or 0 for event in events
                   if event.type.value == EventType.QUANTITY_RECORDED)
    processed, good, scrap = quantities(here)
    available = _available(order, number, neighbours)
    if addition > available:
        conflict("This quantity exceeds the units released to this step.", "wip_limit",
                 available=available)
    if any(event.type.value == EventType.JOB_COMPLETED for event in events):
        # Existing unclassified/rework units must be resolved before closing.
        # The new final quantity is only implicit-good under the default policy.
        if processed != good + scrap or (addition and here.quality_policy.code != GOOD_BY_DEFAULT):
            conflict("Resolve outstanding quality or rework before closing this step.",
                     "quality_pending")


def validate_quality(order, job):
    if order is None:
        return
    here, downstream = None, None
    for item in step_jobs([order.pk]).filter(step_sequence__in=[
            job.step_sequence, job.step_sequence + 1]):
        if item.pk == job.pk:
            here = item
        else:
            downstream = item
    if quantities(here)[1] < quantities(downstream)[0]:
        conflict("Those units were already consumed at the next step.", "wip_already_consumed")


def planned_quantity(value):
    if type(value) is not int or not 1 <= value <= production_limits().max_total:
        raise _invalid("Enter a positive whole quantity within the production limit.",
                       field="planned_quantity")
    return value
