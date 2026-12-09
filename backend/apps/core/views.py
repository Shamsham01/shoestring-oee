import logging

from django.conf import settings
from django.db import connection
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

logger = logging.getLogger(__name__)


@extend_schema(
    summary="Service health",
    description="Unauthenticated liveness and database readiness check. Returns 503 when "
    "PostgreSQL is unreachable. Exposes no configuration or data.",
    responses={
        200: inline_serializer(
            "Health",
            {
                "status": serializers.CharField(),
                "database": serializers.CharField(),
                "version": serializers.CharField(),
            },
        )
    },
)
@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def health(request):
    database = "ok"
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except Exception:  # noqa: BLE001 - any failure means "not ready"
        logger.warning("Health check: database unavailable", exc_info=True)
        database = "unavailable"

    healthy = database == "ok"
    return Response(
        {"status": "ok" if healthy else "degraded", "database": database,
         "version": settings.VERSION},
        status=200 if healthy else 503,
    )
