"""Optional catalogue and date filters for Home, the live overview, and records.

A missing catalogue id is an empty result with a reason. A value that is not
an id, or a date the server cannot read, is a validation error. Callers that
omit every filter keep the previous preset window.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.utils.dateparse import parse_datetime

from apps.core.errors import ApiError
from apps.masterdata.models import AssemblyCell, Operation, Product, ProductFamily, Site

_MAX_INTERVAL = timedelta(days=366)
_RANGE_PAIRS = (
    ("date_from", "date_to"),
    ("start", "end"),
    ("from", "to"),
)

HOME_QUERY_FIELDS = frozenset({
    "period", "department", "area", "zones",
    "product_id", "product_family_id", "operation_id",
    "date_from", "date_to", "start", "end", "from", "to",
})
_MAX_ZONES = 40
CHART_QUERY_FIELDS = HOME_QUERY_FIELDS | {"workstation"}
OVERVIEW_QUERY_FIELDS = HOME_QUERY_FIELDS
LIVE_QUERY_FIELDS = frozenset({"product_id", "product_family_id", "operation_id"})


@dataclass(frozen=True)
class CatalogueScope:
    """Jobs, sessions, and events that match the selected catalogue rows."""

    product_id: uuid.UUID | None
    family_id: uuid.UUID | None
    operation_id: uuid.UUID | None
    product_ids: frozenset[uuid.UUID] | None

    @property
    def active(self) -> bool:
        return any((self.product_id, self.family_id, self.operation_id))

    def matches_job(self, job) -> bool:
        if self.product_ids is not None and job.product_id not in self.product_ids:
            return False
        if self.operation_id is not None and job.operation_id != self.operation_id:
            return False
        return True

    def filter_events(self, queryset):
        if self.product_ids is not None:
            queryset = queryset.filter(product_id__in=self.product_ids)
        if self.operation_id is not None:
            queryset = queryset.filter(operation_id=self.operation_id)
        return queryset

    def filter_pauses(self, queryset):
        if self.product_ids is not None:
            queryset = queryset.filter(session__job__product_id__in=self.product_ids)
        if self.operation_id is not None:
            queryset = queryset.filter(session__job__operation_id=self.operation_id)
        return queryset


@dataclass(frozen=True)
class PreparedFilters:
    period: str
    department: str | None
    area: str | None
    workstation: str | None
    scope: CatalogueScope | None
    bounds: tuple[datetime, datetime] | None
    applied: dict
    catalogue_reason: str | None
    zones: tuple[str, ...] | None = None
    zone_reason: str | None = None


def blank_filters() -> dict:
    return {
        "product_id": None,
        "product_family_id": None,
        "operation_id": None,
        "date_from": None,
        "date_to": None,
        "zones": None,
    }


def applied_filters(product_id, family_id, operation_id, bounds, zones=None) -> dict:
    return {
        "product_id": None if product_id is None else str(product_id),
        "product_family_id": None if family_id is None else str(family_id),
        "operation_id": None if operation_id is None else str(operation_id),
        "date_from": None if bounds is None else bounds[0].isoformat(),
        "date_to": None if bounds is None else bounds[1].isoformat(),
        "zones": None if not zones else list(zones),
    }


def parse_zones(params) -> tuple[str, ...] | None:
    """Comma-separated area ids, plus ``none`` for workstations with no area.

    Duplicates collapse. A token that is not an id is a validation error.
    ``None`` means every zone.
    """

    raw = params.get("zones")
    if raw in (None, ""):
        return None
    tokens: list[str] = []
    seen: set[str] = set()
    for part in str(raw).split(","):
        token = part.strip()
        if not token:
            continue
        if token != "none":
            try:
                token = str(uuid.UUID(token))
            except (ValueError, TypeError) as exc:
                raise ApiError(
                    "zones must be ids.", code="validation_error", status_code=400,
                    details={"field": "zones"}) from exc
        if token in seen:
            continue
        seen.add(token)
        tokens.append(token)
    if len(tokens) > _MAX_ZONES:
        raise ApiError(
            "zones must be ids.", code="validation_error", status_code=400,
            details={"field": "zones"})
    return tuple(tokens) or None


def zone_reason_for(site, zones) -> str | None:
    """An id that is not an active area on this site. ``none`` is always a real choice."""

    if not zones or site is None:
        return None
    wanted = [uuid.UUID(token) for token in zones if token != "none"]
    if not wanted:
        return None
    found = AssemblyCell.objects.filter(
        site=site, is_active=True, pk__in=wanted).values_list("pk", flat=True)
    if len(set(found)) != len(wanted):
        return "unknown_area"
    return None


def optional_uuid(params, name):
    raw = params.get(name)
    if raw in (None, ""):
        return None
    try:
        return uuid.UUID(str(raw))
    except (ValueError, TypeError) as exc:
        raise ApiError(
            f"{name} must be an id.", code="validation_error", status_code=400,
            details={"field": name}) from exc


def one_uuid(params, *names):
    """The first populated alias. Two different values are rejected."""

    seen = None
    for name in names:
        raw = params.get(name)
        if raw in (None, ""):
            continue
        value = optional_uuid(params, name)
        if seen is not None and value != seen:
            raise ApiError(
                f"Use one of {', '.join(names)}.",
                code="validation_error", status_code=400,
                details={"fields": list(names)})
        seen = value
    return seen


def parse_bound(value, site, field, *, inclusive_date=False):
    """A timezone-aware instant, or a site-local calendar date.

    A date used as an end covers that whole local day (the instant returned is
    the start of the next day). A timezone-aware timestamp is used as given.
    """

    if not value or not isinstance(value, str):
        raise ApiError(
            f"{field} is required.", code="validation_error", status_code=400,
            details={"field": field})
    text = value.strip()
    if "T" not in text and " " not in text:
        try:
            day = date.fromisoformat(text)
        except ValueError:
            raise ApiError(
                f"{field} must be a date or a timezone-aware time.",
                code="validation_error", status_code=400,
                details={"field": field}) from None
        zone = ZoneInfo(site.time_zone)
        moment = datetime.combine(day, time.min, tzinfo=zone)
        if inclusive_date:
            moment += timedelta(days=1)
        return moment.astimezone(UTC)
    parsed = parse_datetime(text)
    if parsed is None or parsed.tzinfo is None:
        raise ApiError(
            f"{field} must be a timezone-aware time.", code="validation_error",
            status_code=400, details={"field": field})
    return parsed


def optional_range(params, site):
    """One free date range, or None when the caller kept a preset window.

    ``date_from``/``date_to``, ``start``/``end``, and ``from``/``to`` are the
    same window. Only one pair may be set.
    """

    found = []
    for start_name, end_name in _RANGE_PAIRS:
        start_raw = params.get(start_name) or ""
        end_raw = params.get(end_name) or ""
        if start_raw or end_raw:
            found.append((start_name, end_name, start_raw, end_raw))
    if not found:
        return None
    if len(found) > 1:
        raise ApiError(
            "Use one date range.", code="validation_error", status_code=400,
            details={"fields": ["date_from", "start", "from"]})
    start_name, end_name, start_raw, end_raw = found[0]
    if not start_raw or not end_raw:
        missing = start_name if not start_raw else end_name
        raise ApiError(
            f"{missing} is required.", code="validation_error", status_code=400,
            details={"field": missing})
    if site is None:
        raise ApiError("No site is configured.", code="not_found", status_code=404)
    start = parse_bound(start_raw, site, start_name)
    end = parse_bound(end_raw, site, end_name, inclusive_date=True)
    if end <= start:
        raise ApiError(
            "end must be after start.", code="validation_error", status_code=400,
            details={"field": end_name})
    if end - start > _MAX_INTERVAL:
        raise ApiError(
            "The period is longer than 366 days.", code="validation_error",
            status_code=400, details={"field": end_name})
    return start, end


def catalogue_scope(product_id, family_id, operation_id):
    """Return ``(scope, empty_reason)``. No ids means no catalogue filter."""

    if product_id is None and family_id is None and operation_id is None:
        return None, None
    if product_id is not None and not Product.objects.filter(pk=product_id).exists():
        return None, "unknown_product"
    if family_id is not None and not ProductFamily.objects.filter(pk=family_id).exists():
        return None, "unknown_product_family"
    if operation_id is not None and not Operation.objects.filter(pk=operation_id).exists():
        return None, "unknown_operation"
    product_ids = None
    if family_id is not None:
        product_ids = set(
            Product.objects.filter(family_id=family_id).values_list("pk", flat=True))
    if product_id is not None:
        product_ids = {product_id} if product_ids is None else product_ids & {product_id}
    if product_ids is not None:
        product_ids = frozenset(product_ids)
    scope = CatalogueScope(
        product_id=product_id, family_id=family_id, operation_id=operation_id,
        product_ids=product_ids)
    return scope, None


def prepare_filters(params, *, site, periods, default_period: str) -> PreparedFilters:
    raw_period = params.get("period") or ""
    bounds = optional_range(params, site)
    if raw_period and raw_period not in (*periods, "custom"):
        raise ApiError(
            "Unknown period.", code="validation_error", status_code=400,
            details={"field": "period"})
    if bounds is not None:
        period = "custom"
    elif raw_period == "custom":
        raise ApiError(
            "start and end are required.", code="validation_error", status_code=400,
            details={"field": "start"})
    else:
        period = raw_period or default_period
    product_id = optional_uuid(params, "product_id")
    family_id = optional_uuid(params, "product_family_id")
    operation_id = optional_uuid(params, "operation_id")
    scope, reason = catalogue_scope(product_id, family_id, operation_id)
    zones = parse_zones(params)
    return PreparedFilters(
        period=period,
        department=params.get("department") or None,
        area=params.get("area") or None,
        workstation=params.get("workstation") or None,
        scope=None if reason else scope,
        bounds=bounds,
        applied=applied_filters(product_id, family_id, operation_id, bounds, zones),
        catalogue_reason=reason,
        zones=zones,
        zone_reason=zone_reason_for(site, zones),
    )


def filter_options() -> dict:
    """Active families, products, and operations for the filter bar. Three queries."""

    families = ProductFamily.objects.filter(is_active=True).order_by("code")
    products = Product.objects.filter(is_active=True).order_by("code")
    operations = Operation.objects.filter(is_active=True).order_by("code")
    return {
        "product_families": [
            {"id": str(row.id), "code": row.code, "name": row.name} for row in families
        ],
        "products": [
            {
                "id": str(row.id),
                "code": row.code,
                "name": row.name,
                "product_family_id": (
                    None if row.family_id is None else str(row.family_id)),
            }
            for row in products
        ],
        "operations": [
            {"id": str(row.id), "code": row.code, "name": row.name} for row in operations
        ],
    }


def site_for_dates():
    return Site.objects.order_by("code").first()


def coerce_record_bound(value, field, *, end: bool):
    """A records-endpoint instant. A calendar date uses the site time zone.

    An end date covers that local day. The returned instant is exclusive
    (the start of the next day) so callers can filter with ``__lt``.
    A timezone-aware timestamp is returned as given.
    """

    text = value.strip()
    if "T" not in text and " " not in text:
        site = site_for_dates()
        if site is None:
            raise ApiError("No site is configured.", code="not_found", status_code=404)
        try:
            day = date.fromisoformat(text)
        except ValueError:
            raise ApiError(
                f"{field} must be a date or a timezone-aware time.",
                code="validation_error", status_code=400,
                details={"field": field}) from None
        zone = ZoneInfo(site.time_zone)
        moment = datetime.combine(day, time.min, tzinfo=zone)
        if end:
            moment += timedelta(days=1)
        return moment.astimezone(UTC), True
    parsed = parse_datetime(text)
    if parsed is None or parsed.tzinfo is None:
        raise ApiError(
            f"{field} must be a timezone-aware time.", code="validation_error",
            status_code=400, details={"field": field})
    return parsed, False


def pick_record_bound(params, primary, alias, *, end: bool):
    """``primary`` keeps its existing parser. ``alias`` also accepts a date."""

    raw_primary = params.get(primary) or ""
    raw_alias = params.get(alias) or ""
    if raw_primary and raw_alias and raw_primary != raw_alias:
        raise ApiError(
            f"Use {primary} or {alias}, not both.",
            code="validation_error", status_code=400,
            details={"fields": [primary, alias]})
    if raw_primary:
        parsed = parse_datetime(raw_primary) if isinstance(raw_primary, str) else None
        if parsed is None or parsed.tzinfo is None:
            raise ApiError(
                f"{primary} must be a timezone-aware time.",
                code="validation_error", status_code=400,
                details={"field": primary})
        return parsed, False
    if not raw_alias:
        return None, False
    return coerce_record_bound(raw_alias, alias, end=end)
