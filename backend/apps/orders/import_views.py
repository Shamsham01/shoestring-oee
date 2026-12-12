"""Schedule CSV import. Operators cannot preview or commit."""

from django.http import HttpResponse
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsSupervisor
from apps.core.errors import ApiError
from apps.jobs.views import ProductionPagination
from apps.orders.csvimport import TEMPLATE
from apps.orders.models import ScheduleImport
from apps.orders.schedule_import import commit_schedule, preview_schedule

_FILE = [MultiPartParser, FormParser]


def _uploaded(request):
    uploaded = request.FILES.get("file")
    if uploaded is None:
        raise ApiError(
            "Choose a CSV file.",
            code="validation_error", status_code=400, details={"field": "file"})
    return uploaded


class TemplateView(APIView):
    permission_classes = [IsAuthenticated, IsSupervisor]

    @extend_schema(summary="Download the schedule CSV template")
    def get(self, request):
        response = HttpResponse(TEMPLATE, content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = 'attachment; filename="schedule-template.csv"'
        return response


class PreviewView(APIView):
    permission_classes = [IsAuthenticated, IsSupervisor]
    parser_classes = _FILE

    @extend_schema(summary="Preview a schedule CSV without writing orders or jobs")
    def post(self, request):
        return Response(preview_schedule(uploaded=_uploaded(request)))


class CommitView(APIView):
    permission_classes = [IsAuthenticated, IsSupervisor]
    parser_classes = _FILE

    @extend_schema(summary="Commit a previewed schedule CSV onto production orders")
    def post(self, request):
        payload, status = commit_schedule(
            user=request.user,
            uploaded=_uploaded(request),
            idempotency_key=request.headers.get("Idempotency-Key"),
        )
        if status == "rejected":
            raise ApiError(
                "The file was not imported.",
                code="validation_error", status_code=400, details=payload)
        code = 200 if payload["replayed"] else 201
        response = Response(payload, status=code)
        if payload["replayed"]:
            response["Idempotent-Replayed"] = "true"
        return response


class ImportListView(APIView):
    permission_classes = [IsAuthenticated, IsSupervisor]

    @extend_schema(summary="Schedule import history, one page at a time", parameters=[
        OpenApiParameter(name="page", required=False, type=int),
    ])
    def get(self, request):
        rows = ScheduleImport.objects.select_related("imported_by").order_by("-started_at")
        paginator = ProductionPagination()
        page = paginator.paginate_queryset(rows, request, view=self)
        return paginator.get_paginated_response([_history(row) for row in page])


class ImportDetailView(APIView):
    permission_classes = [IsAuthenticated, IsSupervisor]

    @extend_schema(summary="One schedule import, including the stored sample rows")
    def get(self, request, import_id):
        row = ScheduleImport.objects.select_related("imported_by").filter(pk=import_id).first()
        if row is None:
            raise ApiError("Unknown import.", code="not_found", status_code=404)
        return Response(_history(row, samples=True))


def _history(row, samples=False):
    body = {
        "id": str(row.id),
        "file_name": row.file_name,
        "checksum": row.checksum,
        "status": row.status,
        "started_at": row.started_at.isoformat(),
        "finished_at": row.finished_at.isoformat(),
        "imported_by": row.imported_by.username,
        "created": row.created_count,
        "updated": row.updated_count,
        "unchanged": row.unchanged_count,
        "jobs_created": row.jobs_created_count,
        "jobs_updated": row.jobs_updated_count,
        "cancelled": row.cancelled_count,
        "errors": row.error_count,
        "warnings": row.warning_count,
        "commit_mode": (row.summary or {}).get("commit_mode", "reject_file"),
    }
    if samples:
        body["samples"] = (row.summary or {}).get("samples") or {}
    return body
