"""Organisation hierarchy API: departments, assembly areas, and workstation writes.

Supervisors and administrators can read and change hierarchy records. Production
operators keep using the read-only workstation list on ``/stations/``.
"""

from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.db.models import Q
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsProduction, IsSupervisor
from apps.catalogue.services import installation_site
from apps.core.errors import ApiError
from apps.masterdata.hierarchy import area_payload, workstation_payload
from apps.masterdata.models import AssemblyCell, Department, Station
from apps.masterdata.serializers import (
    AreaSerializer,
    DepartmentSerializer,
    WorkstationWriteSerializer,
)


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


def _save(obj):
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
        station = (Station.objects.select_related("site", "cell", "cell__department")
                   .get(pk=station.pk))
        return Response(workstation_payload(station), status=201)


class WorkstationOrganisationDetailView(_Hierarchy):
    @extend_schema(summary="Update a workstation", request=WorkstationWriteSerializer,
                   responses={200: dict})
    def patch(self, request, station_id):
        station = (Station.objects.select_related("site", "cell", "cell__department")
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
        station = (Station.objects.select_related("site", "cell", "cell__department")
                   .get(pk=station.pk))
        return Response(workstation_payload(station))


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
        stations = Station.objects.filter(site=site).select_related("cell", "cell__department")
        if not include_inactive:
            departments = departments.filter(is_active=True)
            areas = areas.filter(is_active=True)
            stations = stations.filter(is_active=True)
        departments = list(departments)
        areas = list(areas)
        stations = list(stations.order_by("code"))
        dept_map = {row.id: {**_ref(row), "areas": []} for row in departments}
        area_map = {row.id: {**area_payload(row), "workstations": []} for row in areas}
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
        return Response({
            "site": _ref(site),
            "departments": list(dept_map.values()),
            "unassigned_areas": unassigned_areas,
            "unassigned_workstations": unassigned_stations,
        })


def _ref(row):
    return {"id": row.id, "code": row.code, "name": row.name}
