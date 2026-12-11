"""Administrator calendar CRUD, and the planned-time read model.

Operators can read planned time. They cannot create or change a calendar row.
"""

import uuid
from datetime import datetime

from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.db.models.deletion import ProtectedError
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsAdministrator, IsProduction
from apps.calendar.serializers import (
    AssignmentSerializer,
    BreakSerializer,
    ExceptionSerializer,
    HolidaySerializer,
    NonProductionSerializer,
    OvertimeSerializer,
    ShiftSerializer,
)
from apps.calendar.services import CalendarError, planned_time
from apps.core.errors import ApiError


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
        raise ApiError("The calendar row is not valid.", code="validation_error", status_code=400,
                       details=details) from exc


class RowView(APIView):
    permission_classes = [IsAuthenticated, IsAdministrator]
    model = None
    serializer_class = None

    def _load(self, row_id):
        row = self.model.objects.filter(pk=row_id).first()
        if row is None:
            raise ApiError("Unknown calendar row.", code="not_found", status_code=404)
        return row

    def _data(self, row):
        return self.serializer_class(row).data

    def _save(self, obj):
        _clean(obj)
        try:
            obj.save()
        except IntegrityError as exc:
            raise ApiError("The calendar row is not valid.", code="validation_error",
                           status_code=400) from exc
        return obj

    def get(self, request, row_id=None):
        if row_id is None:
            rows = self.model.objects.all()
            return Response({"results": [self._data(row) for row in rows]})
        return Response(self._data(self._load(row_id)))

    def post(self, request, row_id=None):
        if row_id is not None:
            raise ApiError("Not found.", code="not_found", status_code=404)
        _body(request, _writable(self.serializer_class))
        serializer = self.serializer_class(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(self._data(self._save(self.model(**serializer.validated_data))), status=201)

    def patch(self, request, row_id):
        obj = self._load(row_id)
        _body(request, _writable(self.serializer_class))
        serializer = self.serializer_class(obj, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        for key, value in serializer.validated_data.items():
            setattr(obj, key, value)
        return Response(self._data(self._save(obj)))

    def delete(self, request, row_id):
        obj = self._load(row_id)
        try:
            obj.delete()
        except ProtectedError as exc:
            raise ApiError("This row is still used by the calendar.", code="in_use",
                           status_code=409) from exc
        return Response(status=204)


class ShiftListView(RowView):
    model = ShiftSerializer.Meta.model
    serializer_class = ShiftSerializer


class ShiftDetailView(ShiftListView):
    pass


class AssignmentListView(RowView):
    model = AssignmentSerializer.Meta.model
    serializer_class = AssignmentSerializer


class AssignmentDetailView(AssignmentListView):
    pass


class BreakListView(RowView):
    model = BreakSerializer.Meta.model
    serializer_class = BreakSerializer


class BreakDetailView(BreakListView):
    pass


class HolidayListView(RowView):
    model = HolidaySerializer.Meta.model
    serializer_class = HolidaySerializer


class HolidayDetailView(HolidayListView):
    pass


class OvertimeListView(RowView):
    model = OvertimeSerializer.Meta.model
    serializer_class = OvertimeSerializer


class OvertimeDetailView(OvertimeListView):
    pass


class NonProductionListView(RowView):
    model = NonProductionSerializer.Meta.model
    serializer_class = NonProductionSerializer


class NonProductionDetailView(NonProductionListView):
    pass


class ExceptionListView(RowView):
    model = ExceptionSerializer.Meta.model
    serializer_class = ExceptionSerializer


class ExceptionDetailView(ExceptionListView):
    pass


def _instant(value, field):
    if not isinstance(value, str) or not value:
        raise CalendarError(f"{field} must be an ISO-8601 datetime.", details={"field": field})
    text = value[:-1] + "+00:00" if value.endswith(("Z", "z")) else value
    try:
        return datetime.fromisoformat(text)
    except ValueError as exc:
        raise CalendarError(f"{field} must be an ISO-8601 datetime.",
                            details={"field": field}) from exc


class PlannedView(APIView):
    """Read model. Any production role may call it. It does not accept a job."""

    permission_classes = [IsAuthenticated, IsProduction]

    @extend_schema(
        summary="Planned segments for a workstation over a UTC interval",
        parameters=[
            OpenApiParameter(name="workstation", required=True, type=str),
            OpenApiParameter(name="start", required=True, type=str),
            OpenApiParameter(name="end", required=True, type=str),
        ],
    )
    def get(self, request):
        workstation = request.query_params.get("workstation")
        start = request.query_params.get("start")
        end = request.query_params.get("end")
        if not workstation or not start or not end:
            raise ApiError("workstation, start, and end are required.", code="validation_error",
                           status_code=400)
        try:
            workstation_id = uuid.UUID(str(workstation))
        except ValueError as exc:
            raise ApiError("workstation must be an id.", code="validation_error", status_code=400,
                           details={"field": "workstation"}) from exc
        try:
            body = planned_time(
                workstation=workstation_id, start=_instant(start, "start"),
                end=_instant(end, "end"))
        except CalendarError as exc:
            raise ApiError(exc.message, code=exc.code, status_code=exc.status_code,
                           details=exc.details) from exc
        return Response(body)
