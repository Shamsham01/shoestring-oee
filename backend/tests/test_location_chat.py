"""Location chat API: messages, images, auth, and workstation isolation."""

import io
import uuid

import pytest
from django.contrib.auth.models import Group
from PIL import Image
from rest_framework.test import APIClient

from apps.accounts.roles import ALL_ROLES
from apps.jobs.models import LocationMessage
from apps.masterdata.models import Station

from .test_api_auth import assert_error


def key():
    return uuid.uuid4().hex


def _roles():
    for role in ALL_ROLES:
        Group.objects.get_or_create(name=role.value)


@pytest.fixture
def station_a(site):
    return Station.objects.create(site=site, code="ST-A", name="Bench A")


@pytest.fixture
def station_b(site):
    return Station.objects.create(site=site, code="ST-B", name="Bench B")


@pytest.fixture
def operator(make_user):
    return make_user("op-chat", "operator")


@pytest.fixture
def api(operator):
    client = APIClient()
    client.force_login(operator)
    return client


def chat_url(station_id):
    return f"/api/v1/workstations/{station_id}/chat/"


def image_url(station_id, message_id):
    return f"/api/v1/workstations/{station_id}/chat/{message_id}/image/"


def large_png_bytes(width=2400, height=1800):
    image = Image.new("RGB", (width, height), color=(200, 40, 40))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.mark.django_db
def test_post_text_and_list(api, station_a, settings, tmp_path):
    _roles()
    settings.MEDIA_ROOT = tmp_path
    response = api.post(chat_url(station_a.pk), {"body": "Shift handover complete"}, format="json")
    assert response.status_code == 201
    body = response.json()
    assert body["body"] == "Shift handover complete"
    assert body["author_name"] == "op-chat"
    listed = api.get(chat_url(station_a.pk))
    assert listed.status_code == 200
    messages = listed.json()["messages"]
    assert len(messages) == 1
    assert messages[0]["body"] == "Shift handover complete"


@pytest.mark.django_db
def test_image_upload_resized_jpeg(api, station_a, settings, tmp_path):
    _roles()
    settings.MEDIA_ROOT = tmp_path
    response = api.post(
        chat_url(station_a.pk),
        {"body": "Fault photo", "image": io.BytesIO(large_png_bytes())},
        format="multipart",
    )
    assert response.status_code == 201
    data = response.json()
    assert data["image_url"]
    row = LocationMessage.objects.get(pk=data["id"])
    assert row.image_path.endswith(".jpg")
    stored = tmp_path / row.image_path
    assert stored.is_file()
    with Image.open(stored) as saved:
        assert max(saved.size) <= 1024
        assert saved.format == "JPEG"
    # Lightweight preview, not a multi-megabyte original.
    assert stored.stat().st_size <= 512 * 1024
    assert stored.stat().st_size < 2400 * 1800
    img_response = api.get(data["image_url"])
    assert img_response.status_code == 200
    assert img_response["Content-Type"] == "image/jpeg"
    assert "Cache-Control" in img_response


@pytest.mark.django_db
def test_rejects_non_image(api, station_a, settings, tmp_path):
    _roles()
    settings.MEDIA_ROOT = tmp_path
    bad = api.post(
        chat_url(station_a.pk),
        {"body": "nope", "image": io.BytesIO(b"not-an-image")},
        format="multipart",
    )
    assert_error(bad, 400, "validation_error")


@pytest.mark.django_db
def test_requires_body_or_image(api, station_a):
    _roles()
    assert_error(api.post(chat_url(station_a.pk), {}, format="json"), 400, "validation_error")


@pytest.mark.django_db
def test_auth_permissions(api_client, station_a, make_user):
    _roles()
    assert_error(api_client.get(chat_url(station_a.pk)), 401, "not_authenticated")
    api_client.force_login(make_user("rep", "reporting"))
    assert_error(api_client.get(chat_url(station_a.pk)), 403, "permission_denied")


@pytest.mark.django_db
def test_cross_workstation_isolation(api, station_a, station_b, settings, tmp_path):
    _roles()
    settings.MEDIA_ROOT = tmp_path
    created = api.post(
        chat_url(station_a.pk),
        {"body": "Only on A", "image": io.BytesIO(large_png_bytes(800, 600))},
        format="multipart",
    ).json()
    on_b = api.get(chat_url(station_b.pk)).json()["messages"]
    assert on_b == []
    assert api.get(image_url(station_b.pk, created["id"])).status_code == 404
    assert api.get(image_url(station_a.pk, created["id"])).status_code == 200
    wrong = LocationMessage.objects.get(pk=created["id"])
    assert wrong.workstation_id == station_a.pk
