"""Manual schedule API. Operators build the list. It does not run a job."""

from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from apps.core.errors import ApiError
from apps.jobs.actor import Actor
from apps.jobs.models import JobStatus
from apps.jobs.schedule import ScheduleError, add_job, create_and_add, current, remove, reorder
from apps.jobs.serializers import (
    ScanCreateSerializer,
    ScheduleAddSerializer,
    ScheduleReorderSerializer,
)
from apps.jobs.views import _job_data, _json_int, _Production, _validated

_FORBIDDEN = frozenset({
    "status", "position", "local_date", "shift", "done", "oee", "processed_total",
    "planned_quantity",
})


def _call(action):
    try:
        return action()
    except ScheduleError as exc:
        raise ApiError(exc.message, code=exc.code, status_code=exc.status_code,
                       details=exc.details) from exc


def _body(schedule_parts):
    station, local_date, shift, period, schedule, entries, completed = schedule_parts
    return {
        "id": None if schedule is None else schedule.id,
        "workstation": {"id": station.id, "code": station.code, "name": station.name},
        "local_date": local_date.isoformat(),
        "time_zone": station.site.time_zone,
        "period": period,
        "shift": None if shift is None else {"id": shift.id, "name": shift.name},
        "entries": [_entry(entry, index) for index, entry in enumerate(entries, start=1)],
        "completed_entries": [
            _entry(entry, index) for index, entry in enumerate(completed, start=1)
        ],
    }


def _entry(entry, index):
    done = entry.job.state.status == JobStatus.COMPLETED
    return {
        "id": entry.id,
        "position": index,
        "done": done,
        "added_at": entry.added_at,
        "job": _job_data(entry.job),
    }


class _Schedule(_Production):
    pass


class _ScheduleCommand(_Schedule):
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "commands"


class CurrentScheduleView(_Schedule):
    @extend_schema(
        summary="Manual job list for this workstation and day or shift",
        parameters=[OpenApiParameter(name="workstation", required=True, type=str)],
    )
    def get(self, request):
        workstation = request.query_params.get("workstation")
        if not workstation:
            raise ApiError("workstation is required.", code="validation_error", status_code=400,
                           details={"field": "workstation"})
        return Response(_body(_call(lambda: current(
            workstation_id=workstation, operator=request.user))))


class AddScheduleEntryView(_ScheduleCommand):
    @extend_schema(summary="Add a job to the manual schedule", request=ScheduleAddSerializer)
    def post(self, request):
        data = _checked(request, ScheduleAddSerializer)
        fields = _validated(ScheduleAddSerializer, data)
        _schedule, entry, added = _call(lambda: add_job(
            workstation_id=fields["workstation"], job_id=fields["job"], operator=request.user))
        body = _body(_call(lambda: current(
            workstation_id=fields["workstation"], operator=request.user)))
        return Response({"schedule": body, "added": added, "entry_id": entry.id},
                        status=201 if added else 200)


class ScheduleFromScanView(_ScheduleCommand):
    @extend_schema(
        summary="Create a job from a scan without starting it, and add it to the schedule",
        request=ScanCreateSerializer)
    def post(self, request):
        data = _checked(request, ScanCreateSerializer)
        _json_int(data, "planned_quantity", allow_none=True)
        fields = _validated(ScanCreateSerializer, data)
        result, _schedule, entry, added = _call(lambda: create_and_add(
            actor=Actor(request.user), code=fields["code"], station_id=fields["station"],
            target=fields["target"], product_id=fields.get("product"),
            order_id=fields.get("order"), planned_quantity=fields.get("planned_quantity"),
            operation_id=fields.get("operation")))
        body = _body(_call(lambda: current(
            workstation_id=fields["station"], operator=request.user)))
        return Response({
            "schedule": body,
            "added": added,
            "entry_id": entry.id,
            "created": result.created,
            "started": result.started,
            "outcome": result.outcome,
            "message": result.message,
            "job": _job_data(result.job),
        }, status=201 if result.created else 200)


class ReorderScheduleView(_ScheduleCommand):
    @extend_schema(summary="Reorder the jobs still to do", request=ScheduleReorderSerializer)
    def post(self, request):
        data = _checked(request, ScheduleReorderSerializer)
        fields = _validated(ScheduleReorderSerializer, data)
        _call(lambda: reorder(
            workstation_id=fields["workstation"], entry_ids=fields["entries"],
            operator=request.user))
        body = _body(_call(lambda: current(
            workstation_id=fields["workstation"], operator=request.user)))
        return Response({"schedule": body})


class RemoveScheduleEntryView(_ScheduleCommand):
    @extend_schema(summary="Remove a job from the manual schedule")
    def delete(self, request, entry_id):
        schedule = _call(lambda: remove(entry_id=entry_id))
        body = _body(_call(lambda: current(
            workstation_id=schedule.workstation_id, operator=request.user)))
        return Response({"schedule": body})


def _checked(request, serializer_class):
    data = request.data
    if not isinstance(data, dict):
        raise ApiError("The request body must be a JSON object.", code="validation_error",
                       status_code=400)
    unknown = set(data) - set(serializer_class().fields)
    if unknown & _FORBIDDEN:
        raise ApiError(
            "The request tries to set a field the server assigns.",
            code="validation_error", status_code=400,
            details={"fields": sorted(unknown & _FORBIDDEN)})
    if unknown:
        raise ApiError(
            "The request contains fields the server does not accept.",
            code="validation_error", status_code=400, details={"fields": sorted(unknown)})
    return data
