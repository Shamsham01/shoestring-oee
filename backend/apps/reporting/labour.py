"""Labour productivity and unit cost for a time window.

Labour minutes are the participation intervals on a job. One operator's
overlaps count once. Two people on the same stretch both count. That sum is
not OEE Performance and it is not Availability.

Good units follow the job's quality policy. Explicit confirmation uses final
accepted units (first-pass good plus rework that was accepted). Good by Default
uses processed minus scrap. Unclassified units are not good. A window whose
counters do not balance leaves good units blank. It does not invent a zero.

Money uses the workstation labour rate, or the site rate when the workstation
rate is blank, and the catalogue unit cost. A missing rate or a missing
catalogue cost stays blank. It is not stored or shown as zero.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.db.models import Exists, OuterRef, Q, Sum
from django.utils.dateparse import parse_datetime

from apps.core.errors import ApiError
from apps.events.models import ProductionEvent, QuantityCategory
from apps.masterdata.models import Operation, Product, ProductFamily, Station
from apps.oee.costs import NO_COST_SET, downtime_cost, price_lines
from apps.participation.labour import totals
from apps.participation.models import DataQuality, ParticipationInterval
from apps.quality.policy import EXPLICIT, GOOD_BY_DEFAULT
from engines.quality import (
    Counts,
    account,
    account_good_by_default,
    good_by_default_rework_required_from_events,
)

DEFINITION = "LABOUR_V1"
_PLACES = Decimal("0.0001")
_MAX_INTERVAL = timedelta(days=366)
_PRODUCT_OPTION_LIMIT = 200
_QUANTITIES = (
    QuantityCategory.PROCESSED,
    QuantityCategory.FIRST_PASS_GOOD,
    QuantityCategory.REWORK_REQUIRED,
    QuantityCategory.FIRST_PASS_SCRAP,
    QuantityCategory.REWORK_ACCEPTED,
    QuantityCategory.REWORK_SCRAP,
)
_COUNT_FIELDS = {
    QuantityCategory.PROCESSED: "processed",
    QuantityCategory.FIRST_PASS_GOOD: "first_pass_good",
    QuantityCategory.REWORK_REQUIRED: "rework_required",
    QuantityCategory.FIRST_PASS_SCRAP: "first_pass_scrap",
    QuantityCategory.REWORK_ACCEPTED: "rework_accepted",
    QuantityCategory.REWORK_SCRAP: "rework_scrap",
}
_LABELS = {
    "unknown_site": "Unknown site.",
    "unknown_workstation": "Unknown workstation.",
    "unknown_product": "Unknown product.",
    "unknown_product_family": "Unknown product family.",
    "unknown_operation": "Unknown operation.",
    "unknown_operator": "Unknown operator.",
    "no_labour": "No labour time",
    "no_good_units": "No good units",
    "quality_incomplete": "Quality in this window does not balance",
    NO_COST_SET: "No cost set",
}

CSV_COLUMNS = (
    "section",
    "workstation_code", "workstation_name",
    "product_code", "product_name",
    "operation_code", "operation_name",
    "job_number", "order_number",
    "labour_minutes", "elapsed_minutes",
    "good_units", "scrap_units", "rework_units", "scrap_rework_units",
    "units_per_labour_hour", "labour_minutes_per_good_unit",
    "labour_cost", "labour_cost_reason",
    "material_cost", "material_cost_reason",
    "material_unit_cost", "labour_unit_cost", "total_unit_cost",
)


def parse_window(raw_from, raw_to, site):
    """Inclusive ``from`` and exclusive ``to``. A date covers that local day."""

    start = _bound(raw_from, site, "from", inclusive_date=False) if raw_from else None
    end = _bound(raw_to, site, "to", inclusive_date=True) if raw_to else None
    if start is not None and end is not None:
        if end <= start:
            raise ApiError("to is not after from.", code="validation_error", status_code=400,
                           details={"field": "to"})
        if end - start > _MAX_INTERVAL:
            raise ApiError("The period is longer than 366 days.", code="validation_error",
                           status_code=400, details={"field": "to"})
    return start, end


def parse_uuid(value, field):
    if value in (None, ""):
        return None
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError):
        raise ApiError(f"{field} must be an id.", code="validation_error", status_code=400,
                       details={"field": field}) from None


def parse_operator(value):
    if value in (None, ""):
        return None
    if isinstance(value, bool) or not str(value).isdigit():
        raise ApiError("operator_id must be an id.", code="validation_error", status_code=400,
                       details={"field": "operator_id"})
    return int(value)


def labour_report(*, site, start, end, now, site_id=None, workstation_id=None, product_id=None,
                  product_family_id=None, operation_id=None, operator_id=None):
    """One read of participation minutes, output, and optional unit cost."""

    stations = _stations(site)
    scope_reason = _unknown_scope(
        site, stations, site_id=site_id, workstation_id=workstation_id, product_id=product_id,
        product_family_id=product_family_id, operation_id=operation_id, operator_id=operator_id)
    rate_of, rate_configured = _rates(site, stations)
    if scope_reason:
        body = _empty(start, end, scope_reason, rate_configured)
    else:
        body = _filled(
            site, start, end, now, rate_of, rate_configured,
            workstation_id=workstation_id, product_id=product_id,
            product_family_id=product_family_id, operation_id=operation_id,
            operator_id=operator_id)
    body["options"] = _options(site, stations)
    return body


def csv_rows(body):
    rows = [_csv_row("summary", {}, body["summary"])]
    for row in body["by_workstation"]:
        rows.append(_csv_row("workstation", {"workstation": row["workstation"]}, row["metrics"]))
    for row in body["by_product_operation"]:
        rows.append(_csv_row("product_operation", {
            "product": row["product"], "operation": row["operation"]}, row["metrics"]))
    for row in body["by_job"]:
        rows.append(_csv_row("job", {
            "job": row["job"], "order": row["order"],
            "product": row["product"], "operation": row["operation"]}, row["metrics"]))
    return rows


def _filled(site, start, end, now, rate_of, rate_configured, *, workstation_id, product_id,
            product_family_id, operation_id, operator_id):
    intervals = list(_intervals(
        site, start, end, workstation_id=workstation_id, product_id=product_id,
        product_family_id=product_family_id, operation_id=operation_id, operator_id=operator_id))
    quantities = list(_quantities(
        site, start, end, now, workstation_id=workstation_id, product_id=product_id,
        product_family_id=product_family_id, operation_id=operation_id, operator_id=operator_id))
    completed_rework = list(_completed_rework_quantities(
        site, start, end, now, workstation_id=workstation_id, product_id=product_id,
        product_family_id=product_family_id, operation_id=operation_id, operator_id=operator_id))
    summary = _Bucket()
    by_station = {}
    by_product = {}
    by_job = {}
    meta = _Meta()
    open_intervals = 0
    uncertain_intervals = 0

    for row in intervals:
        clipped = _clip(row["started_at"], row["ended_at"], start, end, now)
        if clipped is None:
            continue
        if row["ended_at"] is None:
            open_intervals += 1
        if row["data_quality"] == DataQuality.UNCERTAIN:
            uncertain_intervals += 1
        meta.remember_interval(row)
        piece = (row["operator_id"], clipped[0], clipped[1], row["workstation_id"])
        summary.add_labour(piece)
        _bucket(by_station, row["workstation_id"]).add_labour(piece)
        _bucket(by_product, (row["job__product_id"], row["job__operation_id"])).add_labour(piece)
        _bucket(by_job, row["job_id"]).add_labour(piece)

    for row in quantities:
        meta.remember_quantity(row)
        policy = row["job__quality_policy__code"] or EXPLICIT
        category = row["quantity_category"]
        total = row["total"] or 0
        summary.add_quantity(policy, category, total, row["product_id"], row["station_id"])
        if row["station_id"] is not None:
            _bucket(by_station, row["station_id"]).add_quantity(
                policy, category, total, row["product_id"], row["station_id"])
        if row["product_id"] is not None and row["operation_id"] is not None:
            _bucket(by_product, (row["product_id"], row["operation_id"])).add_quantity(
                policy, category, total, row["product_id"], row["station_id"])
        if row["job_id"] is not None:
            _bucket(by_job, row["job_id"]).add_quantity(
                policy, category, total, row["product_id"], row["station_id"])

    for row in completed_rework:
        meta.remember_quantity(row)
        policy = row["job__quality_policy__code"] or EXPLICIT
        total = row["total"] or 0
        summary.add_rework_completed(policy, total, row["product_id"], row["station_id"])
        if row["station_id"] is not None:
            _bucket(by_station, row["station_id"]).add_rework_completed(
                policy, total, row["product_id"], row["station_id"])
        if row["product_id"] is not None and row["operation_id"] is not None:
            _bucket(by_product, (row["product_id"], row["operation_id"])).add_rework_completed(
                policy, total, row["product_id"], row["station_id"])
        if row["job_id"] is not None:
            _bucket(by_job, row["job_id"]).add_rework_completed(
                policy, total, row["product_id"], row["station_id"])

    return {
        "definition": DEFINITION,
        "dataset": "labour",
        "labour_basis": "participation_intervals",
        "overlap_rule": "one_operator_counted_once",
        "good_units_basis": "final_good",
        "notes": [
            "Labour minutes sum participation on a job. One operator's overlaps count once. "
            "Two operators on the same stretch both count. These minutes are not an OEE figure.",
            "Good units are final good output for the job's quality policy. "
            "A missing labour rate or catalogue cost is left blank. "
            "A breakdown row counts time on that row. The summary still counts one operator once "
            "when those rows overlap.",
        ],
        "window": _window(start, end),
        "scope_reason": None,
        "scope_reason_label": None,
        "summary": _metrics(summary, rate_of, rate_configured, meta,
                            open_intervals=open_intervals, uncertain_intervals=uncertain_intervals),
        "by_workstation": _station_rows(by_station, meta, rate_of, rate_configured),
        "by_product_operation": _product_rows(by_product, meta, rate_of, rate_configured),
        "by_job": _job_rows(by_job, meta, rate_of, rate_configured),
    }


def _empty(start, end, scope_reason, rate_configured):
    blank = _Bucket()
    return {
        "definition": DEFINITION,
        "dataset": "labour",
        "labour_basis": "participation_intervals",
        "overlap_rule": "one_operator_counted_once",
        "good_units_basis": "final_good",
        "notes": [
            "Labour minutes sum participation on a job. One operator's overlaps count once.",
            "Good units are final good output for the job's quality policy.",
        ],
        "window": _window(start, end),
        "scope_reason": scope_reason,
        "scope_reason_label": _LABELS[scope_reason],
        "summary": _metrics(blank, lambda _station: None, rate_configured, _Meta()),
        "by_workstation": [],
        "by_product_operation": [],
        "by_job": [],
    }


class _Bucket:
    def __init__(self):
        self.ranges = []
        self.policies = defaultdict(_blank_counts)
        self.products = defaultdict(lambda: defaultdict(_blank_counts))
        self.stations = set()

    def add_labour(self, piece):
        self.ranges.append(piece)
        self.stations.add(piece[3])

    def add_quantity(self, policy, category, total, product_id, station_id):
        field = _COUNT_FIELDS.get(category)
        if field is None or total <= 0:
            return
        self.policies[policy][field] += total
        if product_id is not None:
            self.products[product_id][policy][field] += total
        if station_id is not None:
            self.stations.add(station_id)

    def add_rework_completed(self, policy, total, product_id, station_id):
        if total <= 0:
            return
        self.policies[policy]["rework_completed"] += total
        if product_id is not None:
            self.products[product_id][policy]["rework_completed"] += total
        if station_id is not None:
            self.stations.add(station_id)


class _Meta:
    def __init__(self):
        self.stations = {}
        self.products = {}
        self.operations = {}
        self.jobs = {}

    def remember_interval(self, row):
        self.stations[row["workstation_id"]] = {
            "id": str(row["workstation_id"]),
            "code": row["workstation__code"],
            "name": row["workstation__name"],
        }
        self._product(row["job__product_id"], row["job__product__code"], row["job__product__name"],
                      row["job__product__unit_cost"])
        self._operation(row["job__operation_id"], row["job__operation__code"],
                        row["job__operation__name"])
        self._job(row)

    def remember_quantity(self, row):
        if row["station_id"] is not None:
            self.stations.setdefault(row["station_id"], {
                "id": str(row["station_id"]),
                "code": row["station__code"],
                "name": row["station__name"],
            })
        self._product(row["product_id"], row["product__code"], row["product__name"],
                      row["product__unit_cost"])
        self._operation(row["operation_id"], row["operation__code"], row["operation__name"])
        if row["job_id"] is not None:
            self.jobs.setdefault(row["job_id"], {
                "id": str(row["job_id"]),
                "job_number": row["job__job_number"],
                "order": None if row["job__order_id"] is None else {
                    "id": str(row["job__order_id"]),
                    "order_number": row["job__order__order_number"],
                },
                "product_id": row["product_id"],
                "operation_id": row["operation_id"],
            })

    def _product(self, product_id, code, name, unit_cost):
        if product_id is None:
            return
        self.products.setdefault(product_id, {
            "id": str(product_id), "code": code, "name": name, "unit_cost": unit_cost})

    def _operation(self, operation_id, code, name):
        if operation_id is None:
            return
        self.operations.setdefault(operation_id, {
            "id": str(operation_id), "code": code, "name": name})

    def _job(self, row):
        order = None
        if row["job__order_id"] is not None:
            order = {
                "id": str(row["job__order_id"]),
                "order_number": row["job__order__order_number"],
            }
        self.jobs.setdefault(row["job_id"], {
            "id": str(row["job_id"]),
            "job_number": row["job__job_number"],
            "order": order,
            "product_id": row["job__product_id"],
            "operation_id": row["job__operation_id"],
        })


def _metrics(bucket, rate_of, rate_configured, meta, *, open_intervals=0, uncertain_intervals=0):
    elapsed, labour = totals((op, start, end) for op, start, end, _station in bucket.ranges)
    units = _combine(_read_policy(policy, counts) for policy, counts in bucket.policies.items())
    product_lines = []
    product_withheld = False
    for product_id, policies in bucket.products.items():
        product_units = _combine(
            _read_policy(policy, counts) for policy, counts in policies.items())
        if product_units["good"] is None:
            product_withheld = True
            continue
        cost = None if product_id not in meta.products else meta.products[product_id]["unit_cost"]
        product_lines.append((product_units["good"], cost))
    if units["good"] is None or product_withheld:
        material = _money_missing("quality_incomplete")
    elif not product_lines:
        material = (_money(Decimal(0)) if not units["good"]
                    else price_lines([(units["good"], None)]))
    else:
        material = price_lines(product_lines)
    labour_cost = _labour_money(bucket, rate_of, rate_configured)
    good = units["good"]
    return {
        "labour_minutes": _minutes(labour),
        "elapsed_minutes": _minutes(elapsed),
        "good_units": good,
        "good_units_reason": None if good is not None else "quality_incomplete",
        "good_units_reason_label": None if good is not None else _LABELS["quality_incomplete"],
        "scrap_units": units["scrap"],
        "rework_units": units["rework"],
        "scrap_rework_units": units["scrap"] + units["rework"],
        "units_per_labour_hour": _per_hour(labour, good),
        "labour_minutes_per_good_unit": _minutes_per_good(labour, good),
        "labour_cost": labour_cost,
        "material_cost": material,
        "material_unit_cost": _per_unit(material, good),
        "labour_unit_cost": _per_unit(labour_cost, good),
        "total_unit_cost": _total_unit(labour_cost, material, good),
        "open_intervals": open_intervals,
        "uncertain_intervals": uncertain_intervals,
    }


def _labour_money(bucket, rate_of, rate_configured):
    if not bucket.stations and not bucket.ranges:
        if rate_configured:
            return _money(Decimal(0))
        return _money_missing(NO_COST_SET)
    by_station = defaultdict(list)
    for operator_id, start, end, station_id in bucket.ranges:
        by_station[station_id].append((operator_id, start, end))
    parts = []
    for station_id in bucket.stations:
        _elapsed, seconds = totals(by_station.get(station_id, []))
        parts.append((seconds, rate_of(station_id)))
    if not parts:
        if rate_configured:
            return _money(Decimal(0))
        return _money_missing(NO_COST_SET)
    return downtime_cost(parts)


def _read_policy(policy, counts):
    rework_required = counts["rework_required"]
    if policy == GOOD_BY_DEFAULT:
        rework_required = good_by_default_rework_required_from_events(
            rework_required_events=counts["rework_required"],
            rework_accepted=counts["rework_accepted"],
            rework_completed=counts.get("rework_completed", 0),
        )
    counted = Counts(
        processed=counts["processed"],
        first_pass_good=counts["first_pass_good"],
        rework_required=rework_required,
        first_pass_scrap=counts["first_pass_scrap"],
        rework_accepted=counts["rework_accepted"],
        rework_scrap=counts["rework_scrap"],
    )
    if policy == GOOD_BY_DEFAULT:
        body = account_good_by_default(counted)
        good = body["final_good"]
        # Good by Default already limits flags to windows that do not balance.
        withheld = bool(body["flags"])
    else:
        body = account(counted)
        good = body["final_accepted"]
        # Unclassified units are not good. They are not a reason to hide the total.
        blocking = {"dispositions_exceed_processed", "rework_outcomes_exceed_rework_required"}
        withheld = any(flag in blocking for flag in body["flags"])
    return {
        "good": None if withheld else good,
        "scrap": body["scrap"],
        "rework": counted.rework_required,
        "withheld": withheld,
    }


def _combine(parts):
    parts = list(parts)
    if not parts:
        return {"good": 0, "scrap": 0, "rework": 0}
    withheld = any(part["withheld"] for part in parts)
    return {
        "good": None if withheld else sum(part["good"] for part in parts),
        "scrap": sum(part["scrap"] for part in parts),
        "rework": sum(part["rework"] for part in parts),
    }


def _per_hour(labour_seconds, good):
    if labour_seconds <= 0:
        return _rate_missing("no_labour")
    if good is None:
        return _rate_missing("quality_incomplete")
    hours = Decimal(labour_seconds) / Decimal(3600)
    return _rate(Decimal(good) / hours)


def _minutes_per_good(labour_seconds, good):
    if good is None:
        return _rate_missing("quality_incomplete")
    if good <= 0:
        return _rate_missing("no_good_units")
    minutes = Decimal(labour_seconds) / Decimal(60)
    return _rate(minutes / Decimal(good))


def _per_unit(money, good):
    if good is None:
        return _money_missing("quality_incomplete")
    if good <= 0:
        return _money_missing("no_good_units")
    if not money["available"]:
        return _money_missing(money["reason"])
    return _money(Decimal(money["amount"]) / Decimal(good))


def _total_unit(labour_cost, material, good):
    if good is None:
        return _money_missing("quality_incomplete")
    if good <= 0:
        return _money_missing("no_good_units")
    if not labour_cost["available"] or not material["available"]:
        reason = labour_cost["reason"] or material["reason"] or NO_COST_SET
        return _money_missing(reason)
    total = Decimal(labour_cost["amount"]) + Decimal(material["amount"])
    return _money(total / Decimal(good))


def _station_rows(buckets, meta, rate_of, rate_configured):
    rows = []
    for station_id, bucket in buckets.items():
        station = meta.stations.get(station_id) or {
            "id": str(station_id), "code": "", "name": ""}
        rows.append({
            "workstation": station,
            "metrics": _metrics(bucket, rate_of, rate_configured, meta),
        })
    rows.sort(key=lambda row: (
        -Decimal(row["metrics"]["labour_minutes"]), row["workstation"]["code"]))
    return rows


def _product_rows(buckets, meta, rate_of, rate_configured):
    rows = []
    for (product_id, operation_id), bucket in buckets.items():
        product = meta.products.get(product_id) or {"id": str(product_id), "code": "", "name": ""}
        operation = meta.operations.get(operation_id) or {
            "id": str(operation_id), "code": "", "name": ""}
        public_product = {"id": product["id"], "code": product["code"], "name": product["name"]}
        rows.append({
            "product": public_product,
            "operation": operation,
            "metrics": _metrics(bucket, rate_of, rate_configured, meta),
        })
    rows.sort(key=lambda row: (
        -Decimal(row["metrics"]["labour_minutes"]),
        row["product"]["code"],
        row["operation"]["code"],
    ))
    return rows


def _job_rows(buckets, meta, rate_of, rate_configured):
    rows = []
    for job_id, bucket in buckets.items():
        job = meta.jobs.get(job_id) or {
            "id": str(job_id), "job_number": "", "order": None,
            "product_id": None, "operation_id": None}
        product = meta.products.get(job["product_id"]) or {"id": "", "code": "", "name": ""}
        operation = meta.operations.get(job["operation_id"]) or {"id": "", "code": "", "name": ""}
        rows.append({
            "job": {"id": job["id"], "job_number": job["job_number"]},
            "order": job["order"],
            "product": {"id": product["id"], "code": product["code"], "name": product["name"]},
            "operation": {
                "id": operation["id"], "code": operation["code"], "name": operation["name"],
            },
            "metrics": _metrics(bucket, rate_of, rate_configured, meta),
        })
    rows.sort(key=lambda row: (
        -Decimal(row["metrics"]["labour_minutes"]), row["job"]["job_number"]))
    return rows


def _intervals(site, start, end, *, workstation_id, product_id, product_family_id, operation_id,
               operator_id):
    rows = ParticipationInterval.objects.filter(job_id__isnull=False)
    if site is not None:
        rows = rows.filter(workstation__site=site)
    if start is not None:
        rows = rows.filter(Q(ended_at__isnull=True) | Q(ended_at__gt=start))
    if end is not None:
        rows = rows.filter(started_at__lt=end)
    if workstation_id is not None:
        rows = rows.filter(workstation_id=workstation_id)
    if product_id is not None:
        rows = rows.filter(job__product_id=product_id)
    if product_family_id is not None:
        rows = rows.filter(job__product__family_id=product_family_id)
    if operation_id is not None:
        rows = rows.filter(job__operation_id=operation_id)
    if operator_id is not None:
        rows = rows.filter(operator_id=operator_id)
    return rows.values(
        "operator_id", "started_at", "ended_at", "data_quality", "workstation_id",
        "workstation__code", "workstation__name",
        "job_id", "job__job_number", "job__order_id", "job__order__order_number",
        "job__product_id", "job__product__code", "job__product__name", "job__product__unit_cost",
        "job__operation_id", "job__operation__code", "job__operation__name",
    )


def _quantities(site, start, end, now, *, workstation_id, product_id, product_family_id,
                operation_id, operator_id):
    rows = ProductionEvent.objects.filter(quantity_category__in=_QUANTITIES, quantity__isnull=False)
    if site is not None:
        rows = rows.filter(site=site)
    if start is not None:
        rows = rows.filter(occurred_at__gte=start)
    if end is not None:
        rows = rows.filter(occurred_at__lt=end)
    if workstation_id is not None:
        rows = rows.filter(station_id=workstation_id)
    if product_id is not None:
        rows = rows.filter(product_id=product_id)
    if product_family_id is not None:
        rows = rows.filter(product__family_id=product_family_id)
    if operation_id is not None:
        rows = rows.filter(operation_id=operation_id)
    if operator_id is not None:
        covered = ParticipationInterval.objects.filter(
            operator_id=operator_id,
            job_id=OuterRef("job_id"),
            started_at__lte=OuterRef("occurred_at"),
        ).filter(Q(ended_at__gt=OuterRef("occurred_at")) | Q(ended_at__isnull=True))
        rows = rows.filter(occurred_at__lt=now).filter(Exists(covered))
    return rows.values(
        "job_id", "job__job_number", "job__order_id", "job__order__order_number",
        "job__quality_policy__code",
        "station_id", "station__code", "station__name",
        "product_id", "product__code", "product__name", "product__unit_cost",
        "operation_id", "operation__code", "operation__name",
        "quantity_category",
    ).annotate(total=Sum("quantity"))


def _completed_rework_quantities(site, start, end, now, *, workstation_id, product_id,
                                 product_family_id, operation_id, operator_id):
    rows = ProductionEvent.objects.filter(
        quantity_category=QuantityCategory.REWORK_ACCEPTED,
        payload__quality_command="rework_completed",
        quantity__isnull=False,
    )
    if site is not None:
        rows = rows.filter(site=site)
    if start is not None:
        rows = rows.filter(occurred_at__gte=start)
    if end is not None:
        rows = rows.filter(occurred_at__lt=end)
    if workstation_id is not None:
        rows = rows.filter(station_id=workstation_id)
    if product_id is not None:
        rows = rows.filter(product_id=product_id)
    if product_family_id is not None:
        rows = rows.filter(product__family_id=product_family_id)
    if operation_id is not None:
        rows = rows.filter(operation_id=operation_id)
    if operator_id is not None:
        covered = ParticipationInterval.objects.filter(
            operator_id=operator_id,
            job_id=OuterRef("job_id"),
            started_at__lte=OuterRef("occurred_at"),
        ).filter(Q(ended_at__gt=OuterRef("occurred_at")) | Q(ended_at__isnull=True))
        rows = rows.filter(occurred_at__lt=now).filter(Exists(covered))
    return rows.values(
        "job_id", "job__job_number", "job__order_id", "job__order__order_number",
        "job__quality_policy__code",
        "station_id", "station__code", "station__name",
        "product_id", "product__code", "product__name", "product__unit_cost",
        "operation_id", "operation__code", "operation__name",
    ).annotate(total=Sum("quantity"))


def _stations(site):
    if site is None:
        return []
    return list(Station.objects.filter(site=site).values(
        "id", "code", "name", "is_active", "labour_cost_per_hour"))


def _rates(site, stations):
    site_rate = None if site is None else site.labour_cost_per_hour
    rates = {}
    for row in stations:
        own = row["labour_cost_per_hour"]
        rates[row["id"]] = own if own is not None else site_rate
    configured = site_rate is not None or any(
        row["labour_cost_per_hour"] is not None for row in stations)

    def rate_of(station_id):
        if station_id in rates:
            return rates[station_id]
        return site_rate

    return rate_of, configured


def _options(site, stations):
    if site is None:
        return {"workstations": [], "families": [], "products": [], "products_truncated": False}
    families = [{
        "id": str(row["id"]), "code": row["code"], "name": row["name"],
    } for row in ProductFamily.objects.filter(site=site, is_active=True).order_by("code").values(
        "id", "code", "name")]
    products = list(Product.objects.filter(site=site, is_active=True).order_by("code").values(
        "id", "code", "name", "family_id")[:_PRODUCT_OPTION_LIMIT + 1])
    truncated = len(products) > _PRODUCT_OPTION_LIMIT
    return {
        "workstations": [{
            "id": str(row["id"]), "code": row["code"], "name": row["name"],
        } for row in stations if row["is_active"]],
        "families": families,
        "products": [{
            "id": str(row["id"]), "code": row["code"], "name": row["name"],
            "family_id": None if row["family_id"] is None else str(row["family_id"]),
        } for row in products[:_PRODUCT_OPTION_LIMIT]],
        "products_truncated": truncated,
    }


def _unknown_scope(site, stations, *, site_id, workstation_id, product_id, product_family_id,
                   operation_id, operator_id):
    if site_id is not None and (site is None or site.id != site_id):
        return "unknown_site"
    if site is None:
        return None
    if workstation_id is not None and workstation_id not in {row["id"] for row in stations}:
        return "unknown_workstation"
    if product_id is not None and not Product.objects.filter(pk=product_id, site=site).exists():
        return "unknown_product"
    if (product_family_id is not None
            and not ProductFamily.objects.filter(pk=product_family_id, site=site).exists()):
        return "unknown_product_family"
    if (operation_id is not None
            and not Operation.objects.filter(pk=operation_id, site=site).exists()):
        return "unknown_operation"
    if operator_id is not None and not get_user_model().objects.filter(pk=operator_id).exists():
        return "unknown_operator"
    return None


def _clip(started, ended, window_start, window_end, now):
    start = started
    finish = now if ended is None else ended
    if window_start is not None and start < window_start:
        start = window_start
    if window_end is not None and finish > window_end:
        finish = window_end
    if finish <= start:
        return None
    return start, finish


def _bucket(store, key):
    if key not in store:
        store[key] = _Bucket()
    return store[key]


def _blank_counts():
    return {
        "processed": 0,
        "first_pass_good": 0,
        "rework_required": 0,
        "first_pass_scrap": 0,
        "rework_accepted": 0,
        "rework_scrap": 0,
        "rework_completed": 0,
    }


def _window(start, end):
    return {
        "from": None if start is None else start.astimezone(UTC).isoformat(),
        "to": None if end is None else end.astimezone(UTC).isoformat(),
    }


def _minutes(seconds):
    minutes = (Decimal(int(seconds)) / Decimal(60)).quantize(_PLACES)
    return f"{minutes:.4f}"


def _money(amount):
    quantized = amount.quantize(_PLACES)
    return {"available": True, "reason": None, "reason_label": None, "amount": f"{quantized:.4f}"}


def _money_missing(reason):
    return {
        "available": False,
        "reason": reason,
        "reason_label": _LABELS.get(reason, reason),
        "amount": None,
    }


def _rate(value):
    quantized = value.quantize(_PLACES)
    return {"available": True, "value": f"{quantized:.4f}", "reason": None, "reason_label": None}


def _rate_missing(reason):
    return {"available": False, "value": None, "reason": reason, "reason_label": _LABELS[reason]}


def _bound(value, site, field, *, inclusive_date):
    if not isinstance(value, str) or not value.strip():
        raise ApiError(f"{field} must be a date or a timezone-aware time.",
                       code="validation_error", status_code=400, details={"field": field})
    text = value.strip()
    if "T" not in text and " " not in text:
        if site is None:
            raise ApiError("No site is configured.", code="not_found", status_code=404)
        try:
            day = date.fromisoformat(text)
        except ValueError:
            raise ApiError(f"{field} must be a date or a timezone-aware time.",
                           code="validation_error", status_code=400,
                           details={"field": field}) from None
        moment = datetime.combine(day, time.min, tzinfo=ZoneInfo(site.time_zone))
        if inclusive_date:
            moment += timedelta(days=1)
        return moment.astimezone(UTC)
    parsed = parse_datetime(text)
    if parsed is None or parsed.tzinfo is None:
        raise ApiError(f"{field} must be a timezone-aware time.", code="validation_error",
                       status_code=400, details={"field": field})
    return parsed.astimezone(UTC)


def _csv_row(section, identity, metrics):
    workstation = identity.get("workstation") or {}
    product = identity.get("product") or {}
    operation = identity.get("operation") or {}
    job = identity.get("job") or {}
    order = identity.get("order") or {}
    return {
        "section": section,
        "workstation_code": workstation.get("code") or "",
        "workstation_name": workstation.get("name") or "",
        "product_code": product.get("code") or "",
        "product_name": product.get("name") or "",
        "operation_code": operation.get("code") or "",
        "operation_name": operation.get("name") or "",
        "job_number": job.get("job_number") or "",
        "order_number": order.get("order_number") or "",
        "labour_minutes": metrics["labour_minutes"],
        "elapsed_minutes": metrics["elapsed_minutes"],
        "good_units": "" if metrics["good_units"] is None else metrics["good_units"],
        "scrap_units": metrics["scrap_units"],
        "rework_units": metrics["rework_units"],
        "scrap_rework_units": metrics["scrap_rework_units"],
        "units_per_labour_hour": _csv_rate(metrics["units_per_labour_hour"]),
        "labour_minutes_per_good_unit": _csv_rate(metrics["labour_minutes_per_good_unit"]),
        "labour_cost": metrics["labour_cost"]["amount"] or "",
        "labour_cost_reason": metrics["labour_cost"]["reason"] or "",
        "material_cost": metrics["material_cost"]["amount"] or "",
        "material_cost_reason": metrics["material_cost"]["reason"] or "",
        "material_unit_cost": metrics["material_unit_cost"]["amount"] or "",
        "labour_unit_cost": metrics["labour_unit_cost"]["amount"] or "",
        "total_unit_cost": metrics["total_unit_cost"]["amount"] or "",
    }


def _csv_rate(figure):
    if not figure["available"]:
        return ""
    return figure["value"]
