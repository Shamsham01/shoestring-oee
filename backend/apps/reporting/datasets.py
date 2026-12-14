"""Home, chart, and event extracts.

Every OEE figure is copied from ``apps.oee.dashboard``, which calls
``engines.oee``. This module does not calculate Availability, Performance,
Quality, or OEE, and it does not add event quantities to those figures.
"""

from __future__ import annotations

import csv
import io

from django.utils.dateparse import parse_datetime

from apps.core.errors import ApiError
from apps.jobs.models import ProductionJob
from apps.masterdata.models import Product, ReasonCode, Station
from apps.oee.dashboard import PERIODS, charts, home
from apps.reporting.contract import CONTRACT
from apps.reporting.watermark import extract_events

HOME_COLUMNS = (
    "contract", "definition", "period", "period_start", "period_end",
    "row_role", "kind", "id", "code", "name", "workstations",
    "output", "scrap", "downtime_seconds", "counts_reason",
    "availability_available", "availability_numerator", "availability_denominator",
    "availability_reason",
    "performance_available", "performance_numerator", "performance_denominator",
    "performance_reason",
    "quality_available", "quality_numerator", "quality_denominator", "quality_reason",
    "oee_available", "oee_numerator", "oee_denominator", "oee_reason",
    "output_value_amount", "output_value_reason",
    "scrap_cost_amount", "scrap_cost_reason",
    "downtime_cost_amount", "downtime_cost_reason",
    "potential_sales_amount", "potential_sales_reason",
)

CHART_COLUMNS = (
    "contract", "definition", "period", "scope_kind", "scope_id", "scope_name",
    "label", "start", "end",
    "oee_available", "oee_numerator", "oee_denominator", "oee_reason",
)

EVENT_COLUMNS = (
    "id", "event_type", "occurred_at", "sequence", "txid",
    "site_id", "station_id", "job_id", "product_id", "operation_id", "cell_id",
    "quantity", "quantity_category", "reason_id", "supersedes_id", "source",
)

STATION_COLUMNS = (
    "id", "code", "name", "site_id", "site_name",
    "department_id", "department_name", "area_id", "area_name", "active",
)

PRODUCT_COLUMNS = (
    "id", "code", "name", "active", "unit_of_measure", "quantity_mode",
    "unit_cost", "selling_price",
)

REASON_COLUMNS = (
    "id", "code", "name", "kind", "category", "active",
)

JOB_COLUMNS = (
    "id", "job_number", "status", "station_id", "product_id", "planned_quantity",
    "started_at", "completed_at", "created_at",
)

_FACTORS = ("availability", "performance", "quality", "oee")
_COSTS = ("output_value", "scrap_cost", "downtime_cost", "potential_sales")
_FORMULA = frozenset("=+-@\t\r")


def home_dataset(*, period: str | None, department: str | None, area: str | None,
                 scope=None, bounds=None, applied=None, catalogue_reason=None,
                 zones=None, zone_reason=None) -> dict:
    chosen = "custom" if bounds is not None else _period(period)
    body = dict(home(
        period=chosen, department=department, area=area, scope=scope, bounds=bounds,
        applied=applied, catalogue_reason=catalogue_reason,
        zones=zones, zone_reason=zone_reason))
    body["contract"] = CONTRACT
    return body


def charts_dataset(*, period: str | None, department: str | None, area: str | None,
                   workstation: str | None, scope=None, bounds=None, applied=None,
                   catalogue_reason=None, zones=None, zone_reason=None) -> dict:
    chosen = "custom" if bounds is not None else _period(period)
    body = dict(charts(
        period=chosen, department=department, area=area, workstation=workstation,
        scope=scope, bounds=bounds, applied=applied, catalogue_reason=catalogue_reason,
        zones=zones, zone_reason=zone_reason))
    body["contract"] = CONTRACT
    return body


def stations_dataset() -> dict:
    rows = []
    stations = Station.objects.select_related(
        "site", "cell", "cell__department").order_by("site__code", "code")
    for station in stations:
        cell = station.cell
        department = cell.department if cell else None
        rows.append({
            "id": str(station.id),
            "code": station.code,
            "name": station.name,
            "site_id": str(station.site_id),
            "site_name": station.site.name,
            "department_id": _text(department.id if department else None),
            "department_name": department.name if department else "",
            "area_id": _text(cell.id if cell else None),
            "area_name": cell.name if cell else "",
            "active": station.is_active,
        })
    return {"contract": CONTRACT, "dataset": "stations", "stations": rows}


def products_dataset() -> dict:
    rows = []
    for product in Product.objects.select_related("site").order_by("site__code", "code"):
        rows.append({
            "id": str(product.id),
            "code": product.code,
            "name": product.name,
            "active": product.is_active,
            "unit_of_measure": product.unit_of_measure,
            "quantity_mode": product.quantity_mode,
            "unit_cost": product.unit_cost,
            "selling_price": product.selling_price,
        })
    return {"contract": CONTRACT, "dataset": "products", "products": rows}


def reasons_dataset() -> dict:
    rows = []
    for reason in ReasonCode.objects.select_related("site").order_by(
            "site__code", "kind", "code"):
        rows.append({
            "id": str(reason.id),
            "code": reason.code,
            "name": reason.name,
            "kind": reason.kind,
            "category": reason.category,
            "active": reason.is_active,
        })
    return {"contract": CONTRACT, "dataset": "reasons", "reasons": rows}


def jobs_dataset(*, updated_since: str | None = None) -> dict:
    queryset = ProductionJob.objects.select_related("state").order_by("-created_at")
    if updated_since is not None:
        when = parse_datetime(updated_since)
        if when is None:
            raise ApiError(
                "updated_since is not a timezone-aware time.",
                code="validation_error",
                status_code=400,
                details={"field": "updated_since"},
            )
        queryset = queryset.filter(updated_at__gte=when)
    rows = []
    for job in queryset:
        state = job.state
        rows.append({
            "id": str(job.id),
            "job_number": job.job_number,
            "status": state.status,
            "station_id": _text(job.station_id),
            "product_id": str(job.product_id),
            "planned_quantity": job.planned_quantity,
            "started_at": _iso(state.first_started_at),
            "completed_at": _iso(state.completed_at),
            "created_at": job.created_at.isoformat(),
        })
    return {"contract": CONTRACT, "dataset": "jobs", "jobs": rows}


def events_dataset(since: str | None) -> dict:
    """Events that are final under the transaction-id watermark.

    Consumers upsert by ``id``. A changed epoch raises ``WatermarkEpochChanged``
    from ``extract_events``. A malformed token raises ``ValueError``.
    """

    events, token = extract_events(since)
    return {
        "contract": CONTRACT,
        "dataset": "events",
        "upsert_key": "id",
        "watermark": token,
        "events": [public_event(event) for event in events],
    }


def home_rows(body: dict) -> list[dict]:
    """One engine-result row per group, then the dashboard total. Not events."""

    rows = [_home_row(body, row, "group") for row in body["rows"]]
    if body["totals"] is not None:
        rows.append(_home_row(body, body["totals"], "total"))
    return rows


def chart_rows(body: dict) -> list[dict]:
    """One engine result per trend slice. Loss quantities are not added here."""

    scope = body.get("scope") or {}
    rows = []
    for point in body["trend"]:
        figure = point["oee"]
        rows.append({
            "contract": body["contract"],
            "definition": body["definition"],
            "period": body["period"]["key"],
            "scope_kind": scope.get("kind") or "",
            "scope_id": _text(scope.get("id")),
            "scope_name": scope.get("name") or "",
            "label": point["label"],
            "start": point["start"],
            "end": point["end"],
            "oee_available": bool(figure["available"]),
            "oee_numerator": figure["numerator"],
            "oee_denominator": figure["denominator"],
            "oee_reason": _text(figure["reason"]),
        })
    return rows


def public_event(event) -> dict:
    return {
        "id": str(event.id),
        "event_type": event.event_type,
        "occurred_at": event.occurred_at.isoformat(),
        "sequence": event.sequence,
        "txid": event.txid,
        "site_id": str(event.site_id),
        "station_id": _text(event.station_id),
        "job_id": _text(event.job_id),
        "product_id": _text(event.product_id),
        "operation_id": _text(event.operation_id),
        "cell_id": _text(event.cell_id),
        "quantity": event.quantity,
        "quantity_category": _text(event.quantity_category),
        "reason_id": _text(event.reason_id),
        "supersedes_id": _text(event.supersedes_id),
        "source": event.source,
    }


def to_csv(columns: tuple[str, ...], rows: list[dict]) -> str:
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(
        buffer, fieldnames=list(columns), lineterminator="\r\n", extrasaction="raise")
    writer.writeheader()
    for row in rows:
        writer.writerow({key: _cell(row[key]) for key in columns})
    return buffer.getvalue()


def _period(value: str | None) -> str:
    period = value or "today"
    if period not in PERIODS:
        raise ApiError("Unknown period.", code="validation_error", status_code=400,
                       details={"field": "period"})
    return period


def _home_row(body: dict, row: dict, role: str) -> dict:
    period = body["period"]
    counts = row["counts"]
    flat = {
        "contract": body["contract"],
        "definition": body["definition"],
        "period": period["key"],
        "period_start": _text(period["start"]),
        "period_end": _text(period["end"]),
        "row_role": role,
        "kind": row["kind"],
        "id": _text(row["id"]),
        "code": row["code"],
        "name": row["name"],
        "workstations": row["workstations"],
        "output": counts["output"],
        "scrap": counts["scrap"],
        "downtime_seconds": counts["downtime_seconds"],
        "counts_reason": _text(counts["reason"]),
    }
    for name in _FACTORS:
        figure = row[name]
        flat[f"{name}_available"] = bool(figure["available"])
        flat[f"{name}_numerator"] = figure["numerator"]
        flat[f"{name}_denominator"] = figure["denominator"]
        flat[f"{name}_reason"] = _text(figure["reason"])
    for name in _COSTS:
        figure = row["costs"][name]
        flat[f"{name}_amount"] = figure["amount"]
        flat[f"{name}_reason"] = _text(figure["reason"])
    return flat


def _text(value) -> str:
    if value is None:
        return ""
    return str(value)


def _iso(value) -> str:
    if value is None:
        return ""
    return value.isoformat()


def _cell(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    text = value if isinstance(value, str) else str(value)
    if text[:1] in _FORMULA:
        return "'" + text
    return text
