"""Production order API. Writes call the order service and do not bypass it."""

from django.db.models import Q
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsProduction
from apps.core.errors import ApiError
from apps.jobs.actor import Actor
from apps.jobs.models import ProductionJob
from apps.masterdata.models import Site
from apps.orders.models import ProductionOrder
from apps.orders.quantities import quantity_summary
from apps.orders.serializers import CreateOrderSerializer, ReviseOrderSerializer
from apps.orders.services import create_order, revise_order


class _Page(APIView):
    permission_classes = [IsAuthenticated, IsProduction]
    pagination_class = type("OrderPagination", (PageNumberPagination,), {
        "page_size": 50, "page_size_query_param": "page_size", "max_page_size": 100,
    })

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if len(Site.objects.order_by("pk").values_list("pk", flat=True)[:2]) > 1:
            raise ApiError(
                "This installation has more than one site. Production stays off until "
                "only one site remains.",
                code="multiple_sites", status_code=409)


def _actor(request):
    return Actor(request.user)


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
    if unknown:
        raise ApiError("The request contains fields the server does not accept.",
                       code="validation_error", status_code=400,
                       details={"fields": sorted(unknown)})
    return data


def _whole(data, field):
    if field not in data:
        return
    value = data[field]
    if isinstance(value, bool) or not isinstance(value, int):
        raise ApiError(f"{field} must be a whole number.", code="validation_error",
                       status_code=400, details={"field": field})


def _validated(serializer_class, data):
    serializer = serializer_class(data=data)
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data


def _order_data(order, *, summary=None):
    body = {
        "id": order.id,
        "order_number": order.order_number,
        "site": order.site_id,
        "product": order.product_id,
        "product_code": order.product.code,
        "product_name": order.product.name,
        "product_unit_of_measure": order.product.unit_of_measure,
        "planned_quantity": order.planned_quantity,
        "current_planned_quantity": order.current_planned_quantity,
        "status": order.status,
        "source": order.source,
        "external_reference": order.external_reference,
        "due_date": order.due_date,
        "planned_start": order.planned_start,
        "priority": order.priority,
        "created_at": order.created_at,
        "created_by": order.created_by_id,
    }
    if summary is not None:
        body["quantity"] = summary
    return body


def _revision_data(revision):
    return {
        "id": revision.id,
        "order": revision.order_id,
        "previous_quantity": revision.previous_quantity,
        "quantity": revision.quantity,
        "reason": revision.reason,
        "revised_at": revision.revised_at,
        "revised_by": revision.revised_by_id,
    }


def _load(order_id):
    order = (ProductionOrder.objects.filter(pk=order_id)
             .select_related("product").first())
    if order is None:
        raise ApiError("Unknown production order.", code="not_found", status_code=404,
                       details={"field": "order"})
    return order


class OrderListCreateView(_Page):
    def get(self, request):
        search = request.query_params.get("search", "")
        if len(search) > 64:
            raise ApiError("search is too long.", code="validation_error", status_code=400,
                           details={"field": "search"})
        rows = ProductionOrder.objects.select_related("product").order_by("-created_at")
        if search:
            rows = rows.filter(Q(order_number__icontains=search)
                               | Q(external_reference__icontains=search))
        paginator = self.pagination_class()
        page = paginator.paginate_queryset(rows, request, view=self)
        return paginator.get_paginated_response([
            _order_data(order, summary=quantity_summary(order)) for order in page])

    def post(self, request):
        data = _object(request, CreateOrderSerializer().fields)
        _whole(data, "planned_quantity")
        _whole(data, "priority")
        fields = _validated(CreateOrderSerializer, data)
        result = create_order(
            actor=_actor(request), idempotency_key=_key(request), product_id=fields["product"],
            order_number=fields["order_number"], planned_quantity=fields["planned_quantity"],
            source=fields.get("source") or "MANUAL",
            external_reference=fields.get("external_reference") or "",
            due_date=fields.get("due_date"), priority=fields.get("priority", 0))
        order = ProductionOrder.objects.select_related("product").get(pk=result.order.pk)
        response = Response(_order_data(order, summary=quantity_summary(order)),
                            status=201 if result.created else 200)
        if not result.created:
            response["Idempotent-Replayed"] = "true"
        return response


class OrderDetailView(_Page):
    def get(self, request, order_id):
        order = _load(order_id)
        return Response(_order_data(order, summary=quantity_summary(order)))


class OrderJobListView(_Page):
    def get(self, request, order_id):
        order = _load(order_id)
        rows = (ProductionJob.objects.filter(order=order).select_related(
            "state", "state__current_session", "state__current_session__station",
            "product", "operation", "station").order_by("job_number"))
        return Response({"order": order.id, "jobs": [_job_row(job) for job in rows]})


class OrderQuantityView(_Page):
    def get(self, request, order_id):
        order = _load(order_id)
        return Response(quantity_summary(order))


class OrderRevisionView(_Page):
    def post(self, request, order_id):
        _load(order_id)
        data = _object(request, ReviseOrderSerializer().fields)
        _whole(data, "quantity")
        fields = _validated(ReviseOrderSerializer, data)
        result = revise_order(
            actor=_actor(request), idempotency_key=_key(request), order_id=order_id,
            quantity=fields["quantity"], reason=fields["reason"])
        order = ProductionOrder.objects.select_related("product").get(pk=result.order.pk)
        body = {
            "revision": _revision_data(result.revision),
            "order": _order_data(order, summary=quantity_summary(order)),
        }
        response = Response(body, status=201 if result.created else 200)
        if not result.created:
            response["Idempotent-Replayed"] = "true"
        return response


def _shown_station(job):
    """Where the job is running, or where its latest session ran.

    ``job.station`` stays the assigned workstation. A transfer does not rewrite
    it. The screen shows the session workstation so a suspended job can be
    resumed somewhere else without hiding where it last ran.
    """
    current = job.state.current_session
    if current is not None:
        return current.station
    latest = (job.sessions.select_related("station")
              .order_by("-started_at", "-id").first())
    if latest is not None:
        return latest.station
    return job.station


def _job_row(job):
    station = job.station
    shown = _shown_station(job)
    state = job.state
    return {
        "id": job.id,
        "job_number": job.job_number,
        "product": job.product_id,
        "product_code": job.product.code,
        "product_unit_of_measure": job.product.unit_of_measure,
        "operation": job.operation_id,
        "operation_code": job.operation.code,
        "station": None if station is None else station.id,
        "station_code": None if station is None else station.code,
        "workstation": None if shown is None else shown.id,
        "workstation_code": None if shown is None else shown.code,
        "workstation_name": None if shown is None else shown.name,
        "planned_quantity": job.planned_quantity,
        "current_planned_quantity": state.current_planned_quantity,
        "processed_total": state.processed_total,
        "status": state.status,
    }
