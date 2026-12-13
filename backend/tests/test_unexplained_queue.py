"""Supervisor queue of unexplained idle time."""

from datetime import UTC, datetime, time, timedelta

import pytest

from apps.masterdata.models import ReasonCode, Station
from apps.oee.unexplained import unexplained_queue

from .test_api_auth import assert_error
from .test_calendar import _assign, _shift
from .test_production_api import login

URL = "/api/v1/interruptions/unexplained/"
NOW = datetime(2026, 6, 4, 12, 0, tzinfo=UTC)


@pytest.fixture
def benches(site):
    shift = _shift(site, "Queue days", time(8, 0), time(16, 0))
    out = []
    for code in ("ST-Q1", "ST-Q2"):
        station = Station.objects.create(site=site, code=code, name="Bench " + code)
        _assign(site, shift, "Queue days", workstation=station)
        out.append(station)
    return out


@pytest.fixture
def reason(site):
    return ReasonCode.objects.create(
        site=site, kind=ReasonCode.Kind.PAUSE, code="CHG", name="Changeover",
        classification="UNPLANNED_DOWNTIME", operator_selectable=True)


def test_queue_lists_unexplained_gaps_for_a_day_and_a_workstation(benches):
    first, second = benches
    body = unexplained_queue(day="2026-06-02", now=NOW)
    assert body["count"] == 2
    assert {row["workstation"]["code"] for row in body["results"]} == {"ST-Q1", "ST-Q2"}
    row = body["results"][0]
    assert row["date"] == "2026-06-02"
    assert row["unexplained_seconds"] == 8 * 3600
    assert body["unexplained_seconds"] == 16 * 3600

    only = unexplained_queue(station_id=first.id, day="2026-06-02", now=NOW)
    assert [r["workstation"]["code"] for r in only["results"]] == ["ST-Q1"]

    rng = unexplained_queue(date_from="2026-06-02", date_to="2026-06-03", now=NOW)
    assert rng["count"] == 4
    assert rng["results"][0]["date"] == "2026-06-03"  # newest first

    assert unexplained_queue(day="2026-06-05", now=NOW)["count"] == 0  # future day
    assert unexplained_queue(day="2026-06-01", now=NOW)["count"] == 2  # Monday shift


def test_a_short_gap_is_not_queued(benches, site):
    first, _ = benches
    first.idle_gap_threshold_minutes = 600
    first.save()
    body = unexplained_queue(station_id=first.id, day="2026-06-02", now=NOW)
    assert body["count"] == 0


def test_queue_api_is_supervisor_only_and_validates(api_client, make_user, benches):
    login(api_client, make_user("q-op", "operator"))
    assert_error(api_client.get(URL), 403, "permission_denied")
    login(api_client, make_user("q-sup", "supervisor"))
    ok = api_client.get(URL, {"date": "2026-06-02"})
    assert ok.status_code == 200
    assert ok.json()["count"] == 2
    assert_error(api_client.get(URL, {"date": "soon"}), 400, "validation_error")
    assert_error(api_client.get(URL, {"date": "2026-06-02", "date_from": "2026-06-01"}),
                 400, "validation_error")
    assert_error(api_client.get(URL, {"date_from": "2026-05-01", "date_to": "2026-06-30"}),
                 400, "validation_error")
    assert_error(api_client.get(URL, {"date_from": "2026-06-03", "date_to": "2026-06-02"}),
                 400, "validation_error")
    assert_error(api_client.get(URL, {"colour": "red"}), 400, "validation_error")
    assert_error(api_client.get(URL, {"workstation": "00000000-0000-0000-0000-000000000000"}),
                 404, "not_found")


def test_a_supervisor_declares_from_the_queue_and_the_gap_leaves_it(
        api_client, make_user, benches, reason):
    first, second = benches
    login(api_client, make_user("q-sup2", "supervisor"))
    rows = api_client.get(URL, {"date": "2026-06-02", "workstation": str(first.id)}).json()
    (gap,) = rows["results"]
    start = datetime.fromisoformat(gap["start"].replace("Z", "+00:00"))
    middle = start + timedelta(hours=3)
    parts = [
        {"start": start.isoformat(), "end": middle.isoformat(), "reason": str(reason.id)},
        {"start": middle.isoformat(), "end": (middle + timedelta(hours=2)).isoformat(),
         "reason": str(reason.id)},
    ]
    done = api_client.post("/api/v1/production/idle-reason/",
                           {"workstation": str(first.id), "parts": parts}, format="json",
                           HTTP_IDEMPOTENCY_KEY="queue-declare-0001")
    assert done.status_code == 201, done.content
    after = api_client.get(URL, {"date": "2026-06-02", "workstation": str(first.id)}).json()
    (left,) = after["results"]
    assert left["declared_seconds"] == 5 * 3600
    assert left["unexplained_seconds"] == 3 * 3600
    assert len(left["declarations"]) == 2
    # Declaring the rest empties the queue for that workstation.
    rest = {"start": (middle + timedelta(hours=2)).isoformat(),
            "end": (start + timedelta(hours=8)).isoformat(), "reason": str(reason.id)}
    assert api_client.post("/api/v1/production/idle-reason/",
                           {"workstation": str(first.id), "parts": [rest]}, format="json",
                           HTTP_IDEMPOTENCY_KEY="queue-declare-0002").status_code == 201
    final = api_client.get(URL, {"date": "2026-06-02", "workstation": str(first.id)}).json()
    assert final["count"] == 0
    other = api_client.get(URL, {"date": "2026-06-02", "workstation": str(second.id)}).json()
    assert other["count"] == 1
