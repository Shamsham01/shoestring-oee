"""Workstation-scoped location chat: text notes and lightweight photo previews."""

from __future__ import annotations

from django.http import FileResponse, Http404
from drf_spectacular.utils import extend_schema
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsProduction
from apps.accounts.roles import user_roles
from apps.core.errors import ApiError
from apps.jobs.location_chat_images import absolute_media_path, process_image_upload, save_preview
from apps.jobs.mentions import apply_mentions, suggest, user_ref
from apps.jobs.models import LocationMessage, ProductionJob, WorkstationState
from apps.jobs.views import _operator_name
from apps.masterdata.models import Station

_CHAT = [JSONParser, MultiPartParser, FormParser]
_LIMIT = 50


def _primary_role(user) -> str | None:
    roles = user_roles(user)
    for preferred in ("administrator", "supervisor", "operator"):
        if preferred in roles:
            return preferred
    return roles[0] if roles else None


def _message_payload(message: LocationMessage, workstation_id) -> dict:
    image_url = None
    if message.image_path:
        image_url = (
            f"/api/v1/workstations/{workstation_id}/chat/{message.pk}/image/")
    job_number = message.job.job_number if message.job_id else None
    return {
        "id": message.pk,
        "workstation_id": message.workstation_id,
        "body": message.body,
        "author_name": _operator_name(message.author),
        "author_role": _primary_role(message.author),
        "created_at": message.created_at,
        "job_id": message.job_id,
        "job_number": job_number,
        "image_url": image_url,
        "image_width": message.image_width,
        "image_height": message.image_height,
        "mentions": [user_ref(user) for user in message.mentions.all()],
        "edited_at": message.edited_at,
    }


def _active_job(station_id):
    try:
        state = WorkstationState.objects.select_related("current_session__job").get(
            station_id=station_id)
    except WorkstationState.DoesNotExist:
        return None
    session = state.current_session
    if session is None:
        return None
    return session.job


def _parse_job_id(raw, station_id):
    if raw in (None, ""):
        return _active_job(station_id)
    try:
        job = ProductionJob.objects.get(pk=raw)
    except ProductionJob.DoesNotExist as exc:
        raise ApiError("Unknown job.", code="not_found", status_code=404,
                       details={"field": "job_id"}) from exc
    return job


class WorkstationChatView(APIView):
    permission_classes = [IsAuthenticated, IsProduction]
    parser_classes = _CHAT

    @extend_schema(summary="Recent location chat for a workstation")
    def get(self, request, workstation_id):
        if not Station.objects.filter(pk=workstation_id).exists():
            raise ApiError("Unknown workstation.", code="not_found", status_code=404,
                           details={"field": "workstation"})
        rows = (LocationMessage.objects.filter(workstation_id=workstation_id)
                .select_related("author", "job").prefetch_related("mentions")
                .order_by("-created_at")[:_LIMIT])
        messages = [_message_payload(row, workstation_id) for row in reversed(rows)]
        return Response({"messages": messages})

    @extend_schema(summary="Post a location chat note or photo")
    def post(self, request, workstation_id):
        if not Station.objects.filter(pk=workstation_id).exists():
            raise ApiError("Unknown workstation.", code="not_found", status_code=404,
                           details={"field": "workstation"})
        raw_body = request.data.get("body")
        body = "" if raw_body is None else str(raw_body).strip()
        uploaded = request.FILES.get("image")
        if not body and uploaded is None:
            raise ApiError(
                "Enter a message or attach a photo.",
                code="validation_error",
                status_code=400,
                details={"field": "body"},
            )
        job = _parse_job_id(request.data.get("job_id"), workstation_id)
        image_path = ""
        image_width = None
        image_height = None
        if uploaded is not None:
            jpeg, image_width, image_height = process_image_upload(uploaded)
            image_path = save_preview(workstation_id, jpeg)
        message = LocationMessage.objects.create(
            workstation_id=workstation_id,
            job=job,
            author=request.user,
            body=body,
            image_path=image_path,
            image_width=image_width,
            image_height=image_height,
        )
        if body:
            apply_mentions(message, Station.objects.get(pk=workstation_id))
        return Response(_message_payload(message, workstation_id), status=201)


class WorkstationChatMessageView(APIView):
    """The author edits a note. Newly mentioned people are notified; nobody twice."""

    permission_classes = [IsAuthenticated, IsProduction]

    @extend_schema(summary="Edit my location chat note")
    def patch(self, request, workstation_id, message_id):
        message = (LocationMessage.objects.select_related("author", "job", "workstation")
                   .filter(pk=message_id, workstation_id=workstation_id).first())
        if message is None:
            raise ApiError("Unknown message.", code="not_found", status_code=404)
        if message.author_id != request.user.pk:
            raise ApiError("Only the author can edit a note.", code="permission_denied",
                           status_code=403)
        body = str(request.data.get("body") or "").strip()
        if not body and not message.image_path:
            raise ApiError("Enter a message.", code="validation_error", status_code=400,
                           details={"field": "body"})
        from django.utils import timezone

        message.body = body
        message.edited_at = timezone.now()
        message.save(update_fields=["body", "edited_at"])
        apply_mentions(message, message.workstation)
        return Response(_message_payload(message, workstation_id))


class WorkstationChatMentionableView(APIView):
    """People who can be @mentioned: active users with a production role."""

    permission_classes = [IsAuthenticated, IsProduction]

    @extend_schema(summary="People to @mention in location chat")
    def get(self, request, workstation_id):
        if not Station.objects.filter(pk=workstation_id).exists():
            raise ApiError("Unknown workstation.", code="not_found", status_code=404,
                           details={"field": "workstation"})
        return Response({"results": suggest(request.query_params.get("q", ""),
                                            exclude=request.user)})


class WorkstationChatImageView(APIView):
    permission_classes = [IsAuthenticated, IsProduction]

    @extend_schema(summary="Location chat photo preview")
    def get(self, request, workstation_id, message_id):
        try:
            message = LocationMessage.objects.get(pk=message_id)
        except LocationMessage.DoesNotExist as exc:
            raise Http404 from exc
        if message.workstation_id != workstation_id or not message.image_path:
            raise Http404
        path = absolute_media_path(message.image_path)
        if not path.is_file():
            raise Http404
        response = FileResponse(path.open("rb"), content_type="image/jpeg")
        response["Cache-Control"] = "private, max-age=86400"
        return response
