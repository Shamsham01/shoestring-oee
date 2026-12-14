"""Versioned reporting extract. Supervisor session or read-only export token.

OEE rows are the Home and chart payloads. Event rows are the watermark extract.
Dimension endpoints support star-schema lookups for Power BI. Anonymous calls
without a valid ``EXPORT_API_TOKEN`` stay 401.
"""

from django.http import HttpResponse
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.authentication import SessionAuthentication
from apps.accounts.permissions import IsDashboardViewer
from apps.core.errors import ApiError
from apps.jobs.views import _require_single_site
from apps.masterdata.models import Site
from apps.oee.dashboard import PERIODS, _site
from apps.oee.filters import CHART_QUERY_FIELDS, HOME_QUERY_FIELDS, prepare_filters
from apps.reporting.contract import CONTRACT
from apps.reporting.datasets import (
    CHART_COLUMNS,
    EVENT_COLUMNS,
    HOME_COLUMNS,
    JOB_COLUMNS,
    PRODUCT_COLUMNS,
    REASON_COLUMNS,
    STATION_COLUMNS,
    chart_rows,
    charts_dataset,
    events_dataset,
    home_dataset,
    home_rows,
    jobs_dataset,
    products_dataset,
    reasons_dataset,
    stations_dataset,
    to_csv,
)
from apps.reporting.export_auth import CanReadExport, apply_export_cache_headers
from apps.reporting.labour import (
    CSV_COLUMNS,
    csv_rows,
    labour_report,
    parse_operator,
    parse_uuid,
    parse_window,
)
from apps.reporting.watermark import WatermarkEpochChanged

_FORMAT = OpenApiParameter(
    name="format", type=str, required=False,
    description="json (default) or csv. csv is a download of the same read.")
_PERIOD = OpenApiParameter(
    name="period", type=str, required=False,
    description="today, current_shift, last_7_days, or last_30_days. The default is today. "
                "A date range (start/end, date_from/date_to, or from/to) selects a custom window.")
_DEPARTMENT = OpenApiParameter(name="department", type=str, required=False)
_AREA = OpenApiParameter(name="area", type=str, required=False)
_PRODUCT = OpenApiParameter(name="product_id", type=str, required=False)
_FAMILY = OpenApiParameter(name="product_family_id", type=str, required=False)
_OPERATION = OpenApiParameter(name="operation_id", type=str, required=False)
_DATE_FROM = OpenApiParameter(name="date_from", type=str, required=False)
_DATE_TO = OpenApiParameter(name="date_to", type=str, required=False)


class _Export(APIView):
    permission_classes = [CanReadExport]
    authentication_classes = [SessionAuthentication]
    http_method_names = ["get", "head", "options"]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        _require_single_site()
        chosen = getattr(request, "export_format", "json")
        if chosen not in {"json", "csv"}:
            raise ApiError("format must be json or csv.", code="validation_error",
                           status_code=400, details={"field": "format"})

    def perform_content_negotiation(self, request, force=False):
        # ``format`` chooses json or csv. It is not a DRF renderer suffix.
        chosen = request._request.GET.get("format", "json")
        request.export_format = chosen
        if "format" in request._request.GET:
            query = request._request.GET.copy()
            query.pop("format")
            request._request.GET = query
        return super().perform_content_negotiation(request, force=force)

    def _respond(self, body, *, filename, columns, rows, watermark=None):
        chosen = getattr(self.request, "export_format", "json")
        if chosen not in {"json", "csv"}:
            raise ApiError("format must be json or csv.", code="validation_error",
                           status_code=400, details={"field": "format"})
        if chosen == "csv":
            response = HttpResponse(to_csv(columns, rows), content_type="text/csv; charset=utf-8")
            response["Content-Disposition"] = f'attachment; filename="{filename}"'
        else:
            response = Response(body)
        response["X-Export-Contract"] = CONTRACT
        if body.get("definition"):
            response["X-Export-Definition"] = body["definition"]
        if watermark:
            response["X-Export-Watermark"] = watermark
            response["X-Export-Upsert-Key"] = "id"
        return apply_export_cache_headers(response)


def _unknown(request, allowed):
    unknown = set(request.query_params) - allowed
    if unknown:
        raise ApiError("Unknown filter.", code="validation_error", status_code=400,
                       details={"fields": sorted(unknown)})


def _optional(request, name):
    value = request.query_params.get(name)
    return value or None


class HomeExportView(_Export):
    @extend_schema(
        summary="Export the Home dashboard for the same filters",
        parameters=[
            _FORMAT, _PERIOD, _DEPARTMENT, _AREA, _PRODUCT, _FAMILY, _OPERATION,
            _DATE_FROM, _DATE_TO,
        ],
    )
    def get(self, request):
        _unknown(request, HOME_QUERY_FIELDS)
        prepared = prepare_filters(
            request.query_params, site=_site(), periods=PERIODS, default_period="today")
        body = home_dataset(
            period=prepared.period,
            department=prepared.department,
            area=prepared.area,
            zones=prepared.zones,
            zone_reason=prepared.zone_reason,
            scope=prepared.scope,
            bounds=prepared.bounds,
            applied=prepared.applied,
            catalogue_reason=prepared.catalogue_reason,
        )
        return self._respond(
            body, filename="shoestring-oee-home.csv", columns=HOME_COLUMNS, rows=home_rows(body))


class ChartsExportView(_Export):
    @extend_schema(
        summary="Export the trend slices for the same filters",
        parameters=[
            _FORMAT, _PERIOD, _DEPARTMENT, _AREA, _PRODUCT, _FAMILY, _OPERATION,
            _DATE_FROM, _DATE_TO,
            OpenApiParameter(name="workstation", type=str, required=False),
        ],
    )
    def get(self, request):
        _unknown(request, CHART_QUERY_FIELDS)
        prepared = prepare_filters(
            request.query_params, site=_site(), periods=PERIODS, default_period="today")
        body = charts_dataset(
            period=prepared.period,
            department=prepared.department,
            area=prepared.area,
            workstation=prepared.workstation,
            zones=prepared.zones,
            zone_reason=prepared.zone_reason,
            scope=prepared.scope,
            bounds=prepared.bounds,
            applied=prepared.applied,
            catalogue_reason=prepared.catalogue_reason,
        )
        return self._respond(
            body, filename="shoestring-oee-charts.csv",
            columns=CHART_COLUMNS, rows=chart_rows(body))


class EventsExportView(_Export):
    @extend_schema(
        summary="Incremental event extract using the transaction-id watermark",
        parameters=[
            _FORMAT,
            OpenApiParameter(
                name="since", type=str, required=False,
                description="Previous watermark token. Omit it for a full extract."),
        ],
    )
    def get(self, request):
        _unknown(request, {"since"})
        since = _optional(request, "since")
        try:
            body = events_dataset(since)
        except WatermarkEpochChanged:
            raise ApiError(
                "The database was restored. Reload the full extract with no since token.",
                code="watermark_epoch_changed", status_code=409) from None
        except ValueError:
            raise ApiError("since is not a watermark token.", code="validation_error",
                           status_code=400, details={"field": "since"}) from None
        return self._respond(
            body, filename="shoestring-oee-events.csv", columns=EVENT_COLUMNS,
            rows=body["events"], watermark=body["watermark"])


class StationsExportView(_Export):
    @extend_schema(summary="Workstation and hierarchy lookup for event extracts")
    def get(self, request):
        _unknown(request, set())
        body = stations_dataset()
        return self._respond(
            body, filename="shoestring-oee-stations.csv", columns=STATION_COLUMNS,
            rows=body["stations"])


class ProductsExportView(_Export):
    @extend_schema(summary="Product catalogue lookup for event extracts")
    def get(self, request):
        _unknown(request, set())
        body = products_dataset()
        return self._respond(
            body, filename="shoestring-oee-products.csv", columns=PRODUCT_COLUMNS,
            rows=body["products"])


class ReasonsExportView(_Export):
    @extend_schema(summary="Reason code lookup for event extracts")
    def get(self, request):
        _unknown(request, set())
        body = reasons_dataset()
        return self._respond(
            body, filename="shoestring-oee-reasons.csv", columns=REASON_COLUMNS,
            rows=body["reasons"])


class JobsExportView(_Export):
    @extend_schema(
        summary="Production job lookup for event extracts",
        parameters=[
            OpenApiParameter(
                name="updated_since", type=str, required=False,
                description="Include jobs with updated_at at or after this time (ISO 8601)."),
            OpenApiParameter(
                name="since", type=str, required=False,
                description="Alias for updated_since."),
        ],
    )
    def get(self, request):
        _unknown(request, {"updated_since", "since"})
        updated_since = _optional(request, "updated_since") or _optional(request, "since")
        body = jobs_dataset(updated_since=updated_since)
        return self._respond(
            body, filename="shoestring-oee-jobs.csv", columns=JOB_COLUMNS, rows=body["jobs"])


_LABOUR_FILTERS = {
    "from", "to", "site_id", "workstation_id", "product_id", "product_family_id",
    "operation_id", "operator_id",
}


class LabourReportView(APIView):
    """Labour minutes, good units, and unit cost. Not an OEE figure.

    Operator, supervisor, administrator, and reporting may read it. A missing
    labour rate or catalogue cost is null. CSV uses the same filters.
    """

    permission_classes = [IsAuthenticated, IsDashboardViewer]
    http_method_names = ["get", "head", "options"]
    export_csv = False

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        _require_single_site()
        chosen = getattr(request, "export_format", "json")
        if self.export_csv:
            chosen = "csv"
            request.export_format = "csv"
        if chosen not in {"json", "csv"}:
            raise ApiError("format must be json or csv.", code="validation_error",
                           status_code=400, details={"field": "format"})

    def perform_content_negotiation(self, request, force=False):
        chosen = "csv" if self.export_csv else request._request.GET.get("format", "json")
        request.export_format = chosen
        if "format" in request._request.GET:
            query = request._request.GET.copy()
            query.pop("format")
            request._request.GET = query
        return super().perform_content_negotiation(request, force=force)

    @extend_schema(
        summary="Labour productivity and unit cost",
        parameters=[
            _FORMAT,
            OpenApiParameter(name="from", type=str, required=False,
                             description="Inclusive start. A date or a timezone-aware time."),
            OpenApiParameter(name="to", type=str, required=False,
                             description="Exclusive end. A date covers that whole local day."),
            OpenApiParameter(name="site_id", type=str, required=False),
            OpenApiParameter(name="workstation_id", type=str, required=False),
            OpenApiParameter(name="product_id", type=str, required=False),
            OpenApiParameter(name="product_family_id", type=str, required=False),
            OpenApiParameter(name="operation_id", type=str, required=False),
            OpenApiParameter(name="operator_id", type=str, required=False),
        ],
    )
    def get(self, request):
        _unknown(request, _LABOUR_FILTERS)
        site = Site.objects.order_by("code").first()
        start, end = parse_window(
            request.query_params.get("from") or None,
            request.query_params.get("to") or None,
            site)
        body = labour_report(
            site=site,
            start=start,
            end=end,
            now=timezone.now(),
            site_id=parse_uuid(request.query_params.get("site_id"), "site_id"),
            workstation_id=parse_uuid(request.query_params.get("workstation_id"), "workstation_id"),
            product_id=parse_uuid(request.query_params.get("product_id"), "product_id"),
            product_family_id=parse_uuid(
                request.query_params.get("product_family_id"), "product_family_id"),
            operation_id=parse_uuid(request.query_params.get("operation_id"), "operation_id"),
            operator_id=parse_operator(request.query_params.get("operator_id")),
        )
        chosen = "csv" if self.export_csv else getattr(request, "export_format", "json")
        if chosen == "csv":
            response = HttpResponse(
                to_csv(CSV_COLUMNS, csv_rows(body)), content_type="text/csv; charset=utf-8")
            response["Content-Disposition"] = 'attachment; filename="shoestring-oee-labour.csv"'
            return response
        return Response(body)
