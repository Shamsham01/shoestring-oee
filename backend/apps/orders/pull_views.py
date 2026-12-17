"""Schedule and workstation APIs for an opt-in pull routing."""

import hashlib

from django.db import transaction
from rest_framework import serializers, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.accounts.permissions import IsProduction, IsSupervisor
from apps.catalogue.services import installation_site
from apps.core.errors import ApiError
from apps.jobs.scan import _infer_operation, _products
from apps.masterdata.models import Operation, Product
from apps.orders.models import OrderStatus
from apps.orders.pull_flow import (
    _order_ref,
    board,
    cell_for,
    conflict,
    planned_quantity,
    pull,
    route,
    station_for,
)
from apps.orders.services import create_order, revise_order
from apps.orders.views import _actor, _key


class ScheduleFields(serializers.Serializer):
    order_number = serializers.CharField(max_length=64)
    product_id = serializers.UUIDField()
    operation_id = serializers.UUIDField(required=False)
    planned_quantity = serializers.IntegerField(min_value=1)
    priority = serializers.IntegerField(required=False, default=0)


class ScheduleScanFields(serializers.Serializer):
    scan = serializers.CharField(max_length=64)
    order_number = serializers.CharField(max_length=64, required=False)
    operation_id = serializers.UUIDField(required=False)
    planned_quantity = serializers.IntegerField(min_value=1)
    priority = serializers.IntegerField(required=False, default=0)


class ScheduleUpdateFields(serializers.Serializer):
    planned_quantity = serializers.IntegerField(min_value=1, required=False)
    priority = serializers.IntegerField(required=False)


class PullFields(serializers.Serializer):
    order_id = serializers.UUIDField()


def _parse(request, cls):
    if not isinstance(request.data, dict):
        raise ApiError("Expected a JSON object.", code="validation_error", status_code=400)
    schema = cls(data=request.data)
    if set(request.data) - set(schema.fields):
        raise ApiError("Unexpected request fields.", code="validation_error", status_code=400)
    schema.is_valid(raise_exception=True)
    if "planned_quantity" in request.data:
        planned_quantity(request.data["planned_quantity"])
    return schema.validated_data


class ProductionView(APIView):
    permission_classes = [IsAuthenticated, IsProduction]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        self.site = installation_site()


class ScheduleView(ProductionView):
    throttle_scope = "commands"

    def get_throttles(self):
        return [ScopedRateThrottle()] if self.request.method != "GET" else []

    def get_permissions(self):
        if self.request.method != "GET":
            return [IsAuthenticated(), IsSupervisor()]
        return super().get_permissions()

    def _order(self, cell, order_id, *, lock=False):
        rows = cell.orders.select_related("product")
        if lock:
            rows = rows.select_for_update(of=("self",), no_key=True)
        order = rows.filter(pk=order_id).first()
        if order is None:
            raise ApiError("Unknown order in this cell.", code="not_found", status_code=404)
        return order

    def get(self, request, cell_id, order_id=None):
        cell = cell_for(cell_id, self.site)
        if order_id is not None:
            return Response(_order_ref(self._order(cell, order_id)))
        rows = cell.orders.select_related("product").order_by("-priority", "created_at", "id")
        from apps.masterdata.views import OrgPagination

        page = OrgPagination()
        records = page.paginate_queryset(rows, request, view=self)
        return page.get_paginated_response([_order_ref(row) for row in records])

    @transaction.atomic
    def post(self, request, cell_id, order_id=None):
        if order_id is not None:
            return Response(status=status.HTTP_405_METHOD_NOT_ALLOWED)
        cell = cell_for(cell_id, self.site, lock=True)
        return self._create(request, cell, _parse(request, ScheduleFields))

    def _create(self, request, cell, fields):
        steps = route(cell)
        product = Product.objects.filter(
            pk=fields["product_id"], site=self.site, is_active=True).first()
        if product is None:
            raise ApiError("Unknown active item.", code="not_found", status_code=404)
        operation_id = fields.get("operation_id")
        if operation_id is None:
            operation, _options = _infer_operation(self.site.pk, product.pk, steps[0].pk)
            operation_id = operation.pk if operation else None
        operation = Operation.objects.filter(
            pk=operation_id, site=self.site, is_active=True).first()
        if operation is None:
            raise ApiError("Choose an active operation for this order.",
                           code="validation_error", status_code=400,
                           details={"field": "operation_id"})
        result = create_order(
            actor=_actor(request), idempotency_key=_key(request),
            product_id=product.pk, order_number=fields["order_number"],
            planned_quantity=fields["planned_quantity"], priority=fields["priority"],
            production_cell=cell, flow_operation=operation)
        return Response(_order_ref(result.order), status=201 if result.created else 200)

    @transaction.atomic
    def patch(self, request, cell_id, order_id=None):
        if order_id is None:
            return Response(status=status.HTTP_405_METHOD_NOT_ALLOWED)
        cell = cell_for(cell_id, self.site)
        order = self._order(cell, order_id, lock=True)
        fields = _parse(request, ScheduleUpdateFields)
        if order.status != OrderStatus.OPEN:
            conflict("This order is cancelled.")
        if ("planned_quantity" in fields
                and fields["planned_quantity"] != order.current_planned_quantity):
            if order.jobs.exists():
                conflict("Quantity cannot be changed after the first pull.")
            order = revise_order(
                actor=_actor(request), idempotency_key=_key(request), order_id=order.pk,
                quantity=fields["planned_quantity"], reason="Cell schedule revision").order
        if "priority" in fields:
            order.priority = fields["priority"]
            order.save(update_fields=["priority"])
        return Response(_order_ref(order))

    @transaction.atomic
    def delete(self, request, cell_id, order_id=None):
        if order_id is None:
            return Response(status=status.HTTP_405_METHOD_NOT_ALLOWED)
        cell = cell_for(cell_id, self.site)
        order = self._order(cell, order_id, lock=True)
        if order.jobs.exists():
            conflict("A started order cannot be cancelled from the schedule.")
        order.status = OrderStatus.CANCELLED
        order.save(update_fields=["status"])
        return Response(status=status.HTTP_204_NO_CONTENT)


class ScanScheduleView(ScheduleView):
    @transaction.atomic
    def post(self, request, cell_id):
        cell = cell_for(cell_id, self.site, lock=True)
        fields = _parse(request, ScheduleScanFields)
        matches = _products(self.site.pk, fields["scan"])
        if len(matches) != 1:
            raise ApiError("Scan a code resolving to exactly one active item.",
                           code="validation_error", status_code=400, details={"field": "scan"})
        # Stable across browser/network retries; a separate scan has its own key.
        code = hashlib.sha256(_key(request).encode()).hexdigest()[:20]
        fields.setdefault("order_number", f"CELL-{code}")
        fields["product_id"] = matches[0].pk
        return self._create(request, cell, fields)

    def get(self, request, cell_id):
        return Response(status=status.HTTP_405_METHOD_NOT_ALLOWED)


class PullQueueView(ProductionView):
    def get(self, request, station_id):
        station = station_for(station_id, self.site)
        return Response(board(station.production_cell, station.step_sequence))


class PullView(ProductionView):
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "commands"

    def post(self, request, station_id):
        station = station_for(station_id, self.site)
        result = pull(actor=_actor(request), station=station,
                      order_id=_parse(request, PullFields)["order_id"], key=_key(request))
        return Response({"job_id": result.job.pk, "session_id": result.session.pk},
                        status=201 if result.created else 200)


class CellWipView(ProductionView):
    def get(self, request, cell_id):
        return Response(board(cell_for(cell_id, self.site)))
