"""Organisation hierarchy API: departments, assembly areas, and workstation writes.

Supervisors and administrators can read and change hierarchy records. Production
operators keep using the read-only workstation list on ``/stations/``.
"""

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Exists, OuterRef, Q
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsAdministrator, IsProduction, IsSupervisor
from apps.catalogue.services import installation_site
from apps.core.errors import ApiError
from apps.masterdata.cell_workstations import (
    append_workstation,
    delete_workstation,
    ensure_no_dependants,
    locked_cell,
    remove_from_cell,
    reorder_workstations,
)
from apps.masterdata.hierarchy import area_payload, workstation_payload
from apps.masterdata.models import AssemblyCell, Department, ProductionCell, Station
from apps.masterdata.serializers import (
    AreaSerializer,
    CellWorkstationSerializer,
    DepartmentSerializer,
    ProductionCellSerializer,
    WorkstationOrderSerializer,
    WorkstationWriteSerializer,
)
from apps.orders.models import ProductionOrder


class OrgPagination(PageNumberPagination):
    page_size = 100
    page_size_query_param = "page_size"
    max_page_size = 200


def _writable(serializer_class):
    return [name for name, field in serializer_class().fields.items() if not field.read_only]


def _body(request, allowed):
    data = request.data
    if not isinstance(data, dict):
        raise ApiError("The request body must be a JSON object.", code="validation_error",
                       status_code=400)
    unknown = sorted(set(data) - set(allowed))
    if unknown:
        raise ApiError("The request contains fields the server does not accept.",
                       code="validation_error", status_code=400, details={"fields": unknown})
    return data


def _clean(obj):
    try:
        obj.full_clean()
    except ValidationError as exc:
        details = exc.message_dict if hasattr(exc, "message_dict") else {"messages": exc.messages}
        raise ApiError("The record is not valid.", code="validation_error", status_code=400,
                       details=details) from exc


@transaction.atomic
def _save(obj):
    if isinstance(obj, ProductionCell):
        list(ProductionCell.objects.select_for_update(no_key=True).filter(pk=obj.pk))
    if isinstance(obj, Station):
        old_cell_id = Station.objects.filter(pk=obj.pk).values_list(
            "production_cell_id", flat=True).first()
        ids = {pk for pk in (old_cell_id, obj.production_cell_id) if pk is not None}
        list(ProductionCell.objects.filter(pk__in=ids).order_by("pk").select_for_update(no_key=True))
    _clean(obj)
    try:
        obj.save()
    except IntegrityError as exc:
        raise ApiError("The record is not valid.", code="validation_error",
                       status_code=400) from exc
    return obj


def _search(request):
    search = request.query_params.get("search", "")
    if len(search) > 64:
        raise ApiError("search is too long.", code="validation_error", status_code=400,
                       details={"field": "search"})
    return search


class _Hierarchy(APIView):
    permission_classes = [IsAuthenticated, IsProduction]

    def get_permissions(self):
        if self.request.method in ("POST", "PATCH", "PUT", "DELETE"):
            return [IsAuthenticated(), IsSupervisor()]
        return super().get_permissions()

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        installation_site()


class _OrgRow(_Hierarchy):
    model = None
    serializer_class = None
    list_order = ("code",)

    def _load(self, row_id):
        row = self.model.objects.filter(pk=row_id).first()
        if row is None:
            raise ApiError("Unknown record.", code="not_found", status_code=404)
        return row

    def _queryset(self):
        return self.model.objects.all()

    def _page(self, request, rows):
        paginator = OrgPagination()
        page = paginator.paginate_queryset(rows, request, view=self)
        return paginator, page

    def get(self, request, row_id=None):
        if row_id is not None:
            return Response(self.serializer_class(self._load(row_id)).data)
        rows = self._queryset()
        search = _search(request)
        if search:
            rows = rows.filter(Q(code__icontains=search) | Q(name__icontains=search))
        paginator, page = self._page(request, rows.order_by(*self.list_order))
        return paginator.get_paginated_response([
            self.serializer_class(row).data for row in page])

    def post(self, request, row_id=None):
        if row_id is not None:
            raise ApiError("Not found.", code="not_found", status_code=404)
        _body(request, _writable(self.serializer_class))
        serializer = self.serializer_class(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(
            self.serializer_class(_save(self.model(**serializer.validated_data))).data,
            status=201,
        )

    def patch(self, request, row_id):
        obj = self._load(row_id)
        _body(request, _writable(self.serializer_class))
        serializer = self.serializer_class(obj, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        for key, value in serializer.validated_data.items():
            setattr(obj, key, value)
        return Response(self.serializer_class(_save(obj)).data)


class DepartmentListView(_OrgRow):
    model = Department
    serializer_class = DepartmentSerializer


class DepartmentDetailView(_OrgRow):
    model = Department
    serializer_class = DepartmentSerializer


class AreaListView(_OrgRow):
    model = AssemblyCell
    serializer_class = AreaSerializer

    def _queryset(self):
        rows = super()._queryset().select_related("department")
        department = self.request.query_params.get("department")
        if department not in (None, ""):
            rows = rows.filter(department_id=department)
        return rows


class AreaDetailView(_OrgRow):
    model = AssemblyCell
    serializer_class = AreaSerializer

    def get(self, request, row_id):
        row = AssemblyCell.objects.select_related("department").filter(pk=row_id).first()
        if row is None:
            raise ApiError("Unknown record.", code="not_found", status_code=404)
        payload = self.serializer_class(row).data
        payload["area_detail"] = area_payload(row)
        return Response(payload)


class ProductionCellView(_OrgRow):
    model = ProductionCell
    serializer_class = ProductionCellSerializer

    def _queryset(self):
        return ProductionCell.objects.filter(site=installation_site()).annotate(
            route_locked=Exists(ProductionOrder.objects.filter(production_cell_id=OuterRef("pk"))),
        )

    def _load(self, row_id):
        row = self._queryset().filter(pk=row_id).first()
        if row is None:
            raise ApiError("Unknown production cell.", code="not_found", status_code=404)
        return row


    @transaction.atomic
    def delete(self, request, row_id):
        cell = locked_cell(row_id, site=installation_site())
        ensure_no_dependants(cell)
        cell.delete()
        return Response(status=204)


class CellWorkstationView(_Hierarchy):
    @extend_schema(request=CellWorkstationSerializer, responses={201: dict})
    def post(self, request, row_id):
        serializer = CellWorkstationSerializer(
            data=_body(request, ("code", "name", "station_id")))
        serializer.is_valid(raise_exception=True)
        try:
            station = append_workstation(row_id, site=installation_site(),
                                         **serializer.validated_data)
        except (ValidationError, IntegrityError) as exc:
            raise ApiError("The workstation could not be added. Check its code and route.",
                           code="validation_error", status_code=400) from exc
        return Response(workstation_payload(station), status=201)


class CellWorkstationDetailView(_Hierarchy):
    @extend_schema(summary="Remove an unused workstation from a cell", responses={204: None})
    def delete(self, request, row_id, station_id):
        remove_from_cell(row_id, station_id, site=installation_site())
        return Response(status=204)


class CellWorkstationOrderView(_Hierarchy):
    @extend_schema(request=WorkstationOrderSerializer, responses={200: dict})
    def post(self, request, row_id):
        serializer = WorkstationOrderSerializer(data=_body(request, ("station_ids",)))
        serializer.is_valid(raise_exception=True)
        stations = reorder_workstations(row_id, site=installation_site(),
                                        **serializer.validated_data)
        return Response({"workstations": [workstation_payload(row) for row in stations]})


class WorkstationOrganisationView(_Hierarchy):
    """Create or update a workstation and return full hierarchy context."""

    @extend_schema(summary="Create a workstation", request=WorkstationWriteSerializer,
                   responses={201: dict})
    def post(self, request):
        _body(request, _writable(WorkstationWriteSerializer))
        serializer = WorkstationWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        fields = dict(serializer.validated_data)
        fields.setdefault("site", installation_site())
        station = _save(Station(**fields))
        station = (Station.objects.select_related(
                       "site", "cell", "cell__department", "production_cell")
                   .get(pk=station.pk))
        return Response(workstation_payload(station), status=201)


class WorkstationOrganisationDetailView(_Hierarchy):
    @extend_schema(summary="Update a workstation", request=WorkstationWriteSerializer,
                   responses={200: dict})
    def patch(self, request, station_id):
        station = (Station.objects.select_related(
                       "site", "cell", "cell__department", "production_cell")
                   .filter(pk=station_id).first())
        if station is None:
            raise ApiError("Unknown workstation.", code="not_found", status_code=404,
                           details={"field": "station"})
        _body(request, _writable(WorkstationWriteSerializer))
        serializer = WorkstationWriteSerializer(station, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        for key, value in serializer.validated_data.items():
            setattr(station, key, value)
        station = _save(station)
        station = (Station.objects.select_related(
                       "site", "cell", "cell__department", "production_cell")
                   .get(pk=station.pk))
        return Response(workstation_payload(station))


    def delete(self, request, station_id):
        delete_workstation(station_id, site=installation_site())
        return Response(status=204)


class OrganisationTreeView(_Hierarchy):
    @extend_schema(summary="Site organisation tree",
                   parameters=[
                       OpenApiParameter(name="include_inactive", required=False, type=bool)],
                   responses={200: dict})
    def get(self, request):
        site = installation_site()
        include_inactive = request.query_params.get("include_inactive") == "true"
        departments = Department.objects.filter(site=site).order_by("code")
        areas = AssemblyCell.objects.filter(site=site).select_related("department").order_by("code")
        production_cells = ProductionCell.objects.filter(site=site).annotate(
            route_locked=Exists(ProductionOrder.objects.filter(production_cell_id=OuterRef("pk"))),
        ).order_by("code")
        stations = Station.objects.filter(site=site).select_related(
            "cell", "cell__department", "production_cell")
        if not include_inactive:
            departments = departments.filter(is_active=True)
            areas = areas.filter(is_active=True)
            production_cells = production_cells.filter(is_active=True)
            stations = stations.filter(is_active=True)
        departments = list(departments)
        areas = list(areas)
        stations = list(stations.order_by("code"))
        dept_map = {row.id: {**_ref(row), "areas": []} for row in departments}
        # Keep the legacy flat area workstation list while exposing the five-level tree.
        area_map = {
            row.id: {**area_payload(row), "workstations": [], "production_cells": []}
            for row in areas
        }
        cell_map = {}
        for cell in production_cells:
            if cell.area_id in area_map:
                bucket = {
                    **_ref(cell), "flow_mode": cell.flow_mode, "is_active": cell.is_active,
                    "route_locked": cell.route_locked, "workstations": [],
                }
                cell_map[cell.id] = bucket
                area_map[cell.area_id]["production_cells"].append(bucket)
        unassigned_areas = []
        for area in areas:
            bucket = area_map[area.id]
            if area.department_id is None:
                unassigned_areas.append(bucket)
            else:
                dept_map.get(area.department_id, {}).setdefault("areas", []).append(bucket)
        unassigned_stations = []
        for station in stations:
            payload = workstation_payload(station)
            if station.cell_id is None:
                unassigned_stations.append(payload)
            else:
                area_map.get(station.cell_id, {}).setdefault("workstations", []).append(payload)
            if station.production_cell_id in cell_map:
                cell_map[station.production_cell_id]["workstations"].append(payload)
        for bucket in cell_map.values():
            bucket["workstations"].sort(key=lambda row: (row["step_sequence"] or 0, row["code"]))
        return Response({
            "site": _ref(site),
            "departments": list(dept_map.values()),
            "unassigned_areas": unassigned_areas,
            "unassigned_workstations": unassigned_stations,
        })


def _ref(row):
    return {"id": row.id, "code": row.code, "name": row.name}


def _user_ref(user):
    if user is None:
        return None
    return {"id": user.pk, "username": user.get_username(),
            "display_name": user.get_full_name() or user.get_username()}


def _eligible_map():
    from apps.notifications.scope import eligible_users

    return {user.pk: user for user in eligible_users()}


class _Ownership(APIView):
    """Administrators assign Department Managers and Area Supervisors."""

    permission_classes = [IsAuthenticated, IsAdministrator]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        installation_site()


def _department_owner(row):
    return {**_ref(row), "is_active": row.is_active, "manager": _user_ref(row.manager)}


def _area_owner(row):
    return {**_ref(row), "is_active": row.is_active, "department": row.department_id,
            "supervisors": [_user_ref(u) for u in row.supervisors.order_by("username")]}


class OwnershipView(_Ownership):
    @extend_schema(summary="Department Managers and Area Supervisors", responses={200: dict})
    def get(self, request):
        site = installation_site()
        departments = Department.objects.filter(site=site).select_related("manager")
        areas = (AssemblyCell.objects.filter(site=site).select_related("department")
                 .prefetch_related("supervisors"))
        return Response({
            "departments": [_department_owner(row) for row in departments.order_by("code")],
            "areas": [_area_owner(row) for row in areas.order_by("code")],
            "eligible_users": [_user_ref(u) for u in _eligible_map().values()],
        })


class DepartmentOwnershipView(_Ownership):
    @extend_schema(summary="Set a department's manager", request=None, responses={200: dict})
    def patch(self, request, row_id):
        data = _body(request, {"manager"})
        row = Department.objects.filter(pk=row_id).first()
        if row is None:
            raise ApiError("Unknown record.", code="not_found", status_code=404)
        value = data.get("manager")
        if value in (None, ""):
            row.manager = None
        else:
            user = _eligible_map().get(_user_id(value))
            if user is None:
                raise ApiError("A Department Manager must be an active supervisor or "
                               "administrator.", code="validation_error", status_code=400,
                               details={"field": "manager"})
            row.manager = user
        row.save(update_fields=["manager", "updated_at"])
        return Response(_department_owner(row))


class AreaOwnershipView(_Ownership):
    @extend_schema(summary="Set an area's supervisors", request=None, responses={200: dict})
    def patch(self, request, row_id):
        data = _body(request, {"supervisors"})
        row = AssemblyCell.objects.filter(pk=row_id).first()
        if row is None:
            raise ApiError("Unknown record.", code="not_found", status_code=404)
        values = data.get("supervisors")
        if not isinstance(values, list):
            raise ApiError("supervisors must be a list of user ids.", code="validation_error",
                           status_code=400, details={"field": "supervisors"})
        eligible = _eligible_map()
        users = []
        for value in values:
            user = eligible.get(_user_id(value))
            if user is None:
                raise ApiError("An Area Supervisor must be an active supervisor or "
                               "administrator.", code="validation_error", status_code=400,
                               details={"field": "supervisors"})
            users.append(user)
        row.supervisors.set(users)
        return Response(_area_owner(row))


def _user_id(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
