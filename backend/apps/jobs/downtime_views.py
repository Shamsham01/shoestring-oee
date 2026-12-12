"""Read-only downtime. Commands stay on the existing pause and resume endpoints."""

from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.response import Response

from apps.core.errors import ApiError
from apps.jobs.interruptions import (
    describe_interruptions,
    filtered_interruptions,
    job_time,
    summarise,
    workstation_time,
)
from apps.jobs.models import ProductionJob
from apps.jobs.serializers import (
    InterruptionSerializer,
    InterruptionSummarySerializer,
    TimeAccountSerializer,
)
from apps.jobs.views import _Page, _Production
from apps.masterdata.models import Station


def _as_of():
    return timezone.now()


class InterruptionListView(_Page):
    @extend_schema(
        summary="Interruptions recorded by pause and resume",
        parameters=[
            OpenApiParameter(name="workstation", required=False, type=str),
            OpenApiParameter(name="job", required=False, type=str),
            OpenApiParameter(name="reason", required=False, type=str),
            OpenApiParameter(name="from", required=False, type=str),
            OpenApiParameter(name="to", required=False, type=str),
            OpenApiParameter(name="product_id", required=False, type=str),
            OpenApiParameter(name="product_family_id", required=False, type=str),
            OpenApiParameter(name="operation_id", required=False, type=str),
            OpenApiParameter(name="date_from", required=False, type=str),
            OpenApiParameter(name="date_to", required=False, type=str),
            OpenApiParameter(name="classification", required=False, type=str),
            OpenApiParameter(name="data_quality", required=False, type=str),
        ],
        responses={200: InterruptionSerializer(many=True)},
    )
    def get(self, request):
        rows, _window_from, _window_to = filtered_interruptions(request.query_params, _as_of())
        paginator, page = self._page(request, rows)
        return paginator.get_paginated_response(describe_interruptions(page, _as_of()))


class InterruptionSummaryView(_Production):
    @extend_schema(
        summary="Interruption time by reason, for the same filters as the list",
        parameters=[
            OpenApiParameter(name="workstation", required=False, type=str),
            OpenApiParameter(name="job", required=False, type=str),
            OpenApiParameter(name="reason", required=False, type=str),
            OpenApiParameter(name="from", required=False, type=str),
            OpenApiParameter(name="to", required=False, type=str),
            OpenApiParameter(name="product_id", required=False, type=str),
            OpenApiParameter(name="product_family_id", required=False, type=str),
            OpenApiParameter(name="operation_id", required=False, type=str),
            OpenApiParameter(name="date_from", required=False, type=str),
            OpenApiParameter(name="date_to", required=False, type=str),
            OpenApiParameter(name="classification", required=False, type=str),
            OpenApiParameter(name="data_quality", required=False, type=str),
        ],
        responses={200: InterruptionSummarySerializer},
    )
    def get(self, request):
        as_of = _as_of()
        rows, window_from, window_to = filtered_interruptions(request.query_params, as_of)
        return Response(summarise(rows, as_of, window_from, window_to))


class JobTimeView(_Production):
    @extend_schema(summary="Elapsed, interruption and net time for one job",
                   responses={200: TimeAccountSerializer})
    def get(self, request, job_id):
        if not ProductionJob.objects.filter(pk=job_id).exists():
            raise ApiError("Unknown job.", code="not_found", status_code=404,
                           details={"field": "job"})
        return Response(job_time(job_id, _as_of()))


class WorkstationTimeView(_Production):
    @extend_schema(summary="Elapsed, interruption and net time for one workstation",
                   responses={200: TimeAccountSerializer})
    def get(self, request, station_id):
        if not Station.objects.filter(pk=station_id).exists():
            raise ApiError("Unknown workstation.", code="not_found", status_code=404,
                           details={"field": "workstation"})
        return Response(workstation_time(station_id, _as_of()))
