"""Read-only OEE. Nothing here stores or sets a figure."""

from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.utils.dateparse import parse_datetime
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsDashboardViewer, IsProduction, IsSupervisor
from apps.accounts.roles import Role, has_role
from apps.core.errors import ApiError
from apps.jobs.views import _require_single_site
from apps.oee.assemble import job_run, workstation_period
from apps.oee.dashboard import PERIODS, _site, charts, home, live
from apps.oee.day_jobs import day_jobs
from apps.oee.filters import (
    CHART_QUERY_FIELDS,
    HOME_QUERY_FIELDS,
    LIVE_QUERY_FIELDS,
    OVERVIEW_QUERY_FIELDS,
    filter_options,
    prepare_filters,
)
from apps.oee.operator import operator_panel
from apps.oee.overview import OVERVIEW_PERIODS, overview
from apps.oee.timeline import get_station, parse_day, workstation_timeline
from apps.oee.unexplained import unexplained_queue

_MAX_INTERVAL = timedelta(days=366)


class _Read(APIView):
    permission_classes = [IsAuthenticated, IsProduction]
    http_method_names = ["get", "head", "options"]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        _require_single_site()


class WorkstationPeriodView(_Read):
    def get(self, request, station_id):
        start = _time(request.query_params.get("start"), "start")
        end = _time(request.query_params.get("end"), "end")
        if end <= start:
            raise ApiError("end must be after start.", code="validation_error", status_code=400,
                           details={"field": "end"})
        if end - start > _MAX_INTERVAL:
            raise ApiError("The period is longer than 366 days.", code="validation_error",
                           status_code=400, details={"field": "end"})
        return Response(workstation_period(station_id, start, end))


class WorkstationTimelineView(_Read):
    """One site-local day at one workstation, split by shift. Idle gaps are derived."""

    def get(self, request, station_id):
        _known(request, {"date"})
        station = get_station(station_id)
        day = parse_day(request.query_params.get("date"), station)
        return Response(workstation_timeline(station.id, day))


class WorkstationDayJobsView(_Read):
    """The jobs that belong to one site-local day at this workstation."""

    def get(self, request, station_id):
        _known(request, {"date"})
        return Response(day_jobs(station_id, request.query_params.get("date")))


class UnexplainedIdleView(_Read):
    """Idle time above the threshold with no declared reason. Supervisors only."""

    permission_classes = [IsAuthenticated, IsSupervisor]

    def get(self, request):
        from apps.notifications.scope import queue_scope

        _known(request, {"workstation", "date", "date_from", "date_to", "scope"})
        params = request.query_params
        scope = params.get("scope") or "mine"
        if scope not in ("mine", "all"):
            raise ApiError("scope must be mine or all.", code="validation_error",
                           status_code=400, details={"field": "scope"})
        station_ids, info = queue_scope(request.user, scope)
        body = unexplained_queue(
            station_id=params.get("workstation") or None,
            day=params.get("date"),
            date_from=params.get("date_from"),
            date_to=params.get("date_to"),
            station_ids=station_ids,
        )
        body["scope"] = info
        return Response(body)


class JobRunView(_Read):
    def get(self, request, job_id):
        return Response(job_run(job_id))


class OperatorPanelView(_Read):
    def get(self, request):
        _known(request, {"job", "workstation", "scope"})
        job_id = request.query_params.get("job")
        station_id = request.query_params.get("workstation")
        if not job_id:
            raise ApiError("job is required.", code="validation_error", status_code=400,
                           details={"field": "job"})
        if not station_id:
            raise ApiError("workstation is required.", code="validation_error",
                           status_code=400, details={"field": "workstation"})
        scope = request.query_params.get("scope") or "run"
        return Response(operator_panel(job_id=job_id, station_id=station_id, scope=scope))


class _SupervisorRead(APIView):
    """Home and dashboards. Operators do not receive costs or these reads."""

    permission_classes = [IsAuthenticated, IsSupervisor]
    http_method_names = ["get", "head", "options"]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        _require_single_site()


class HomeView(_SupervisorRead):
    def get(self, request):
        _known(request, HOME_QUERY_FIELDS)
        prepared = prepare_filters(
            request.query_params, site=_site(), periods=PERIODS, default_period="today")
        return Response(home(
            period=prepared.period,
            department=prepared.department,
            area=prepared.area,
            scope=prepared.scope,
            bounds=prepared.bounds,
            applied=prepared.applied,
            catalogue_reason=prepared.catalogue_reason,
            zones=prepared.zones,
            zone_reason=prepared.zone_reason,
        ))


class ChartsView(_SupervisorRead):
    def get(self, request):
        _known(request, CHART_QUERY_FIELDS)
        prepared = prepare_filters(
            request.query_params, site=_site(), periods=PERIODS, default_period="today")
        return Response(charts(
            period=prepared.period,
            department=prepared.department,
            area=prepared.area,
            workstation=prepared.workstation,
            scope=prepared.scope,
            bounds=prepared.bounds,
            applied=prepared.applied,
            catalogue_reason=prepared.catalogue_reason,
            zones=prepared.zones,
            zone_reason=prepared.zone_reason,
        ))


class LiveView(_SupervisorRead):
    def get(self, request):
        _known(request, LIVE_QUERY_FIELDS)
        prepared = prepare_filters(
            request.query_params, site=_site(), periods=PERIODS, default_period="today")
        return Response(live(
            scope=prepared.scope, catalogue_reason=prepared.catalogue_reason))


class _OverviewRead(APIView):
    """Live hierarchy. Shop-floor roles may read it.

    Money (sales value and margin) is added to ``headline`` only for the roles
    that already see costs on Home; the rest get the same cards without it.
    """

    permission_classes = [IsAuthenticated, IsDashboardViewer]
    http_method_names = ["get", "head", "options"]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        _require_single_site()


class OverviewView(_OverviewRead):
    def get(self, request):
        _known(request, OVERVIEW_QUERY_FIELDS)
        prepared = prepare_filters(
            request.query_params, site=_site(), periods=OVERVIEW_PERIODS,
            default_period="current_shift")
        start = end = None
        if prepared.bounds is not None:
            start, end = prepared.bounds
        return Response(overview(
            period=prepared.period,
            department=prepared.department,
            area=prepared.area,
            start=start,
            end=end,
            scope=prepared.scope,
            applied=prepared.applied,
            catalogue_reason=prepared.catalogue_reason,
            zones=prepared.zones,
            zone_reason=prepared.zone_reason,
            # Money stays with the roles that already see costs elsewhere. An
            # operator or a reporting-only user gets the same headline without it.
            include_costs=has_role(request.user, Role.SUPERVISOR, Role.ADMINISTRATOR),
        ))


class FilterOptionsView(_OverviewRead):
    """Families, products, and operations for the Home and overview filter bar."""

    def get(self, request):
        _known(request, set())
        return Response(filter_options())


def _known(request, allowed):
    unknown = set(request.query_params) - allowed
    if unknown:
        raise ApiError("Unknown filter.", code="validation_error", status_code=400,
                       details={"fields": sorted(unknown)})


def _bound(value, site, field, *, inclusive_date=False):
    """A timezone-aware instant, or a site-local calendar date.

    A date used as ``end`` covers that whole local day (the instant returned is
    the start of the next day). A timezone-aware timestamp is used as given.
    A date-only value is not parsed as a naive timestamp.
    """

    if not value or not isinstance(value, str):
        raise ApiError(f"{field} is required.", code="validation_error", status_code=400,
                       details={"field": field})
    text = value.strip()
    if "T" not in text and " " not in text:
        try:
            day = date.fromisoformat(text)
        except ValueError:
            raise ApiError(f"{field} must be a date or a timezone-aware time.",
                           code="validation_error", status_code=400,
                           details={"field": field}) from None
        zone = ZoneInfo(site.time_zone)
        moment = datetime.combine(day, time.min, tzinfo=zone)
        if inclusive_date:
            moment += timedelta(days=1)
        return moment.astimezone(UTC)
    parsed = parse_datetime(text)
    if parsed is None or parsed.tzinfo is None:
        raise ApiError(f"{field} must be a timezone-aware time.", code="validation_error",
                       status_code=400, details={"field": field})
    return parsed


def _time(value, field):
    if not value:
        raise ApiError(f"{field} is required.", code="validation_error", status_code=400,
                       details={"field": field})
    parsed = parse_datetime(value) if isinstance(value, str) else None
    if parsed is None or parsed.tzinfo is None:
        raise ApiError(f"{field} must be a timezone-aware time.", code="validation_error",
                       status_code=400, details={"field": field})
    return parsed
