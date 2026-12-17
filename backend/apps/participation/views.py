"""Participation API. Operators confirm a suggested shift. They do not author one."""

from datetime import datetime

from django.contrib.auth import get_user_model
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.accounts.permissions import IsDashboardViewer, IsProduction, IsSupervisor
from apps.core.errors import ApiError
from apps.participation.serializers import (
    JoinSerializer,
    LeaveSerializer,
    ReconcileSerializer,
    StartSerializer,
)
from apps.participation.services import (
    ParticipationError,
    claim_shift,
    coverage,
    end_shift,
    join_job,
    labour,
    leave_job,
    present,
    quantity_attribution,
    reconcile_interval,
    suggest_shift,
)

_FORBIDDEN = frozenset({
    "operator", "started_at", "ended_at", "recorded_at", "data_quality", "scheduled_shift",
    "oee", "performance", "availability", "labour_minutes", "elapsed_minutes",
    "local_start", "local_end", "working_days",
})


def _body(request, allowed):
    data = request.data
    if not isinstance(data, dict):
        raise ApiError("The request body must be a JSON object.", code="validation_error",
                       status_code=400)
    unknown = set(data) - set(allowed)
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


def _validated(serializer_class, data):
    serializer = serializer_class(data=data)
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data


def _call(action):
    try:
        return action()
    except ParticipationError as exc:
        raise ApiError(exc.message, code=exc.code, status_code=exc.status_code,
                       details=exc.details) from exc


def _instant(value):
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise ApiError("at must be an ISO-8601 datetime.", code="validation_error",
                       status_code=400, details={"field": "at"})
    text = value[:-1] + "+00:00" if value.endswith(("Z", "z")) else value
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ApiError("at must be an ISO-8601 datetime.", code="validation_error",
                       status_code=400, details={"field": "at"}) from exc
    if timezone.is_naive(parsed):
        raise ApiError("at must include a time zone.", code="validation_error",
                       status_code=400, details={"field": "at"})
    return parsed


class _Participation(APIView):
    permission_classes = [IsAuthenticated, IsProduction]


class _Command(_Participation):
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "commands"


class SuggestedShiftView(_Participation):
    @extend_schema(
        summary="Shift suggested for a workstation at one instant",
        parameters=[
            OpenApiParameter(name="workstation", required=True, type=str),
            OpenApiParameter(name="at", required=False, type=str),
        ],
    )
    def get(self, request):
        workstation = request.query_params.get("workstation")
        if not workstation:
            raise ApiError("workstation is required.", code="validation_error", status_code=400,
                           details={"field": "workstation"})
        return Response(_call(lambda: suggest_shift(
            workstation=workstation, at=_instant(request.query_params.get("at")))))


class StartShiftView(_Command):
    @extend_schema(summary="START MY SHIFT", request=StartSerializer)
    def post(self, request):
        data = _validated(StartSerializer, _body(request, StartSerializer().fields))
        row, transferred_from, created = _call(lambda: claim_shift(
            operator=request.user, workstation=data["workstation"], shift_id=data["shift"]))
        payload = _call(lambda: present(row))
        if transferred_from is not None:
            payload["transferred_from"] = transferred_from
        return Response(payload, status=201 if created else 200)


class JoinJobView(_Command):
    @extend_schema(summary="Join a job on the current shift", request=JoinSerializer)
    def post(self, request):
        data = _validated(JoinSerializer, _body(request, JoinSerializer().fields))
        row = _call(lambda: join_job(
            operator=request.user, job=data["job"], workstation=data.get("workstation")))
        return Response(_call(lambda: present(row)))


class LeaveJobView(_Command):
    @extend_schema(summary="Leave a job without ending the shift", request=LeaveSerializer)
    def post(self, request):
        data = _validated(LeaveSerializer, _body(request, LeaveSerializer().fields))
        row = _call(lambda: leave_job(operator=request.user, job=data["job"]))
        return Response(_call(lambda: present(row)))


class EndShiftView(_Command):
    @extend_schema(summary="END MY SHIFT / HANDOVER")
    def post(self, request):
        _body(request, ())
        rows = _call(lambda: end_shift(operator=request.user))
        return Response({"intervals": [_call(lambda row=row: present(row)) for row in rows]})


class ReconcileView(_Command):
    permission_classes = [IsAuthenticated, IsSupervisor]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "commands"

    @extend_schema(
        summary="Confirm an uncertain participation interval",
        request=ReconcileSerializer,
    )
    def post(self, request):
        data = _validated(ReconcileSerializer, _body(request, ReconcileSerializer().fields))
        row = _call(lambda: reconcile_interval(
            interval_id=data["interval_id"],
            ended_at=data.get("ended_at"),
            actor=request.user,
        ))
        return Response(row)


class CoverageView(_Participation):
    @extend_schema(
        summary="Whether production is running with no open operator interval",
        parameters=[OpenApiParameter(name="workstation", required=True, type=str)],
    )
    def get(self, request):
        workstation = request.query_params.get("workstation")
        if not workstation:
            raise ApiError("workstation is required.", code="validation_error", status_code=400,
                           details={"field": "workstation"})
        return Response(_call(lambda: coverage(workstation=workstation)))


class LabourView(_Participation):
    permission_classes = [IsAuthenticated, IsDashboardViewer]

    @extend_schema(
        summary="Elapsed and labour minutes for closed participation intervals",
        parameters=[
            OpenApiParameter(name="job", required=False, type=str),
            OpenApiParameter(name="operator", required=False, type=str),
        ],
    )
    def get(self, request):
        job = request.query_params.get("job") or None
        operator = request.query_params.get("operator") or None
        if operator is not None and not operator.isdigit():
            raise ApiError("operator must be an id.", code="validation_error", status_code=400,
                           details={"field": "operator"})
        user = None if operator is None else _operator(int(operator))
        return Response(_call(lambda: labour(job=job, operator=user)))


class AttributionView(_Participation):
    @extend_schema(
        summary="Shift attribution of quantity events, without changing their timestamps",
        parameters=[OpenApiParameter(name="job", required=True, type=str)],
    )
    def get(self, request):
        job = request.query_params.get("job")
        if not job:
            raise ApiError("job is required.", code="validation_error", status_code=400,
                           details={"field": "job"})
        return Response(_call(lambda: quantity_attribution(job=job)))


def _operator(user_id):
    user = get_user_model().objects.filter(pk=user_id).first()
    if user is None:
        raise ApiError("Unknown operator.", code="not_found", status_code=404,
                       details={"field": "operator"})
    return user
