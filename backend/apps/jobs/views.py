"""Production REST API. Each command calls the existing service and returns its result.

The view does not decide state transitions. It checks the caller, the JSON types,
and the idempotency key, then hands the request to ``apps.jobs.services``.
"""

from django.db.models import Case, IntegerField, Q, Value, When
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.accounts.permissions import IsProduction
from apps.accounts.roles import Role, has_role
from apps.core.errors import ApiError
from apps.events.models import ProductionEvent
from apps.jobs.actor import Actor
from apps.jobs.models import (
    JobStatus,
    ProductionJob,
    ProductionSession,
    SessionState,
    WorkstationState,
)
from apps.jobs.scan import create_and_start_from_scan, resolve_scan
from apps.jobs.serializers import (
    CatalogueSerializer,
    CommandResponseSerializer,
    CompleteSerializer,
    CreateJobSerializer,
    EventSerializer,
    JobSerializer,
    PauseReasonSerializer,
    QuantityCommandSerializer,
    ReasonCodeSerializer,
    ResumeSerializer,
    RevisePlanSerializer,
    ScanCreateSerializer,
    SessionSerializer,
    SplitJobSerializer,
    StartSerializer,
    StationDetailSerializer,
    StationSerializer,
    SuspendSerializer,
)
from apps.jobs.services import (
    complete_job,
    create_job,
    pause_job,
    record_quantity,
    resume_job,
    revise_job_plan,
    set_pause_reason,
    split_remaining_plan,
    start_job,
    suspend_job,
)
from apps.masterdata.hierarchy import workstation_payload
from apps.masterdata.models import Operation, Product, ReasonCode, Site, Station
from apps.oee.assemble import job_order_fulfillment_good

_FORBIDDEN = frozenset({
    "classification", "classification_status", "recorded_by", "source", "actor_method",
    "oee_treatment",
})


class ProductionPagination(PageNumberPagination):
    page_size = 50
    page_size_query_param = "page_size"
    max_page_size = 100


def _actor(request):
    return Actor(request.user)


def _require_single_site():
    """Phase 3a has no per-user site list. A second site is refused, not listed."""
    if len(Site.objects.order_by("pk").values_list("pk", flat=True)[:2]) > 1:
        raise ApiError(
            "This installation has more than one site. Production stays off until "
            "only one site remains.",
            code="multiple_sites", status_code=409)


class _Production(APIView):
    permission_classes = [IsAuthenticated, IsProduction]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        _require_single_site()


def _key(request):
    key = request.headers.get("Idempotency-Key")
    if not isinstance(key, str) or not key.strip():
        raise ApiError("Idempotency-Key is required.", code="idempotency_key_required",
                       status_code=400)
    return key


def _object(request, allowed):
    data = request.data
    if not isinstance(data, dict):
        raise ApiError("The request body must be a JSON object.", code="validation_error",
                       status_code=400)
    unknown = set(data) - set(allowed)
    if unknown & _FORBIDDEN:
        raise ApiError("The request tries to set a field the server assigns.",
                       code="validation_error", status_code=400,
                       details={"fields": sorted(unknown & _FORBIDDEN)})
    if unknown:
        raise ApiError("The request contains fields the server does not accept.",
                       code="validation_error", status_code=400,
                       details={"fields": sorted(unknown)})
    return data


def _json_bool(data, field):
    if field in data and not isinstance(data[field], bool):
        raise ApiError(f"{field} must be a JSON boolean.", code="validation_error",
                       status_code=400, details={"field": field})


def _json_int(data, field, *, allow_none=False):
    if field not in data:
        return
    value = data[field]
    if value is None and allow_none:
        return
    if isinstance(value, bool) or not isinstance(value, int):
        raise ApiError(f"{field} must be a whole number.", code="validation_error",
                       status_code=400, details={"field": field})


def _validated(serializer_class, data):
    serializer = serializer_class(data=data)
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data


def _operator_name(user):
    if user is None:
        return None
    name = f"{user.first_name} {user.last_name}".strip()
    return name or user.get_username()


def _whole_payload_value(payload, field):
    value = payload.get(field)
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _event_data(event):
    # Read fields off the stored row. The payload itself is not returned.
    payload = event.payload or {}
    station = event.station
    reason = event.reason
    method = payload.get("method")
    batch_complete = (event.event_type == "SESSION_SUSPENDED"
                      and payload.get("batch_complete") is True)
    reason_name = None if reason is None else reason.name
    if batch_complete:
        reason_name = "Step batch complete"
    note = payload.get("suspend_reason_note")
    if isinstance(note, str) and note.strip():
        if reason is not None and reason.code == "S-OTH":
            reason_name = note.strip()
        elif reason_name:
            reason_name = f"{reason_name}: {note.strip()}"
    return {
        "id": event.id,
        "event_type": event.event_type,
        "occurred_at": event.occurred_at,
        "received_at": event.received_at,
        "sequence": event.sequence,
        "command_id": event.command_id,
        "command_index": event.command_index,
        "job_sequence": event.job_sequence,
        "station_sequence": event.station_sequence,
        "session_id": event.session_id,
        "station": None if station is None else station.id,
        "station_code": None if station is None else station.code,
        "station_name": None if station is None else station.name,
        "operator_id": event.recorded_by_id,
        "operator_name": _operator_name(event.recorded_by),
        "reason": None if reason is None else reason.id,
        "reason_code": None if reason is None else reason.code,
        "reason_name": reason_name,
        "quantity": event.quantity,
        "quantity_category": event.quantity_category,
        "quantity_method": method if isinstance(method, str) else None,
        "quantity_entered": _whole_payload_value(payload, "entered"),
        "supersedes": event.supersedes_id,
        "client_occurred_at": payload.get("client_occurred_at"),
        **({"batch_complete": True} if batch_complete else {}),
    }


def _session_data(session):
    if session is None:
        return None
    return {
        "id": session.id,
        "job": session.job_id,
        "station": session.station_id,
        "state": session.state,
        "started_at": session.started_at,
        "ended_at": session.ended_at,
        "end_reason": session.end_reason,
    }


def _open_pause(session):
    if session is None:
        return None
    pause = session.pauses.select_related("reason").filter(ended_at__isnull=True).first()
    if pause is None:
        return None
    reason = pause.reason
    return {
        "pause_event": pause.pause_event_id,
        "started_at": pause.started_at,
        "classification": pause.classification,
        "classification_status": pause.classification_status,
        "reason": None if reason is None else reason.id,
        "reason_code": None if reason is None else reason.code,
        "reason_name": None if reason is None else reason.name,
    }


_JOB_WITH = ("state", "state__current_session", "product", "operation", "station",
             "quality_policy", "order")


def _job_data(job):
    state = job.state
    session = state.current_session
    station = job.station
    return {
        "id": job.id,
        "job_number": job.job_number,
        "site": job.site_id,
        "product": job.product_id,
        "product_code": job.product.code,
        "product_name": job.product.name,
        "product_unit_of_measure": job.product.unit_of_measure,
        "operation": job.operation_id,
        "operation_code": job.operation.code,
        "operation_name": job.operation.name,
        "cell": job.cell_id,
        "station": None if station is None else station.id,
        "station_code": None if station is None else station.code,
        "station_name": None if station is None else station.name,
        "quantity_mode": job.quantity_mode,
        "planned_quantity": job.planned_quantity,
        "external_reference": job.external_reference,
        "status": state.status,
        "processed_total": state.processed_total,
        "good_total": job_order_fulfillment_good(job, state),
        "current_planned_quantity": state.current_planned_quantity,
        "current_session": None if session is None else session.id,
        "current_session_status": None if session is None else session.state,
        "open_pause": _open_pause(session),
        "short_closed": state.short_closed,
        "over_produced": state.over_produced,
        "completed_at": state.completed_at,
        "quality_policy": job.quality_policy.code,
        "quality_policy_version": job.quality_policy.version,
        "quality_policy_effective_at": job.quality_policy.effective_at,
        "order": job.order_id,
        "order_number": None if job.order_id is None else job.order.order_number,
        "step_sequence": job.step_sequence,
    }


def _stored_events(events):
    rows = list(events)
    if not rows:
        return rows
    loaded = {row.id: row for row in ProductionEvent.objects.filter(
        pk__in=[row.id for row in rows]).select_related("station", "recorded_by", "reason")}
    return [loaded[row.id] for row in rows]


def _command_body(result):
    job = ProductionJob.objects.select_related(*_JOB_WITH).get(pk=result.job.pk)
    session = result.session
    if session is not None:
        session = ProductionSession.objects.filter(pk=session.pk).first()
    return {
        "events": [_event_data(event) for event in _stored_events(result.events)],
        "session": _session_data(session),
        "job": _job_data(job),
    }


def _command_response(result):
    response = Response(_command_body(result), status=201 if result.created else 200)
    if not result.created:
        response["Idempotent-Replayed"] = "true"
    return response


def _search(request):
    search = request.query_params.get("search", "")
    if len(search) > 64:
        raise ApiError("search is too long.", code="validation_error", status_code=400,
                       details={"field": "search"})
    return search


def _uuid_param(request, name):
    raw = request.query_params.get(name)
    if raw in (None, ""):
        return None
    try:
        import uuid
        return uuid.UUID(raw)
    except (ValueError, TypeError):
        raise ApiError(f"{name} must be an id.", code="validation_error", status_code=400,
                       details={"field": name}) from None


class _Page(_Production):
    pagination_class = ProductionPagination

    def _page(self, request, rows):
        paginator = self.pagination_class()
        page = paginator.paginate_queryset(rows, request, view=self)
        return paginator, page


_COMMAND = dict(responses={201: CommandResponseSerializer, 200: CommandResponseSerializer})


class StationListView(_Page):
    @extend_schema(summary="Active workstations", parameters=[
        OpenApiParameter(name="search", required=False, type=str),
        OpenApiParameter(name="include_inactive", required=False, type=bool),
        OpenApiParameter(name="area", required=False, type=str, description="Assembly area id"),
    ], responses={200: StationSerializer})
    def get(self, request):
        rows = Station.objects.select_related(
            "site", "cell", "cell__department", "production_state", "production_cell",
        )
        include_inactive = request.query_params.get("include_inactive") == "true"
        if not (include_inactive and has_role(request.user, Role.SUPERVISOR, Role.ADMINISTRATOR)):
            rows = rows.filter(is_active=True)
        area = request.query_params.get("area")
        if area not in (None, ""):
            rows = rows.filter(cell_id=area)
        search = _search(request)
        if search:
            rows = rows.filter(Q(code__icontains=search) | Q(name__icontains=search))
        paginator, page = self._page(request, rows.order_by("code"))
        return paginator.get_paginated_response([_station_data(row) for row in page])


class StationDetailView(_Production):

    @extend_schema(summary="Workstation, current session and unfinished jobs",
                   responses={200: StationDetailSerializer})
    def get(self, request, station_id):
        station = (Station.objects.filter(pk=station_id, is_active=True)
                   .select_related("site", "cell", "cell__department", "production_cell").first())
        if station is None:
            raise ApiError("Unknown workstation.", code="not_found", status_code=404,
                           details={"field": "station"})
        unfinished = (ProductionJob.objects.filter(
            Q(station=station) | Q(sessions__station=station))
            .exclude(state__status=JobStatus.COMPLETED)
            .select_related(*_JOB_WITH)
            .distinct()
            .order_by("job_number"))
        body = _station_data(station)
        body["unfinished_jobs"] = [_job_data(job) for job in unfinished]
        return Response(body)


def _station_data(station):
    state = WorkstationState.objects.filter(station=station).select_related(
        "current_session").first()
    session = None if state is None else state.current_session
    body = workstation_payload(station)
    body["current_session"] = _session_data(session)
    return body


class JobListCreateView(_Page):
    throttle_scope = "commands"

    def get_throttles(self):
        request = getattr(self, "request", None)
        if request is not None and request.method == "POST":
            return [ScopedRateThrottle()]
        return []

    @extend_schema(
        summary="Jobs, one page at a time",
        parameters=[
            OpenApiParameter(name="status", required=False, type=str),
            OpenApiParameter(name="station", required=False, type=str),
            OpenApiParameter(name="cell", required=False, type=str),
            OpenApiParameter(name="search", required=False, type=str),
        ],
        responses={200: JobSerializer(many=True)},
    )
    def get(self, request):
        status = request.query_params.get("status", "open")
        rows = ProductionJob.objects.select_related(*_JOB_WITH)
        if status == "open":
            rows = rows.exclude(state__status=JobStatus.COMPLETED)
        elif status == "active":
            rows = rows.filter(state__status__in=[JobStatus.NOT_STARTED, JobStatus.IN_PROGRESS])
        elif status == "suspended":
            rows = rows.filter(state__status=JobStatus.SUSPENDED)
        elif status == "completed":
            rows = rows.filter(state__status=JobStatus.COMPLETED)
        elif status != "all":
            raise ApiError(
                "status must be active, suspended, completed, open or all.",
                code="validation_error", status_code=400, details={"field": "status"})
        station = _uuid_param(request, "station")
        cell = _uuid_param(request, "cell")
        if station is not None:
            rows = rows.filter(station_id=station)
        if cell is not None:
            rows = rows.filter(cell_id=cell)
        search = _search(request)
        if search:
            rows = rows.filter(job_number__icontains=search)
        if status == "active":
            # Running and paused sessions stay above other in-progress work,
            # then not-started jobs. job_number breaks ties.
            rows = rows.annotate(
                active_rank=Case(
                    When(
                        state__current_session__state__in=(
                            SessionState.ACTIVE,
                            SessionState.PAUSED,
                        ),
                        then=Value(0),
                    ),
                    When(state__status=JobStatus.IN_PROGRESS, then=Value(1)),
                    When(state__status=JobStatus.NOT_STARTED, then=Value(2)),
                    default=Value(3),
                    output_field=IntegerField(),
                ),
            ).order_by("active_rank", "job_number")
        else:
            rows = rows.order_by("job_number")
        paginator, page = self._page(request, rows)
        return paginator.get_paginated_response([_job_data(job) for job in page])

    @extend_schema(summary="Create a job", request=CreateJobSerializer,
                   responses={201: CommandResponseSerializer, 200: CommandResponseSerializer})
    def post(self, request):
        # Role check is the service's, so JOB_CREATION_ROLES stays the one list.
        data = _object(request, CreateJobSerializer().fields)
        _json_int(data, "planned_quantity", allow_none=True)
        fields = _validated(CreateJobSerializer, data)
        station = Station.objects.filter(pk=fields["station"], is_active=True).first()
        if station is None:
            raise ApiError("Unknown workstation.", code="not_found", status_code=404,
                           details={"field": "station"})
        result = create_job(
            actor=_actor(request), idempotency_key=_key(request), site_id=station.site_id,
            job_number=fields["job_number"], product_id=fields["product"],
            operation_id=fields["operation"], station_id=station.pk,
            cell_id=fields.get("cell"), quantity_mode=fields["quantity_mode"],
            planned_quantity=fields.get("planned_quantity"),
            external_reference=fields.get("external_reference") or "",
            order_id=fields.get("order"))
        return _command_response(result)


class JobLookupView(_Production):

    @extend_schema(summary="Resolve a job number", parameters=[
        OpenApiParameter(name="code", required=True, type=str)], responses={200: JobSerializer})
    def get(self, request):
        code = request.query_params.get("code", "").strip()
        if not code or len(code) > 64:
            raise ApiError("code is required.", code="validation_error", status_code=400,
                           details={"field": "code"})
        matches = list(ProductionJob.objects.filter(job_number=code).select_related(
            *_JOB_WITH)[:2])
        if not matches:
            raise ApiError("Unknown job.", code="not_found", status_code=404,
                           details={"field": "code"})
        if len(matches) > 1:
            raise ApiError("More than one job has that number.", code="validation_error",
                           status_code=400, details={"field": "code"})
        return Response(_job_data(matches[0]))


class JobScanView(_Production):

    @extend_schema(summary="Resolve a scan to a job, an item, or an order", parameters=[
        OpenApiParameter(name="code", required=True, type=str),
        OpenApiParameter(name="station", required=True, type=str),
    ])
    def get(self, request):
        resolved = resolve_scan(
            code=request.query_params.get("code", ""),
            station_id=request.query_params.get("station", ""))
        return Response(_resolved_body(resolved))


class JobFromScanView(_Production):
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "commands"

    @extend_schema(summary="Create and start a job from a scan", request=ScanCreateSerializer,
                   responses={201: CommandResponseSerializer, 200: CommandResponseSerializer})
    def post(self, request):
        # The server derives the idempotency key from the scan and the resolved
        # item or order. The operator's click count is not the key.
        data = _object(request, ScanCreateSerializer().fields)
        _json_int(data, "planned_quantity", allow_none=True)
        fields = _validated(ScanCreateSerializer, data)
        result = create_and_start_from_scan(
            actor=_actor(request), code=fields["code"], station_id=fields["station"],
            target=fields["target"], product_id=fields.get("product"),
            order_id=fields.get("order"), planned_quantity=fields.get("planned_quantity"),
            operation_id=fields.get("operation"))
        body = _command_body(result)
        body["outcome"] = result.outcome
        body["message"] = result.message
        body["created"] = result.created
        body["started"] = result.started
        response = Response(body, status=201 if result.created else 200)
        if not result.created:
            response["Idempotent-Replayed"] = "true"
        return response


def _resolved_body(resolved):
    return {
        "code": resolved.code,
        "outcome": resolved.outcome,
        "message": resolved.message,
        "job": None if resolved.job is None else _job_data(resolved.job),
        "product": None if resolved.product is None else _product_brief(resolved.product),
        "order": None if resolved.order is None else _order_brief(resolved.order),
        "choices": resolved.choices,
        "operation": None if resolved.operation is None else _operation_brief(resolved.operation),
        "operations": [_operation_brief(row) for row in resolved.operations],
        "quantity_mode": resolved.quantity_mode,
        "suggested_quantity": resolved.suggested_quantity,
        "can_create": resolved.can_create,
    }


def _product_brief(product):
    return {
        "id": product.id, "code": product.code, "name": product.name,
        "barcode": product.barcode, "quantity_mode": product.quantity_mode,
        "unit_of_measure": product.unit_of_measure,
    }


def _order_brief(order):
    from apps.orders.quantities import allocated_and_processed
    allocated, _processed = allocated_and_processed(order.pk)
    return {
        "id": order.id,
        "order_number": order.order_number,
        "product": order.product_id,
        "product_code": order.product.code,
        "product_name": order.product.name,
        "product_unit_of_measure": order.product.unit_of_measure,
        "quantity_mode": order.product.quantity_mode,
        "current_planned_quantity": order.current_planned_quantity,
        "outstanding_plan": order.current_planned_quantity - allocated,
    }


def _operation_brief(operation):
    return {"id": operation.id, "code": operation.code, "name": operation.name}


class JobDetailView(_Production):

    @extend_schema(summary="Job, state, current session and open pause",
                   responses={200: JobSerializer})
    def get(self, request, job_id):
        job = ProductionJob.objects.filter(pk=job_id).select_related(*_JOB_WITH).first()
        if job is None:
            raise ApiError("Unknown job.", code="not_found", status_code=404,
                           details={"field": "job"})
        return Response(_job_data(job))


class JobPlanRevisionView(_Production):
    def post(self, request, job_id):
        data = _object(request, RevisePlanSerializer().fields)
        _json_int(data, "quantity")
        fields = _validated(RevisePlanSerializer, data)
        result = revise_job_plan(
            actor=_actor(request), idempotency_key=_key(request), job_id=job_id,
            quantity=fields["quantity"], reason=fields["reason"])
        job = ProductionJob.objects.select_related(*_JOB_WITH).get(pk=result.job.pk)
        event = result.events[0]
        response = Response({
            "job": _job_data(job),
            "revision": {
                "event_id": event.id,
                "previous_quantity": event.payload.get("previous_quantity"),
                "quantity": event.payload.get("planned_quantity"),
                "reason": event.payload.get("reason"),
                "occurred_at": event.occurred_at,
                "recorded_by": event.recorded_by_id,
            },
        }, status=201 if result.created else 200)
        if not result.created:
            response["Idempotent-Replayed"] = "true"
        return response


class JobSplitView(_Production):
    """Split remaining plan. Role check matches plan revision: supervisor or administrator."""

    @extend_schema(summary="Split remaining planned quantity onto a new job",
                   request=SplitJobSerializer)
    def post(self, request, job_id):
        data = _object(request, SplitJobSerializer().fields)
        if "split_quantity" in data:
            _json_int(data, "split_quantity", allow_none=True)
        fields = _validated(SplitJobSerializer, data)
        result = split_remaining_plan(
            actor=_actor(request), idempotency_key=_key(request), job_id=job_id,
            reason=fields["reason"], split_quantity=fields.get("split_quantity"),
            target_workstation_id=fields.get("target_workstation_id"))
        source = ProductionJob.objects.select_related(*_JOB_WITH).get(pk=result.source_job.pk)
        created = ProductionJob.objects.select_related(*_JOB_WITH).get(pk=result.job.pk)
        event = result.events[0]
        response = Response({
            "source_job": _job_data(source),
            "job": _job_data(created),
            "revision": {
                "event_id": event.id,
                "previous_quantity": event.payload.get("previous_quantity"),
                "quantity": event.payload.get("planned_quantity"),
                "reason": event.payload.get("reason"),
                "split_quantity": event.payload.get("split_quantity"),
                "split_job_id": event.payload.get("split_job_id"),
                "split_job_number": event.payload.get("split_job_number"),
                "occurred_at": event.occurred_at,
                "recorded_by": event.recorded_by_id,
            },
        }, status=201 if result.created else 200)
        if not result.created:
            response["Idempotent-Replayed"] = "true"
        return response


class JobEventListView(_Page):

    @extend_schema(summary="Job history, newest first",
                   responses={200: EventSerializer(many=True)})
    def get(self, request, job_id):
        if not ProductionJob.objects.filter(pk=job_id).exists():
            raise ApiError("Unknown job.", code="not_found", status_code=404,
                           details={"field": "job"})
        rows = ProductionEvent.objects.filter(job_id=job_id).select_related(
            "station", "recorded_by", "reason").order_by("-sequence")
        paginator, page = self._page(request, rows)
        return paginator.get_paginated_response([_event_data(event) for event in page])


class ReasonCodeListView(_Page):

    @extend_schema(summary="Reason codes the caller may choose", parameters=[
        OpenApiParameter(name="kind", required=False, type=str)],
        responses={200: ReasonCodeSerializer})
    def get(self, request):
        kind = request.query_params.get("kind", ReasonCode.Kind.PAUSE)
        if kind not in ReasonCode.Kind.values:
            raise ApiError("Unknown reason kind.", code="validation_error", status_code=400,
                           details={"field": "kind"})
        rows = ReasonCode.objects.filter(kind=kind, is_active=True)
        if kind == ReasonCode.Kind.SUSPEND:
            site = Site.objects.order_by("pk").first()
            if site is not None:
                from apps.masterdata.suspend_reasons import ensure_suspend_reasons
                ensure_suspend_reasons(site)
                rows = ReasonCode.objects.filter(kind=kind, is_active=True)
        operator_only = (request.user.groups.filter(name="operator").exists()
                         and not request.user.groups.filter(
                             name__in=["supervisor", "administrator"]).exists()
                         and not request.user.is_superuser)
        if operator_only:
            rows = rows.filter(operator_selectable=True)
        paginator, page = self._page(request, rows.order_by("code"))
        return paginator.get_paginated_response([{
            "id": row.id,
            "code": row.code,
            "name": row.name,
            "description": row.description,
            "category": row.category,
            "kind": row.kind,
            "classification": row.classification,
            "operator_selectable": row.operator_selectable,
            "site": row.site_id,
        } for row in page])


def _catalogue_row(row):
    body = {"id": row.id, "code": row.code, "name": row.name, "site": row.site_id}
    if isinstance(row, Product):
        body["quantity_mode"] = row.quantity_mode
        body["barcode"] = row.barcode
        body["unit_of_measure"] = row.unit_of_measure
    return body


def _catalogue(view, request, model):
    rows = model.objects.filter(is_active=True)
    search = _search(request)
    if search:
        rows = rows.filter(Q(code__icontains=search) | Q(name__icontains=search))
    paginator, page = view._page(request, rows.order_by("code"))
    return paginator.get_paginated_response([_catalogue_row(row) for row in page])


def _catalogue_lookup(model, request, label):
    from apps.masterdata.item_codes import require_item_code

    code = require_item_code(request.query_params.get("code", ""), field="code")
    matches = list(model.objects.filter(code=code, is_active=True).order_by("pk")[:2])
    if not matches:
        raise ApiError(f"Unknown {label}.", code="not_found", status_code=404,
                       details={"field": "code"})
    if len(matches) > 1:
        raise ApiError(f"More than one {label} has that code.", code="validation_error",
                       status_code=400, details={"field": "code"})
    return Response(_catalogue_row(matches[0]))


class ProductListView(_Page):
    @extend_schema(summary="Products, one page at a time", parameters=[
        OpenApiParameter(name="search", required=False, type=str)],
        responses={200: CatalogueSerializer(many=True)})
    def get(self, request):
        return _catalogue(self, request, Product)


class ProductLookupView(_Production):
    @extend_schema(summary="Resolve a product code", parameters=[
        OpenApiParameter(name="code", required=True, type=str)],
        responses={200: CatalogueSerializer})
    def get(self, request):
        return _catalogue_lookup(Product, request, "product")


class OperationListView(_Page):
    @extend_schema(summary="Operations, one page at a time", parameters=[
        OpenApiParameter(name="search", required=False, type=str)],
        responses={200: CatalogueSerializer(many=True)})
    def get(self, request):
        return _catalogue(self, request, Operation)


class OperationLookupView(_Production):
    @extend_schema(summary="Resolve an operation code", parameters=[
        OpenApiParameter(name="code", required=True, type=str)],
        responses={200: CatalogueSerializer})
    def get(self, request):
        return _catalogue_lookup(Operation, request, "operation")


class _CommandView(_Production):
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "commands"


class StartView(_CommandView):
    @extend_schema(
        summary="Start a job, or resume a suspended job at another workstation",
        description="Send station or workstation_id. A suspended job started at a "
                    "different active workstation on the same site keeps its id, "
                    "quantity, and earlier session. JOB_STARTED then names the "
                    "workstation it left. A job that is not suspended cannot move.",
        request=StartSerializer, **_COMMAND)
    def post(self, request):
        data = _object(request, StartSerializer().fields)
        fields = _validated(StartSerializer, data)
        result = start_job(
            actor=_actor(request), idempotency_key=_key(request), job_id=fields["job"],
            station_id=fields["station"], trigger=fields["trigger"],
            occurred_at=fields.get("occurred_at"))
        from apps.notifications.idle_alerts import refresh_station

        refresh_station(fields["station"])
        return _command_response(result)


class PauseView(_CommandView):
    @extend_schema(summary="Pause the current session", request=SessionSerializer, **_COMMAND)
    def post(self, request):
        fields = _validated(SessionSerializer, _object(request, SessionSerializer().fields))
        result = pause_job(actor=_actor(request), idempotency_key=_key(request),
                           session_id=fields["session"], occurred_at=fields.get("occurred_at"))
        return _command_response(result)


class PauseReasonView(_CommandView):
    @extend_schema(summary="Set the reason on a pause", request=PauseReasonSerializer,
                   **_COMMAND)
    def post(self, request):
        fields = _validated(PauseReasonSerializer,
                            _object(request, PauseReasonSerializer().fields))
        result = set_pause_reason(
            actor=_actor(request), idempotency_key=_key(request),
            session_id=fields["session"], pause_event_id=fields["pause_event"],
            reason_id=fields["reason"], occurred_at=fields.get("occurred_at"))
        return _command_response(result)


class ResumeView(_CommandView):
    @extend_schema(
        summary="Resume a paused session at its own workstation",
        description="workstation_id is accepted so a caller can name the workstation. "
                    "A different workstation is refused. Transfer a suspended job with "
                    "POST /production/start/ instead.",
        request=ResumeSerializer, **_COMMAND)
    def post(self, request):
        fields = _validated(ResumeSerializer, _object(request, ResumeSerializer().fields))
        result = resume_job(actor=_actor(request), idempotency_key=_key(request),
                            session_id=fields["session"],
                            workstation_id=fields.get("workstation_id"),
                            occurred_at=fields.get("occurred_at"))
        return _command_response(result)


class SuspendView(_CommandView):
    @extend_schema(summary="Suspend the current session", request=SuspendSerializer, **_COMMAND)
    def post(self, request):
        fields = _validated(SuspendSerializer, _object(request, SuspendSerializer().fields))
        result = suspend_job(actor=_actor(request), idempotency_key=_key(request),
                             session_id=fields["session"], reason_id=fields.get("reason"),
                             reason_text=fields.get("reason_text"),
                             occurred_at=fields.get("occurred_at"))
        return _command_response(result)


class QuantityView(_CommandView):
    @extend_schema(summary="Record a processed quantity", request=QuantityCommandSerializer,
                   **_COMMAND)
    def post(self, request):
        data = _object(request, QuantityCommandSerializer().fields)
        _json_int(data, "value")
        _json_bool(data, "confirm_over_production")
        fields = _validated(QuantityCommandSerializer, data)
        result = record_quantity(
            actor=_actor(request), idempotency_key=_key(request),
            session_id=fields["session"], method=fields["method"], value=fields["value"],
            context=fields["context"],
            confirm_over_production=fields["confirm_over_production"],
            occurred_at=fields.get("occurred_at"))
        return _command_response(result)


class CompleteView(_CommandView):
    @extend_schema(summary="Complete the job", request=CompleteSerializer, **_COMMAND)
    def post(self, request):
        data = _object(request, CompleteSerializer().fields)
        _json_bool(data, "confirm_over_production")
        final = data.get("final_quantity")
        if final is not None:
            if not isinstance(final, dict):
                raise ApiError("final_quantity must be an object.", code="validation_error",
                               status_code=400, details={"field": "final_quantity"})
            extra = set(final) - {"method", "value"}
            if extra:
                raise ApiError("final_quantity contains fields the server does not accept.",
                               code="validation_error", status_code=400,
                               details={"fields": sorted(extra)})
            _json_int(final, "value")
        fields = _validated(CompleteSerializer, data)
        quantity = fields.get("final_quantity")
        final_quantity = None if not quantity else (quantity["method"], quantity["value"])
        result = complete_job(
            actor=_actor(request), idempotency_key=_key(request),
            session_id=fields["session"], final_quantity=final_quantity,
            short_close_reason=fields.get("short_close_reason") or "",
            confirm_over_production=fields["confirm_over_production"],
            occurred_at=fields.get("occurred_at"))
        return _command_response(result)


class IdleReasonView(_CommandView):
    """Declare reasons for idle time at a workstation. One gap may be split."""

    @extend_schema(summary="Declare reasons for idle time at a workstation",
                   request=None, responses={201: None, 200: None})
    def post(self, request):
        from apps.jobs.idle_reasons import declare_idle_reasons

        data = _object(request, {"workstation", "parts"})
        body = declare_idle_reasons(
            actor=_actor(request), idempotency_key=_key(request),
            station_id=data.get("workstation"), parts=data.get("parts"))
        from apps.notifications.idle_alerts import refresh_station

        refresh_station(body["workstation"])
        response = Response(body, status=201 if body["created"] else 200)
        if not body["created"]:
            response["Idempotent-Replayed"] = "true"
        return response
