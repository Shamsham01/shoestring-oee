"""@mentions in location chat: structured storage, suggestions and notifications."""

import pytest
from rest_framework.test import APIClient

from apps.jobs.models import LocationMessage
from apps.masterdata.models import Station
from apps.notifications.models import Notification

from .test_api_auth import assert_error


@pytest.fixture
def bench(site):
    return Station.objects.create(site=site, code="ST-M", name="Mention bench")


@pytest.fixture
def people(make_user):
    return {
        "author": make_user("ann", "operator"),
        "bob": make_user("bob.smith", "supervisor"),
        "cat": make_user("cat", "operator"),
        "rep": make_user("rex", "reporting"),
    }


def client_for(user):
    client = APIClient()
    client.force_login(user)
    return client


def url(station, *rest):
    return "/api/v1/workstations/" + str(station.pk) + "/chat/" + "".join(rest)


def test_a_mention_is_stored_highlightable_and_notified_once(bench, people):
    api = client_for(people["author"])
    sent = api.post(url(bench), {"body": "@bob.smith please check, @rex @nobody and @ann"},
                    format="json")
    assert sent.status_code == 201
    body = sent.json()
    # Structured: only real people with a production role, not the reporting user.
    assert {m["username"] for m in body["mentions"]} == {"bob.smith", "ann"}
    message = LocationMessage.objects.get(pk=body["id"])
    assert set(message.mentions.values_list("username", flat=True)) == {"bob.smith", "ann"}
    # No self-notification for the author.
    (alert,) = Notification.objects.filter(kind="chat_mention")
    assert alert.recipient == people["bob"]
    assert alert.link == "/chat/" + str(bench.pk) + "?message=" + str(message.pk)
    assert alert.title == "ann mentioned you at Mention bench"
    listed = api.get(url(bench)).json()["messages"][0]
    assert {m["username"] for m in listed["mentions"]} == {"bob.smith", "ann"}

    # Editing keeps one notification per person and adds newly mentioned people.
    edited = api.patch(url(bench, str(message.pk) + "/"),
                       {"body": "@bob.smith and @cat please check"}, format="json")
    assert edited.status_code == 200 and edited.json()["edited_at"]
    assert Notification.objects.filter(recipient=people["bob"]).count() == 1
    assert Notification.objects.filter(recipient=people["cat"]).count() == 1
    api.patch(url(bench, str(message.pk) + "/"), {"body": "@bob.smith @cat again"},
              format="json")
    assert Notification.objects.filter(kind="chat_mention").count() == 2

    other = client_for(people["cat"])
    assert_error(other.patch(url(bench, str(message.pk) + "/"), {"body": "hijack"},
                             format="json"), 403, "permission_denied")
    # The bell shows only my own notifications.
    mine = client_for(people["bob"]).get("/api/v1/notifications/").json()
    assert [row["kind"] for row in mine["results"]] == ["chat_mention"]
    assert mine["unread_count"] == 1


def test_mention_suggestions_are_production_users_without_me(bench, people):
    api = client_for(people["author"])
    names = [row["username"] for row in api.get(url(bench, "mentionable/")).json()["results"]]
    assert names == ["bob.smith", "cat"]
    assert [row["username"] for row in
            api.get(url(bench, "mentionable/"), {"q": "@bo"}).json()["results"]] == ["bob.smith"]
    assert_error(client_for(people["rep"]).get(url(bench, "mentionable/")), 403,
                 "permission_denied")
