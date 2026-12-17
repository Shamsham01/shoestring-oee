"""Cell-wide handover notes and photos, with legacy station notes in the feed."""

from django.http import FileResponse, Http404
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response

from apps.core.errors import ApiError
from apps.jobs.location_chat_images import absolute_media_path, process_image_upload, save_preview
from apps.jobs.models import CellMessage, LocationMessage
from apps.jobs.views import _operator_name
from apps.masterdata.models import ProductionCell, Station
from apps.orders.pull_views import ProductionView

_LIMIT = 50
_BODY_LIMIT = 2000


def message_payload(row, station=None):
    cell_scope = station is None
    parent = (f"cells/{row.production_cell_id}" if cell_scope
              else f"workstations/{station.pk}")
    return {
        "id": row.pk, "scope": "cell" if cell_scope else "workstation",
        "station_id": None if cell_scope else station.pk,
        "station_name": None if cell_scope else station.name,
        "author": _operator_name(row.author), "body": row.body, "created_at": row.created_at,
        "image_url": f"/api/v1/{parent}/chat/{row.pk}/image/" if row.image_path else None,
        "image_width": row.image_width, "image_height": row.image_height,
    }


def cell_messages(cell, stations):
    stations_by_id = {row.pk: row for row in stations}
    historical = (LocationMessage.objects.filter(workstation_id__in=stations_by_id)
                  .select_related("author").order_by("-created_at", "-id")[:_LIMIT])
    messages = [message_payload(row, stations_by_id[row.workstation_id]) for row in historical]
    if len(stations) > 1:
        shared = cell.messages.select_related("author").order_by("-created_at", "-id")[:_LIMIT]
        messages.extend(message_payload(row) for row in shared)
    return sorted(messages, key=lambda row: (row["created_at"], row["id"]), reverse=True)[:_LIMIT]


class _CellChat(ProductionView):
    def scope(self, cell_id):
        cell = ProductionCell.objects.filter(
            pk=cell_id, site=self.site, is_active=True, area__is_active=True,
            area__site=self.site,
        ).first()
        if cell is None:
            raise Http404
        stations = list(Station.objects.filter(
            production_cell=cell, site=self.site, is_active=True).only("id", "name"))
        if len(stations) < 2:
            raise Http404
        return cell, stations


class CellChatView(_CellChat):
    parser_classes = [MultiPartParser, JSONParser, FormParser]

    def get(self, request, cell_id):
        cell, stations = self.scope(cell_id)
        return Response({"messages": cell_messages(cell, stations)})

    def post(self, request, cell_id):
        cell, _ = self.scope(cell_id)
        body = str(request.data.get("body") or "").strip()
        if len(body) > _BODY_LIMIT:
            raise ApiError("Keep the message to 2,000 characters.", code="validation_error",
                           status_code=400, details={"field": "body"})
        uploaded = request.FILES.get("image")
        if not body and uploaded is None:
            raise ApiError("Enter a message or attach a photo.", code="validation_error",
                           status_code=400, details={"field": "body"})
        path = ""
        width = height = None
        if uploaded is not None:
            jpeg, width, height = process_image_upload(uploaded)
            path = save_preview(cell.pk, jpeg)
        row = CellMessage.objects.create(
            production_cell=cell, author=request.user, body=body,
            image_path=path, image_width=width, image_height=height,
        )
        return Response(message_payload(row), status=201)


class CellChatImageView(_CellChat):
    def get(self, request, cell_id, message_id):
        cell, _ = self.scope(cell_id)
        row = cell.messages.filter(pk=message_id).first()
        if row is None or not row.image_path:
            raise Http404
        path = absolute_media_path(row.image_path)
        if not path.is_file():
            raise Http404
        response = FileResponse(path.open("rb"), content_type="image/jpeg")
        response["Cache-Control"] = "private, max-age=86400"
        return response
