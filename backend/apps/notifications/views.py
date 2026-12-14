"""Notification bell API. Every signed-in user sees only their own notifications."""

from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsProduction, IsSupervisor
from apps.core.errors import ApiError
from apps.masterdata.models import Station

from .idle_alerts import refresh_station
from .models import Notification
from .serializers import notification_payload

LIST_LIMIT = 30


def _open_unread(user):
    return Notification.objects.filter(recipient=user, read_at__isnull=True,
                                       resolved_at__isnull=True, stale_at__isnull=True)


class NotificationListView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(summary="My notifications and unread count", responses={200: dict})
    def get(self, request):
        rows = (Notification.objects.filter(recipient=request.user)
                .order_by("-created_at")[:LIST_LIMIT])
        return Response({"unread_count": _open_unread(request.user).count(),
                         "results": [notification_payload(row) for row in rows]})


class NotificationReadView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(summary="Mark one notification read", request=None, responses={200: dict})
    def post(self, request, notification_id):
        row = Notification.objects.filter(pk=notification_id, recipient=request.user).first()
        if row is None:
            raise ApiError("Unknown notification.", code="not_found", status_code=404)
        if row.read_at is None:
            row.read_at = timezone.now()
            row.save(update_fields=["read_at"])
        return Response(notification_payload(row))


class NotificationReadAllView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(summary="Mark all my notifications read", request=None,
                   responses={200: dict})
    def post(self, request):
        count = Notification.objects.filter(recipient=request.user, read_at__isnull=True,
                                            stale_at__isnull=True).update(read_at=timezone.now())
        return Response({"marked": count, "unread_count": 0})


class AttentionView(APIView):
    """Open unexplained gaps alerted to me (supervisors and managers)."""

    permission_classes = [IsAuthenticated, IsSupervisor]

    @extend_schema(summary="Unexplained gaps that need my attention", responses={200: dict})
    def get(self, request):
        rows = list(Notification.objects.filter(
            recipient=request.user, kind=Notification.Kind.IDLE_GAP,
            resolved_at__isnull=True, stale_at__isnull=True).select_related(
                "workstation").order_by("-gap_start"))
        return Response({
            "count": len(rows),
            "unexplained_seconds": sum(row.unexplained_seconds for row in rows),
            "results": [{**notification_payload(row),
                         "workstation_name": row.workstation.name if row.workstation else None,
                         "workstation_code": row.workstation.code if row.workstation else None}
                        for row in rows[:5]],
        })


class DeferIdleGapView(APIView):
    """The operator chose "Declare later": alert the owners of the workstation now."""

    permission_classes = [IsAuthenticated, IsProduction]

    @extend_schema(summary="Leave an idle gap unexplained for now", request=None,
                   responses={200: dict})
    def post(self, request):
        data = request.data if isinstance(request.data, dict) else {}
        station_id = data.get("workstation")
        station = None
        if station_id:
            try:
                station = Station.objects.filter(pk=station_id, is_active=True).first()
            except (ValueError, Exception):  # noqa: BLE001
                station = None
        if station is None:
            raise ApiError("Unknown workstation.", code="not_found", status_code=404,
                           details={"field": "workstation"})
        stats = refresh_station(station.id) or {}
        return Response({"notified": stats.get("created", 0)})
