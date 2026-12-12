"""Quality HTTP API. Recording is a command. Reads do not change history."""

from django.utils.dateparse import parse_datetime
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsSupervisor
from apps.core.errors import ApiError
from apps.jobs.views import (
    ProductionPagination,
    _actor,
    _command_response,
    _json_int,
    _key,
    _object,
    _operator_name,
    _Production,
    _require_single_site,
)
from apps.quality import reads
from apps.quality.models import QualityPolicy
from apps.quality.policy import policy_data, policy_for_new_job, select_policy
from apps.quality.services import correct_scrap_reason, record_disposition

_BODY = ("workstation", "job", "quantity", "reason", "notes", "occurred_at")


class _Supervisor(APIView):
    permission_classes = [IsAuthenticated, IsSupervisor]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        _require_single_site()


def _post(request, command):
    data = _object(request, _BODY)
    _json_int(data, "quantity")
    if "quantity" not in data:
        raise ApiError("quantity is required.", code="validation_error", status_code=400,
                       details={"field": "quantity"})
    if "job" not in data:
        raise ApiError("job is required.", code="validation_error", status_code=400,
                       details={"field": "job"})
    if "workstation" not in data:
        raise ApiError("workstation is required.", code="validation_error", status_code=400,
                       details={"field": "workstation"})
    notes = data.get("notes", "")
    if notes is None:
        notes = ""
    result = record_disposition(
        command=command,
        actor=_actor(request),
        idempotency_key=_key(request),
        job_id=data["job"],
        station_id=data["workstation"],
        quantity=data["quantity"],
        reason_id=data.get("reason"),
        notes=notes,
        occurred_at=_occurred_at(data),
    )
    response = _command_response(result)
    response.data["quality"] = reads.job_account(result.job.pk)
    return response


def _occurred_at(data):
    if "occurred_at" not in data or data["occurred_at"] is None:
        return None
    value = data["occurred_at"]
    parsed = parse_datetime(value) if isinstance(value, str) else None
    if parsed is None or parsed.tzinfo is None:
        raise ApiError("occurred_at must be a timezone-aware time.", code="validation_error",
                       status_code=400, details={"field": "occurred_at"})
    return parsed


class _Record(_Production):
    command = ""
    summary = ""

    @extend_schema(summary="Record a quality disposition")
    def post(self, request):
        return _post(request, self.command)


class FirstPassAcceptedView(_Record):
    command = "first_pass_accepted"


class ScrapView(_Record):
    command = "scrap"


class ReworkRequiredView(_Record):
    command = "rework_required"


class ReworkAcceptedView(_Record):
    command = "rework_accepted"


class ReworkScrapView(_Record):
    command = "rework_scrap"


class ReworkCompletedView(_Record):
    command = "rework_completed"
    summary = "Record rework that is already completed and accepted"


class JobQualityView(_Production):
    @extend_schema(summary="Quality figures for one job")
    def get(self, request, job_id):
        return Response(reads.job_account(job_id))


class ScrapReasonCorrectionView(_Supervisor):
    @extend_schema(summary="Correct the reason on a scrap disposition event")
    def patch(self, request, job_id, event_id):
        data = _object(request, ("reason",))
        if "reason" not in data:
            raise ApiError("reason is required.", code="validation_error", status_code=400,
                           details={"field": "reason"})
        body = correct_scrap_reason(
            actor=_actor(request),
            idempotency_key=_key(request),
            job_id=job_id,
            event_id=event_id,
            reason_id=data["reason"],
        )
        return Response(body, status=200)


class JobQualityHistoryView(_Production):
    pagination_class = ProductionPagination

    @extend_schema(summary="Quality events for one job, newest first")
    def get(self, request, job_id):
        paginator = self.pagination_class()
        page = paginator.paginate_queryset(reads.history(job_id), request, view=self)
        return paginator.get_paginated_response([_history_row(event) for event in page])


class QualityReasonListView(_Production):
    pagination_class = ProductionPagination

    @extend_schema(summary="Scrap and rework reasons the caller may choose", parameters=[
        OpenApiParameter(name="disposition", required=False, type=str)])
    def get(self, request):
        operator_only = (request.user.groups.filter(name="operator").exists()
                         and not request.user.groups.filter(
                             name__in=["supervisor", "administrator"]).exists()
                         and not request.user.is_superuser)
        rows = reads.reasons(operator_only, request.query_params.get("disposition") or None)
        paginator = self.pagination_class()
        page = paginator.paginate_queryset(rows, request, view=self)
        return paginator.get_paginated_response([{
            "id": row.id,
            "code": row.code,
            "name": row.name,
            "description": row.description,
            "category": row.category,
            "kind": row.kind,
            "applies_to": list(row.applies_to or []),
            "operator_selectable": row.operator_selectable,
            "parent": row.parent_id,
        } for row in page])


class QualityPolicyView(_Supervisor):
    @extend_schema(summary="Quality policy used for new jobs")
    def get(self, request):
        current = policy_for_new_job()
        rows = QualityPolicy.objects.order_by("-effective_at")
        return Response({
            "current": policy_data(current),
            "policies": [policy_data(row) for row in rows],
        })

    @extend_schema(summary="Select the quality policy for jobs created from now")
    def post(self, request):
        data = _object(request, ("code",))
        code = data.get("code")
        if not isinstance(code, str):
            raise ApiError("code is required.", code="validation_error", status_code=400,
                           details={"field": "code"})
        row, created = select_policy(code)
        return Response(policy_data(row), status=201 if created else 200)


class QualitySummaryView(_Supervisor):
    @extend_schema(summary="Quality totals for a supervisor", parameters=[
        OpenApiParameter(name=name, required=False, type=str)
        for name in (
            "workstation", "job", "product", "operation", "reason", "from", "to",
            "product_id", "product_family_id", "operation_id", "date_from", "date_to")])
    def get(self, request):
        return Response(reads.summary(request.query_params))


def _history_row(event):
    payload = event.payload or {}
    reason = event.reason
    station = event.station
    notes = payload.get("notes")
    return {
        "id": event.id,
        "event_type": event.event_type,
        "occurred_at": event.occurred_at,
        "received_at": event.received_at,
        "sequence": event.sequence,
        "command_id": event.command_id,
        "command_index": event.command_index,
        "station": None if station is None else station.id,
        "operator_id": event.recorded_by_id,
        "operator_name": _operator_name(event.recorded_by),
        "reason": None if reason is None else reason.id,
        "reason_code": None if reason is None else reason.code,
        "reason_name": None if reason is None else reason.name,
        "quantity": event.quantity,
        "quantity_category": event.quantity_category,
        "disposition": payload.get("disposition"),
        "notes": notes if isinstance(notes, str) else "",
        "quality_policy": payload.get("quality_policy"),
        "quality_definition": payload.get("quality_definition"),
    }
