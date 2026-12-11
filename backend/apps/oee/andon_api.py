"""REST API for saved Andon TV views and live payloads."""

from __future__ import annotations

from django.db import IntegrityError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsAndonViewer, IsSupervisor
from apps.catalogue.services import installation_site
from apps.core.errors import ApiError
from apps.oee.andon_live import live_for_view
from apps.oee.andon_serializers import parse_write, save_workstations, serialize_view
from apps.oee.models import AndonView


class _AndonRead(APIView):
    permission_classes = [IsAuthenticated, IsAndonViewer]
    http_method_names = ["get", "head", "options"]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        installation_site()


class AndonViewListView(_AndonRead):
    http_method_names = ["get", "post", "head", "options"]

    def get(self, request):
        site = installation_site()
        rows = AndonView.objects.filter(site=site).order_by("name")
        return Response([serialize_view(row) for row in rows])

    def post(self, request):
        if not IsSupervisor().has_permission(request, self):
            raise ApiError("You do not have a role that permits this action.",
                           code="permission_denied", status_code=403)
        site = installation_site()
        view, workstation_ids = parse_write(request.data, site=site)
        try:
            view.save()
            save_workstations(view, workstation_ids)
        except IntegrityError as exc:
            raise ApiError("A view with this name already exists.", code="validation_error",
                           status_code=400, details={"field": "name"}) from exc
        return Response(serialize_view(view), status=201)


class AndonViewDetailView(APIView):
    permission_classes = [IsAuthenticated, IsAndonViewer]
    http_method_names = ["get", "patch", "delete", "head", "options"]

    def get_permissions(self):
        if self.request.method in ("PATCH", "DELETE"):
            return [IsAuthenticated(), IsSupervisor()]
        return super().get_permissions()

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        installation_site()

    def _load(self, view_id):
        site = installation_site()
        row = AndonView.objects.filter(pk=view_id, site=site).first()
        if row is None:
            raise ApiError("Unknown Andon view.", code="not_found", status_code=404)
        return row

    def get(self, request, view_id):
        return Response(serialize_view(self._load(view_id)))

    def patch(self, request, view_id):
        view = self._load(view_id)
        view, workstation_ids = parse_write(request.data, site=view.site, instance=view)
        try:
            view.save()
            save_workstations(view, workstation_ids)
        except IntegrityError as exc:
            raise ApiError("A view with this name already exists.", code="validation_error",
                           status_code=400, details={"field": "name"}) from exc
        return Response(serialize_view(view))

    def delete(self, request, view_id):
        view = self._load(view_id)
        view.delete()
        return Response(status=204)


class AndonViewSlugView(_AndonRead):
    def get(self, request, slug):
        site = installation_site()
        row = AndonView.objects.filter(site=site, slug=slug).first()
        if row is None:
            raise ApiError("Unknown Andon view.", code="not_found", status_code=404)
        return Response(serialize_view(row))


class AndonLiveQuickView(_AndonRead):
    def get(self, request):
        return Response(live_for_view(None))


class AndonLiveViewView(_AndonRead):
    def get(self, request, view_id):
        view = AndonView.objects.filter(pk=view_id).first()
        if view is None:
            raise ApiError("Unknown Andon view.", code="not_found", status_code=404)
        return Response(live_for_view(view))


class AndonLiveSlugView(_AndonRead):
    def get(self, request, slug):
        site = installation_site()
        view = AndonView.objects.filter(site=site, slug=slug).first()
        if view is None:
            raise ApiError("Unknown Andon view.", code="not_found", status_code=404)
        return Response(live_for_view(view))
