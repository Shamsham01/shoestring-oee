"""Quality status, history and summaries. Reads do not invent a disposition."""

from __future__ import annotations

import uuid

from django.db.models import Sum

from apps.core.errors import ApiError
from apps.events.models import EventType, ProductionEvent, QuantityCategory
from apps.jobs.actor import SESSION_LOGIN
from apps.jobs.models import JobState
from apps.oee.filters import one_uuid, pick_record_bound
from apps.quality.models import JobQuality
from apps.quality.policy import EXPLICIT, EXPLICIT_VERSION, GOOD_BY_DEFAULT
from apps.quality.projector import QUALITY_EVENTS, counts_of
from engines.quality import (
    Counts,
    account,
    account_good_by_default,
    good_by_default_rework_required_from_events,
)

_FILTERS = (
    "workstation", "job", "product", "operation", "reason", "from", "to",
    "product_id", "product_family_id", "operation_id", "date_from", "date_to",
)


def job_account(job_id) -> dict:
    state = (JobState.objects.select_related("job__quality_policy")
             .filter(job_id=job_id).first())
    if state is None:
        raise ApiError("Unknown job.", code="not_found", status_code=404, details={"field": "job"})
    row = JobQuality.objects.filter(job_id=job_id).first()
    recorded = ProductionEvent.objects.filter(job_id=job_id, event_type__in=QUALITY_EVENTS)
    if row is None:
        if recorded.exists():
            raise ApiError("Quality events have no projection row.",
                           code="projection_inconsistent", status_code=500)
        counts = Counts(processed=state.processed_total)
    else:
        if row.processed_total != state.processed_total:
            raise ApiError(
                "Quality processed total does not match the job.",
                code="projection_inconsistent", status_code=500)
        counts = counts_of(row)
    body = _account_for(state.job.quality_policy.code, counts)
    _stamp(body, state.job.quality_policy)
    body["job"] = job_id
    return body


def history(job_id):
    if not JobState.objects.filter(job_id=job_id).exists():
        raise ApiError("Unknown job.", code="not_found", status_code=404, details={"field": "job"})
    return (ProductionEvent.objects.filter(job_id=job_id, event_type__in=QUALITY_EVENTS)
            .select_related("station", "recorded_by", "reason")
            .order_by("-sequence"))


def reasons(actor_is_operator_only, disposition=None):
    from apps.masterdata.models import ReasonCode

    rows = ReasonCode.objects.filter(
        kind__in=[ReasonCode.Kind.SCRAP, ReasonCode.Kind.REWORK], is_active=True)
    if disposition:
        if disposition not in {
                QuantityCategory.FIRST_PASS_GOOD, QuantityCategory.REWORK_REQUIRED,
                QuantityCategory.FIRST_PASS_SCRAP, QuantityCategory.REWORK_ACCEPTED,
                QuantityCategory.REWORK_SCRAP}:
            raise ApiError("Unknown disposition.", code="validation_error", status_code=400,
                           details={"field": "disposition"})
        rows = rows.filter(applies_to__contains=[disposition])
    if actor_is_operator_only:
        rows = rows.filter(operator_selectable=True)
    return rows.order_by("kind", "code")


def summary(params) -> dict:
    unknown = set(params) - set(_FILTERS)
    if unknown:
        raise ApiError("Unknown filter.", code="validation_error", status_code=400,
                       details={"fields": sorted(unknown)})
    workstation = _uuid_param(params, "workstation")
    job = _uuid_param(params, "job")
    product = one_uuid(params, "product", "product_id")
    operation = one_uuid(params, "operation", "operation_id")
    family = _uuid_param(params, "product_family_id")
    reason = _uuid_param(params, "reason")
    start, _start_exclusive = pick_record_bound(params, "from", "date_from", end=False)
    end, end_exclusive = pick_record_bound(params, "to", "date_to", end=True)
    if start and end and end < start:
        raise ApiError("to is before from.", code="validation_error", status_code=400,
                       details={"field": "to"})

    def scoped(events):
        if workstation is not None:
            events = events.filter(station_id=workstation)
        if job is not None:
            events = events.filter(job_id=job)
        if product is not None:
            events = events.filter(product_id=product)
        if family is not None:
            events = events.filter(product__family_id=family)
        if operation is not None:
            events = events.filter(operation_id=operation)
        if start is not None:
            events = events.filter(occurred_at__gte=start)
        if end is not None:
            if end_exclusive:
                events = events.filter(occurred_at__lt=end)
            else:
                events = events.filter(occurred_at__lte=end)
        return events

    processed_events = scoped(ProductionEvent.objects.filter(
        event_type=EventType.QUANTITY_RECORDED,
        quantity_category=QuantityCategory.PROCESSED,
        session_id__isnull=False,
        payload__actor_method=SESSION_LOGIN))
    quality_events = scoped(ProductionEvent.objects.filter(event_type__in=QUALITY_EVENTS))
    if reason is not None:
        quality_events = quality_events.filter(reason_id=reason)
    policy_fields = (
        "job__quality_policy__code",
        "job__quality_policy__version",
        "job__quality_policy__effective_at",
    )
    groups = {}

    def bucket(row):
        code = row["job__quality_policy__code"] or EXPLICIT
        version = row["job__quality_policy__version"] or EXPLICIT_VERSION
        key = (code, version)
        group = groups.setdefault(key, {
            "code": code,
            "version": version,
            "effective": set(),
            "processed": 0,
            "totals": {},
        })
        effective = row["job__quality_policy__effective_at"]
        if effective is not None:
            group["effective"].add(effective)
        return group

    for row in processed_events.values(*policy_fields).annotate(total=Sum("quantity")):
        bucket(row)["processed"] += row["total"] or 0
    quality_totals = quality_events.values(
        *policy_fields, "quantity_category").annotate(total=Sum("quantity"))
    for row in quality_totals:
        totals = bucket(row)["totals"]
        category = row["quantity_category"]
        totals[category] = totals.get(category, 0) + (row["total"] or 0)

    completed_totals = quality_events.filter(
        quantity_category=QuantityCategory.REWORK_ACCEPTED,
        payload__quality_command="rework_completed",
    ).values(*policy_fields).annotate(total=Sum("quantity"))
    for row in completed_totals:
        group = bucket(row)
        group["rework_completed"] = group.get("rework_completed", 0) + (row["total"] or 0)

    if not groups:
        body = account(Counts())
        body["quality_policy"] = EXPLICIT
        body["quality_policy_version"] = EXPLICIT_VERSION
        body["quality_policy_effective_at"] = None
        body["mixed_policies"] = False
        body["by_reason"] = []
        return body

    sections = []
    for group in groups.values():
        body = _account_for(group["code"], _counts_from_events(group["code"], group))
        body["quality_policy"] = group["code"]
        body["quality_policy_version"] = group["version"]
        effective = group["effective"]
        body["quality_policy_effective_at"] = next(iter(effective)) if len(effective) == 1 else None
        body["by_reason"] = _by_reason(quality_events.filter(
            job__quality_policy__code=group["code"],
            job__quality_policy__version=group["version"]))
        sections.append(body)

    if len(sections) == 1:
        sections[0]["mixed_policies"] = False
        return sections[0]
    return {"mixed_policies": True, "policies": sections}


def _account_for(code: str, counts: Counts) -> dict:
    if code == GOOD_BY_DEFAULT:
        return account_good_by_default(counts)
    return account(counts)


def _stamp(body: dict, policy) -> None:
    body["quality_policy"] = policy.code
    body["quality_policy_version"] = policy.version
    body["quality_policy_effective_at"] = policy.effective_at
    body["quality_definition"] = policy.version


def _counts_from_events(code: str, group: dict) -> Counts:
    totals = group["totals"]
    rework_accepted = totals.get(QuantityCategory.REWORK_ACCEPTED, 0)
    if code == GOOD_BY_DEFAULT:
        rework_required = good_by_default_rework_required_from_events(
            rework_required_events=totals.get(QuantityCategory.REWORK_REQUIRED, 0),
            rework_accepted=rework_accepted,
            rework_completed=group.get("rework_completed", 0),
        )
    else:
        rework_required = totals.get(QuantityCategory.REWORK_REQUIRED, 0)
    return Counts(
        processed=group["processed"],
        first_pass_good=totals.get(QuantityCategory.FIRST_PASS_GOOD, 0),
        rework_required=rework_required,
        first_pass_scrap=totals.get(QuantityCategory.FIRST_PASS_SCRAP, 0),
        rework_accepted=rework_accepted,
        rework_scrap=totals.get(QuantityCategory.REWORK_SCRAP, 0),
    )


def _by_reason(events):
    rows = events.values(
        "reason_id", "reason__code", "reason__name", "reason__category", "quantity_category",
    ).annotate(total=Sum("quantity")).order_by("reason__code", "quantity_category")
    return [{
        "reason": row["reason_id"],
        "code": row["reason__code"],
        "name": row["reason__name"],
        "category": row["reason__category"],
        "disposition": row["quantity_category"],
        "quantity": row["total"],
    } for row in rows]


def _uuid_param(params, name):
    raw = params.get(name, "")
    if raw in ("", None):
        return None
    try:
        return uuid.UUID(str(raw))
    except (ValueError, TypeError) as exc:
        raise ApiError(f"{name} must be an id.", code="validation_error", status_code=400,
                       details={"field": name}) from exc
