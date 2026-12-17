import io

import pytest

from apps.masterdata.models import ProductionCell, Station

from .test_cell_flow import line
from .test_location_chat import chat_url, large_png_bytes
from .test_production_api import login

__all__ = ["line"]


@pytest.mark.django_db
def test_cell_chat_keeps_shared_photos_private_and_includes_legacy_notes(
        api_client, job, line, make_user, settings, tmp_path):
    cell, stations = line
    settings.MEDIA_ROOT = tmp_path
    user = make_user("cell-chat", "operator")
    login(api_client, user)
    url = f"/api/v1/cells/{cell.pk}/chat/"
    too_long = api_client.post(url, {"body": "A" * 2001}, format="json")
    assert too_long.status_code == 400
    legacy = api_client.post(
        chat_url(stations[0].pk),
        {"body": "Bench handover", "image": io.BytesIO(large_png_bytes(300, 220))},
        format="multipart",
    )
    assert legacy.status_code == 201
    result = api_client.post(
        url, {"image": io.BytesIO(large_png_bytes())}, format="multipart",
    )
    assert result.status_code == 201, result.content
    shared = result.json()
    assert shared["station_id"] is None and shared["scope"] == "cell"
    assert 0 < shared["image_width"] <= 1024
    image = api_client.get(shared["image_url"])
    assert image.status_code == 200 and image["Content-Type"] == "image/jpeg"
    invalid = api_client.post(url, {"image": io.BytesIO(b"invalid")}, format="multipart")
    assert invalid.status_code == 400

    other = ProductionCell.objects.create(
        site=job.site, area=job.cell, code="OTHER", name="Other cell")
    for i in range(2):
        Station.objects.create(site=job.site, production_cell=other, code=f"O-{i}", name="Other")
    other_url = f"/api/v1/cells/{other.pk}/chat/"
    assert api_client.get(other_url).json()["messages"] == []
    assert api_client.get(other_url + f'{shared["id"]}/image/').status_code == 404
    messages = api_client.get(url).json()["messages"]
    assert [row["body"] for row in messages] == ["", "Bench handover"]
    assert messages[1]["station_name"] == stations[0].name
    assert messages[1]["image_url"] == legacy.json()["image_url"]
    assert api_client.get(f"/api/v1/cells/{cell.pk}/cockpit/").json()["messages"] == messages
    assert [m["body"] for m in api_client.get(chat_url(stations[0].pk)).json()["messages"]] == [
        "Bench handover",
    ]
    login(api_client, make_user("cell-chat-reporting", "reporting"))
    assert api_client.get(shared["image_url"]).status_code == 403
    assert api_client.get(url).status_code == 403


@pytest.mark.django_db
def test_single_station_uses_unchanged_bench_chat(api_client, job, make_user):
    cell = ProductionCell.objects.create(
        site=job.site, area=job.cell, code="SOLO", name="Single bench cell")
    bench = Station.objects.create(site=job.site, production_cell=cell, code="ONE", name="Solo")
    login(api_client, make_user("solo-chat", "operator"))
    url = f"/api/v1/cells/{cell.pk}/chat/"
    assert api_client.post(url, {"body": "no shared room"}, format="json").status_code == 404
    result = api_client.post(chat_url(bench.pk), {"body": "Bench note"}, format="json")
    assert result.status_code == 201
    cockpit = api_client.get(f"/api/v1/cells/{cell.pk}/cockpit/").json()
    assert [row["body"] for row in cockpit["messages"]] == ["Bench note"]
