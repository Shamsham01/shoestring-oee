"""Station completion is local to a pull step, even while the order is flowing."""

from datetime import timedelta
from unittest.mock import patch

import pytest
from django.utils import timezone

from apps.jobs.models import JobState, JobStatus, ProductionSession, SessionState
from apps.quality.policy import GOOD_BY_DEFAULT, select_policy

from .test_cell_flow import _availability, _order, _pull, _quantity, _queue, line
from .test_production_api import login, post

# Pytest discovers the imported route fixture in this module.
__all__ = ["line"]


def _complete(client, step, *, final=None):
    body = {"session": step["session_id"]}
    if final is not None:
        body["final_quantity"] = {"method": "ADDITIONAL", "value": final}
    return post(client, "/api/v1/production/complete/", body)


@pytest.mark.django_db
def test_fully_processed_middle_steps_complete_without_closing_upstream(
        api_client, job, line, make_user):
    cell, stations = line
    select_policy(GOOD_BY_DEFAULT)
    user = make_user("pull-full-finish", "supervisor")
    login(api_client, user)
    order = _order(job, cell, user, "FLOW-FULL-FINISH", quantity=10)
    steps = []
    for station in stations[:4]:
        step = _pull(api_client, station, order)
        _quantity(api_client, step, 10)
        steps.append(step)

    # Close WS4 first, while its direct upstream (WS3) is still running.
    for step in reversed(steps[2:]):
        result = _complete(api_client, step)
        assert result.status_code == 201, result.content
        assert JobState.objects.get(job_id=step["job_id"]).status == JobStatus.COMPLETED
        assert ProductionSession.objects.get(pk=step["session_id"]).state == SessionState.ENDED
    assert ProductionSession.objects.filter(
        pk__in=[step["session_id"] for step in steps[:2]], state=SessionState.ACTIVE,
    ).count() == 2

    final = _pull(api_client, stations[4], order)
    _quantity(api_client, final, 10)
    result = _complete(api_client, final)
    assert result.status_code == 201, result.content
    assert JobState.objects.get(job_id=final["job_id"]).status == JobStatus.COMPLETED
    assert all(str(order.pk) not in {item["id"] for item in _queue(api_client, s)["items"]}
               for s in stations)


@pytest.mark.django_db
def test_partial_complete_stops_the_clock_and_same_step_pulls_the_rest_later(
        api_client, job, line, make_user):
    cell, (ws1, ws2, *_) = line
    select_policy(GOOD_BY_DEFAULT)
    user = make_user("pull-partial-finish", "supervisor")
    login(api_client, user)
    order = _order(job, cell, user, "FLOW-PARTIAL-FINISH", quantity=10)
    t0 = timezone.now()
    with patch("django.utils.timezone.now", return_value=t0):
        upstream = _pull(api_client, ws1, order)
    with patch("django.utils.timezone.now", return_value=t0 + timedelta(seconds=30)):
        _quantity(api_client, upstream, 4)
    with patch("django.utils.timezone.now", return_value=t0 + timedelta(minutes=1)):
        first = _pull(api_client, ws2, order)
    with patch("django.utils.timezone.now", return_value=t0 + timedelta(minutes=2)):
        _quantity(api_client, first, 4)
    with patch("django.utils.timezone.now", return_value=t0 + timedelta(minutes=3)):
        result = _complete(api_client, first)
    assert result.status_code == 201, result.content
    assert result.json()["events"][-1]["batch_complete"] is True
    first_session = ProductionSession.objects.get(pk=first["session_id"])
    assert first_session.state == SessionState.ENDED
    assert first_session.ended_at == t0 + timedelta(minutes=3)
    state = JobState.objects.get(job_id=first["job_id"])
    assert state.status == JobStatus.SUSPENDED
    assert state.current_session_id is None
    assert state.processed_total == 4
    assert _availability(_queue(api_client, ws2), order) == 0
    blocked = post(api_client, f"/api/v1/workstations/{ws2.pk}/pull/",
                   {"order_id": str(order.pk)})
    assert blocked.status_code == 409, blocked.content

    with patch("django.utils.timezone.now", return_value=t0 + timedelta(minutes=10)):
        _quantity(api_client, upstream, 6)
        assert _availability(_queue(api_client, ws2), order) == 6
        second = _pull(api_client, ws2, order)
    assert second["job_id"] == first["job_id"]
    assert second["session_id"] != first["session_id"]
    with patch("django.utils.timezone.now", return_value=t0 + timedelta(minutes=14)):
        _quantity(api_client, second, 6)
        result = _complete(api_client, second)
    assert result.status_code == 201, result.content

    state.refresh_from_db()
    assert state.status == JobStatus.COMPLETED
    assert state.processed_total == 10
    sessions = ProductionSession.objects.filter(job_id=first["job_id"]).order_by("started_at")
    assert sessions.count() == 2
    assert sum((s.ended_at - s.started_at).total_seconds() for s in sessions) == 360


@pytest.mark.django_db
def test_complete_with_final_quantity_respects_wip_and_closes_short_when_supply_ends(
        api_client, job, line, make_user):
    cell, (ws1, ws2, *_) = line
    select_policy(GOOD_BY_DEFAULT)
    user = make_user("pull-short-supply", "supervisor")
    login(api_client, user)
    order = _order(job, cell, user, "FLOW-SHORT-SUPPLY", quantity=10)
    upstream = _pull(api_client, ws1, order)
    _quantity(api_client, upstream, 4)
    response = post(api_client, "/api/v1/production/complete/", {
        "session": upstream["session_id"], "short_close_reason": "Supply ended at four",
    })
    assert response.status_code == 201, response.content

    downstream = _pull(api_client, ws2, order)
    over_wip = _complete(api_client, downstream, final=5)
    assert over_wip.status_code == 409, over_wip.content
    assert over_wip.json()["error"]["code"] == "wip_limit"
    assert JobState.objects.get(job_id=downstream["job_id"]).processed_total == 0

    response = _complete(api_client, downstream, final=4)
    assert response.status_code == 201, response.content
    job_state = JobState.objects.get(job_id=downstream["job_id"])
    assert (job_state.status, job_state.processed_total, job_state.short_closed) == (
        JobStatus.COMPLETED, 4, True)
    assert "4 units released" in job_state.short_close_reason


@pytest.mark.django_db
def test_downstream_can_close_a_session_without_recording_output(
        api_client, job, line, make_user):
    cell, (ws1, ws2, *_) = line
    select_policy(GOOD_BY_DEFAULT)
    user = make_user("pull-zero-batch", "operator")
    login(api_client, user)
    order = _order(job, cell, user, "FLOW-ZERO-BATCH", quantity=10)
    upstream = _pull(api_client, ws1, order)
    _quantity(api_client, upstream, 3)
    downstream = _pull(api_client, ws2, order)

    response = _complete(api_client, downstream)
    assert response.status_code == 201, response.content
    assert [event["event_type"] for event in response.json()["events"]] == ["SESSION_SUSPENDED"]
    assert response.json()["events"][0]["batch_complete"] is True
    assert _availability(_queue(api_client, ws2), order) == 3
    assert JobState.objects.get(job_id=downstream["job_id"]).processed_total == 0
