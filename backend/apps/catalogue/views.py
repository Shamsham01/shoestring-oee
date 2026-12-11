"""Catalogue import and item lookup. Import writes only when an administrator confirms."""

from django.http import HttpResponse
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsAdministrator, IsProduction
from apps.catalogue.csvimport import TEMPLATE
from apps.catalogue.lookup import job_status, product_for_item, unfinished_jobs
from apps.catalogue.models import CatalogueImport
from apps.catalogue.services import (
    commit_catalogue,
    installation_site,
    preview_catalogue,
)
from apps.core.errors import ApiError
from apps.jobs.views import ProductionPagination

_FILE = [MultiPartParser, FormParser]


def _uploaded(request):
    uploaded = request.FILES.get("file")
    if uploaded is None:
        raise ApiError(
            "Choose a CSV or Excel (.xlsx) file.",
            code="validation_error", status_code=400, details={"field": "file"})
    return uploaded


class TemplateView(APIView):
    permission_classes = [IsAuthenticated, IsAdministrator]

    @extend_schema(summary="Download the product catalogue CSV template")
    def get(self, request):
        response = HttpResponse(TEMPLATE, content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = (
            'attachment; filename="product-catalogue-template.csv"')
        return response


class PreviewView(APIView):
    permission_classes = [IsAuthenticated, IsAdministrator]
    parser_classes = _FILE

    @extend_schema(summary="Preview a product catalogue CSV or Excel file without writing")
    def post(self, request):
        return Response(preview_catalogue(uploaded=_uploaded(request)))


class CommitView(APIView):
    permission_classes = [IsAuthenticated, IsAdministrator]
    parser_classes = _FILE

    @extend_schema(summary="Commit a previewed product catalogue CSV or Excel file")
    def post(self, request):
        payload, status = commit_catalogue(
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
    permission_classes = [IsAuthenticated, IsAdministrator]

    @extend_schema(summary="Catalogue import history, one page at a time", parameters=[
        OpenApiParameter(name="page", required=False, type=int),
    ])
    def get(self, request):
        rows = CatalogueImport.objects.select_related("imported_by").order_by("-started_at")
        paginator = ProductionPagination()
        page = paginator.paginate_queryset(rows, request, view=self)
        return paginator.get_paginated_response([_history(row) for row in page])


class ImportDetailView(APIView):
    permission_classes = [IsAuthenticated, IsAdministrator]

    @extend_schema(summary="One catalogue import, including the stored sample rows")
    def get(self, request, import_id):
        row = CatalogueImport.objects.select_related("imported_by").filter(pk=import_id).first()
        if row is None:
            raise ApiError("Unknown import.", code="not_found", status_code=404)
        return Response(_history(row, samples=True))


class ItemLookupView(APIView):
    """Read-only item lookup for a later milestone. It does not start a job."""

    permission_classes = [IsAuthenticated, IsProduction]

    @extend_schema(
        summary="Find a product by item number and list its unfinished jobs",
        parameters=[OpenApiParameter(name="code", required=True, type=str)],
    )
    def get(self, request):
        from apps.masterdata.item_codes import require_item_code

        site = installation_site()
        code = require_item_code(request.query_params.get("code", ""), field="code")
        product = product_for_item(site, code)
        if product is None:
            raise ApiError("Unknown item number.", code="not_found", status_code=404,
                           details={"field": "code"})
        paginator = ProductionPagination()
        page = paginator.paginate_queryset(unfinished_jobs(product), request, view=self)
        body = paginator.get_paginated_response([_job_row(job) for job in page])
        body.data = {"product": _product_row(product), "unfinished_jobs": body.data}
        return body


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
        "families_created": row.families_created_count,
        "errors": row.error_count,
        "warnings": row.warning_count,
    }
    if samples:
        body["samples"] = (row.summary or {}).get("samples") or {}
    return body


def _product_row(product):
    family = None
    if product.family_id:
        family = {
            "id": str(product.family_id),
            "code": product.family.code,
            "name": product.family.name,
        }
    return {
        "id": str(product.id),
        "code": product.code,
        "name": product.name,
        "description": product.description,
        "site": str(product.site_id),
        "is_active": product.is_active,
        "family": family,
    }


def _job_row(job):
    return {
        "id": str(job.id),
        "job_number": job.job_number,
        "status": job_status(job),
    }
