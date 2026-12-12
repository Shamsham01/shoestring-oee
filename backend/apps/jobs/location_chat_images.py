"""Resize and compress location chat photo uploads for lightweight SSD storage."""

from __future__ import annotations

import io
import logging
import uuid
from pathlib import Path

from django.conf import settings
from PIL import Image, ImageOps, UnidentifiedImageError

from apps.core.errors import ApiError

logger = logging.getLogger(__name__)

STORAGE_MESSAGE = (
    "Photo storage is not writable. Ask an administrator to give the "
    "application write access to the media folder."
)

MAX_EDGE = 1024
JPEG_QUALITY = 75
RELATIVE_PREFIX = "location_chat"


def process_image_upload(uploaded) -> tuple[bytes, int, int]:
    """Return JPEG bytes and (width, height). Rejects non-images."""
    try:
        raw = uploaded.read()
        image = Image.open(io.BytesIO(raw))
        image.verify()
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise ApiError(
            "Upload a JPEG or PNG image.",
            code="validation_error",
            status_code=400,
            details={"field": "image"},
        ) from exc
    try:
        image = Image.open(io.BytesIO(raw))
        image = ImageOps.exif_transpose(image)
        if image.mode not in ("RGB", "L"):
            image = image.convert("RGB")
        elif image.mode == "L":
            image = image.convert("RGB")
        image.thumbnail((MAX_EDGE, MAX_EDGE), Image.Resampling.LANCZOS)
        buffer = io.BytesIO()
        image.save(
            buffer,
            format="JPEG",
            quality=JPEG_QUALITY,
            optimize=True,
            progressive=True,
        )
        width, height = image.size
        return buffer.getvalue(), width, height
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise ApiError(
            "Could not read the image.",
            code="validation_error",
            status_code=400,
            details={"field": "image"},
        ) from exc


def save_preview(workstation_id, jpeg_bytes: bytes) -> str:
    """Write JPEG under MEDIA_ROOT and return a path relative to MEDIA_ROOT."""
    name = f"{uuid.uuid4().hex}.jpg"
    relative = Path(RELATIVE_PREFIX) / str(workstation_id) / name
    absolute = Path(settings.MEDIA_ROOT) / relative
    try:
        absolute.parent.mkdir(parents=True, exist_ok=True)
        absolute.write_bytes(jpeg_bytes)
    except OSError as exc:
        logger.exception(
            "Could not save location chat photo for workstation %s under %s",
            workstation_id,
            absolute.parent,
        )
        raise ApiError(
            STORAGE_MESSAGE,
            code="storage_unavailable",
            status_code=503,
            details={"field": "image"},
        ) from exc
    return relative.as_posix()


def absolute_media_path(relative_path: str) -> Path:
    root = Path(settings.MEDIA_ROOT).resolve()
    target = (root / relative_path).resolve()
    if not str(target).startswith(str(root)):
        raise ApiError("Invalid image path.", code="not_found", status_code=404)
    return target
