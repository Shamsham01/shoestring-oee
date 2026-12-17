"""Integration tests for pull-flow against the production and quality APIs."""

import hashlib
import uuid

import pytest

from apps.jobs.models import JobState, ProductionJob, ProductionSession
from apps.masterdata.models import Product, ProductionCell, ReasonCode, Station
from apps.orders.models import ProductionOrder
from apps.quality.policy import GOOD_BY_DEFAULT, select_policy

from .test_production_api import login, post


@pytest.fixture
def line(job):
    cell = ProductionCell.objects.create(
        site=job.site, area=job.cell, code="PULL", name="Pull line", flow_mode="pull_cell")
    stations = [
        Station.objects.create(
            site=job.site, cell=job.cell, production_cell=cell, step_sequence=index,
            code=f"WS{index}", name=f"Workstation {index}", is_output_station=index == 5)
        for index in range(1, 6)
    ]
    return cell, stations


def _order(job, cell, user, number, *, product=None, quantity=5):
    return ProductionOrder.objects.create(
        site=job.site, production_cell=cell, flow_operation=job.operation,
        order_number=number, product=product or job.product, planned_quantity=quantity,
        current_planned_quantity=quantity, source="MANUAL", created_by=user)


def _queue(client, station):
    response = client.get(f"/api/v1/workstations/{station.pk}/pull-queue/")
    assert response.status_code == 200, response.content
    return response.json()


def _pull(client, station, order, key=None):
    response = post(client, f"/api/v1/workstations/{station.pk}/pull/",
                    {"order_id": str(order.pk)}, key)
    assert response.status_code in (200, 201), response.content
    body = response.json()
    step = ProductionJob.objects.get(pk=body["job_id"])
    assert (step.order_id, step.station_id, step.step_sequence) == (
        order.pk, station.pk, station.step_sequence)
    return body


def _quantity(client, step, count, status=201):
    response = post(client, "/api/v1/production/quantity/", {
        "session": step["session_id"], "method": "ADDITIONAL", "value": count,
        "confirm_over_production": True,
    })
    assert response.status_code == status, response.content


def _scrap(client, station, step, reason, *, status):
    response = post(client, "/api/v1/quality/scrap/", {
        "workstation": str(station.pk), "job": step["job_id"],
        "quantity": 1, "reason": str(reason.pk),
    })
    assert response.status_code == status, response.content


def _availability(body, order):
    return {item["id"]: item["available_quantity"] for item in body["items"]}.get(
        str(order.pk), 0)


@pytest.mark.django_db
def test_five_step_line_pipelines_orders_and_releases_only_good_units(
        api_client, job, line, make_user):
    operator = make_user("flow-operator", "operator")
    lead = make_user("flow-lead", "supervisor")
    cell, stations = line
    ws1, ws2, ws3, ws4, ws5 = stations
    select_policy(GOOD_BY_DEFAULT)
    item_a = _order(job, cell, lead, "FLOW-A")
    other = Product.objects.create(site=job.site, code="B", name="Item B")
    item_b = _order(job, cell, lead, "FLOW-B", product=other, quantity=10)
    scrap = ReasonCode.objects.create(
        site=job.site, code="FLOW-SCRAP", name="Damaged", kind=ReasonCode.Kind.SCRAP,
        operator_selectable=True, applies_to=["FIRST_PASS_SCRAP"],
    )
    login(api_client, operator)
    assert _availability(_queue(api_client, ws1), item_a) == 5
    assert _availability(_queue(api_client, ws2), item_a) == 0
    blocked = post(api_client, f"/api/v1/workstations/{ws2.pk}/pull/",
                   {"order_id": str(item_a.pk)})
    assert blocked.status_code == 409, blocked.content

    retry_key = uuid.uuid4().hex
    s1 = _pull(api_client, ws1, item_a, retry_key)
    again = _pull(api_client, ws1, item_a, retry_key)
    assert (again["job_id"], again["session_id"]) == (s1["job_id"], s1["session_id"])
    _quantity(api_client, s1, 2)
    assert _availability(_queue(api_client, ws2), item_a) == 2
    s2 = _pull(api_client, ws2, item_a)
    _quantity(api_client, s2, 3, status=409)
    overcomplete = post(api_client, "/api/v1/production/complete/", {
        "session": s2["session_id"], "final_quantity": {"method": "ADDITIONAL", "value": 3},
        "short_close_reason": "test guard", "confirm_over_production": True,
    })
    assert overcomplete.status_code == 409, overcomplete.content
    assert JobState.objects.get(job_id=s2["job_id"]).processed_total == 0

    _quantity(api_client, s2, 2)
    assert _availability(_queue(api_client, ws2), item_a) == 0
    # WS2 already consumed both units released by WS1; a late loss cannot retract them.
    _scrap(api_client, ws1, s1, scrap, status=409)
    _scrap(api_client, ws2, s2, scrap, status=201)
    assert _availability(_queue(api_client, ws3), item_a) == 1
    response = api_client.get(f"/api/v1/cells/{cell.pk}/wip/")
    assert response.status_code == 200, response.content
    links = _queue(api_client, ws3)["links"]
    assert [link["available_quantity"] for link in links] == [0, 1, 0, 0]
    s3 = _pull(api_client, ws3, item_a)
    _quantity(api_client, s3, 1)
    s4 = _pull(api_client, ws4, item_a)
    _quantity(api_client, s4, 1)
    s5 = _pull(api_client, ws5, item_a)
    _quantity(api_client, s5, 1)
    for step in (s1, s2, s3, s4, s5):
        _quantity(api_client, step, 3)

    completed = post(api_client, "/api/v1/production/complete/", {"session": s1["session_id"]})
    assert completed.status_code == 201, completed.content
    second = _pull(api_client, ws1, item_b)
    _quantity(api_client, second, 1)
    assert ProductionSession.objects.filter(
        pk__in=[s5["session_id"], second["session_id"]], state="ACTIVE").count() == 2
    assert ProductionJob.objects.filter(order=item_a).count() == 5
    assert JobState.objects.get(job_id=s5["job_id"]).processed_total == 4

    login(api_client, lead)
    report = api_client.get("/api/v1/dashboards/overview/", {"period": "today"})
    assert report.status_code == 200, report.content
    data = report.json()
    assert data["site"]["counts"]["processed"] == 4
    assert data["site"]["counts"]["good"] == 4
    assert data["site"]["counts"]["scrap"] == 1
    assert len(data["cells"]) == 1
    assert data["cells"][0]["finished_output"] == 4
    assert data["cells"][0]["counts"]["scrap"] == 1
    assert data["cells"][0]["station_ids"] == [str(station.pk) for station in stations]
    report = api_client.get("/api/v1/dashboards/home/", {"period": "today"})
    assert report.status_code == 200, report.content
    area_node = report.json()["hierarchy"]["children"][0]["children"][0]
    cell_node = area_node["children"][0]
    assert cell_node["kind"] == "cell"
    assert cell_node["finished_output"]["output"] == 4
    assert [row["id"] for row in cell_node["children"]] == [str(station.pk) for station in stations]



@pytest.mark.django_db
def test_schedule_roles_and_standalone_workstation(api_client, job, line, make_user):
    cell, stations = line
    standalone = Station.objects.create(site=job.site, cell=job.cell, code="OLD", name="Legacy")
    schedule = f"/api/v1/cells/{cell.pk}/schedule/"
    scan = {
        "scan": job.product.code, "planned_quantity": 4, "operation_id": str(job.operation_id),
    }
    login(api_client, make_user("flow-op", "operator"))
    response = post(api_client, f"{schedule}scan/", scan)
    assert response.status_code == 403, response.content
    response = api_client.get(f"/api/v1/workstations/{standalone.pk}/pull-queue/")
    assert response.status_code == 404, response.content
    assert api_client.get(f"/api/v1/stations/{standalone.pk}/").status_code == 200

    login(api_client, make_user("flow-supervisor", "supervisor"))
    response = post(api_client, f"{schedule}scan/", scan)
    assert response.status_code in (200, 201), response.content
    order = ProductionOrder.objects.get(production_cell=cell)
    assert order.current_planned_quantity == 4
    assert _availability(_queue(api_client, stations[0]), order) == 4
    assert api_client.get(schedule).status_code == 200


@pytest.mark.django_db
def test_explicit_quality_requires_acceptance_before_downstream_pull(
        api_client, job, line, make_user):
    from apps.quality.policy import EXPLICIT

    select_policy(EXPLICIT)
    user = make_user("flow-quality", "supervisor")
    cell, stations = line
    ws1, ws2, *_ = stations
    order = _order(job, cell, user, "FLOW-EXPLICIT")
    login(api_client, user)
    upstream = _pull(api_client, ws1, order)
    _quantity(api_client, upstream, 2)
    assert _availability(_queue(api_client, ws2), order) == 0
    accepted = post(api_client, "/api/v1/quality/first-pass-accepted/", {
        "job": upstream["job_id"], "workstation": str(ws1.pk), "quantity": 1,
    })
    assert accepted.status_code == 201, accepted.content
    assert _availability(_queue(api_client, ws2), order) == 1
    downstream = _pull(api_client, ws2, order)
    _quantity(api_client, downstream, 2, status=409)
    _quantity(api_client, downstream, 1)


@pytest.mark.django_db
def test_floater_can_reopen_suspended_step_to_close_when_upstream_finishes(
        api_client, job, line, make_user):
    from apps.jobs.actor import Actor
    from apps.jobs.services import suspend_job

    cell, (ws1, ws2, *_remaining) = line
    select_policy(GOOD_BY_DEFAULT)
    user = make_user("flow-close", "supervisor")
    order = _order(job, cell, user, "FLOW-CLOSE", quantity=1)
    login(api_client, user)
    upstream = _pull(api_client, ws1, order)
    _quantity(api_client, upstream, 1)
    downstream = _pull(api_client, ws2, order)
    _quantity(api_client, downstream, 1)
    suspend_job(actor=Actor(user), idempotency_key=uuid.uuid4().hex,
                session_id=downstream["session_id"], reason_text="Rotating to another step")
    item, = _queue(api_client, ws2)["items"]
    assert item["can_reopen_to_close"] is False

    result = post(api_client, "/api/v1/production/complete/", {"session": upstream["session_id"]})
    assert result.status_code == 201, result.content
    item, = _queue(api_client, ws2)["items"]
    assert item["available_quantity"] == 0
    assert item["can_reopen_to_close"] is True
    reopened = _pull(api_client, ws2, order)
    assert reopened["job_id"] == downstream["job_id"]
    assert reopened["session_id"] != downstream["session_id"]
    result = post(api_client, "/api/v1/production/complete/", {"session": reopened["session_id"]})
    assert result.status_code == 201, result.content


@pytest.mark.django_db
def test_site_setup_creates_a_cell_and_assigns_a_workstation(api_client, job, make_user):
    login(api_client, make_user("cell-setup-admin", "administrator"))
    response = post(api_client, "/api/v1/cells/", {
        "site": str(job.site_id), "area": str(job.cell_id), "code": "PACK",
        "name": "Packing cell", "flow_mode": "pull_cell",
    })
    assert response.status_code == 201, response.content
    cell_id = response.json()["id"]
    location = {
        "site": str(job.site_id), "area": str(job.cell_id),
        "code": "OUT", "name": "Packing exit",
    }
    response = post(api_client, "/api/v1/organisation/workstations/", location)
    assert response.status_code == 201, response.content
    station = response.json()
    assert station["production_cell"] is None
    invalid = api_client.patch(f"/api/v1/organisation/workstations/{station['id']}/", {
        "production_cell": cell_id, "step_sequence": 1, "area": None,
    }, format="json")
    assert invalid.status_code == 400, invalid.content
    changed = api_client.patch(f"/api/v1/organisation/workstations/{station['id']}/", {
        "production_cell": cell_id, "step_sequence": 1, "is_output_station": True,
    }, format="json")
    assert changed.status_code == 200, changed.content
    detail = api_client.get(f"/api/v1/stations/{station['id']}/").json()
    assert detail["production_cell"]["name"] == "Packing cell"
    assert detail["step_sequence"] == 1
    assert detail["is_output_station"] is True
    assert str(detail["area"]) == str(job.cell_id)
    assert ProductionCell._meta.verbose_name_plural == "production cells"
    assert Station._meta.verbose_name_plural == "workstations"


@pytest.mark.django_db
def test_generated_cell_schedule_references_are_readable_and_idempotent(
        api_client, job, line, make_user):
    from apps.jobs.actor import Actor
    from apps.orders.services import create_order

    cell, stations = line
    lead = make_user("readable-orders", "supervisor")
    login(api_client, lead)
    url = f"/api/v1/cells/{cell.pk}/schedule/"
    scan = {"scan": job.product.code, "planned_quantity": 4,
            "operation_id": str(job.operation_id)}

    reserved = post(api_client, f"{url}scan/", {**scan, "order_number": "PULL-001"})
    assert reserved.status_code == 201, reserved.content
    assert reserved.json()["order_number"] == "PULL-001"

    key = uuid.uuid4().hex
    first = post(api_client, f"{url}scan/", scan, key)
    assert first.status_code == 201, first.content
    assert first.json()["order_number"] == "PULL-002"
    replay = post(api_client, f"{url}scan/", scan, key)
    assert replay.status_code == 200, replay.content
    assert replay.json()["id"] == first.json()["id"]
    conflict = post(api_client, f"{url}scan/", {**scan, "planned_quantity": 5}, key)
    assert conflict.status_code == 409, conflict.content
    changed_mode = post(api_client, f"{url}scan/", {**scan, "order_number": "PULL-002"}, key)
    assert changed_mode.status_code == 409, changed_mode.content

    second = post(api_client, url, {
        "product_id": str(job.product_id), "planned_quantity": 4,
        "operation_id": str(job.operation_id),
    })
    assert second.status_code == 201, second.content
    assert second.json()["order_number"] == "PULL-003"

    old_key = uuid.uuid4().hex
    old_ref = f"CELL-{hashlib.sha256(old_key.encode()).hexdigest()[:20]}"
    legacy = create_order(
        actor=Actor(lead), idempotency_key=old_key, product_id=job.product_id,
        order_number=old_ref, planned_quantity=4, production_cell=cell,
        flow_operation=job.operation).order
    legacy_replay = post(api_client, f"{url}scan/", scan, old_key)
    assert legacy_replay.status_code == 200, legacy_replay.content
    assert legacy_replay.json()["id"] == str(legacy.pk)
    assert legacy_replay.json()["order_number"] == old_ref
    legacy_conflict = post(api_client, f"{url}scan/", {**scan, "planned_quantity": 5}, old_key)
    assert legacy_conflict.status_code == 409, legacy_conflict.content
    assert ProductionOrder.objects.filter(production_cell=cell).count() == 4
    assert _queue(api_client, stations[0])["items"][0]["step_sequence"] == 1


@pytest.mark.django_db
def test_pulled_job_uses_item_and_step_with_collision_suffix(api_client, job, line, make_user):
    select_policy(GOOD_BY_DEFAULT)
    operator = make_user("readable-jobs", "operator")
    cell, (ws1, ws2, *_more) = line
    item_code = "000.0000.00A"
    product = Product.objects.create(site=job.site, code=item_code, name="American Mains Lead")
    first = _order(job, cell, operator, "ORDER-A", product=product, quantity=1)
    second = _order(job, cell, operator, "ORDER-B", product=product, quantity=1)
    login(api_client, operator)

    key = uuid.uuid4().hex
    started = _pull(api_client, ws1, first, key)
    assert _pull(api_client, ws1, first, key) == started
    first_job = ProductionJob.objects.get(pk=started["job_id"])
    assert first_job.job_number == f"{item_code}-WS1"
    detail = api_client.get(f"/api/v1/jobs/{first_job.id}/").json()
    assert (detail["product_code"], detail["order_number"], detail["step_sequence"]) == (
        item_code, "ORDER-A", 1)
    coverage = api_client.get("/api/v1/participation/coverage/", {"workstation": str(ws1.pk)})
    assert coverage.status_code == 200, coverage.content
    assert coverage.json()["unattended"] is True
    assert coverage.json()["job"] == {
        "id": str(first_job.id), "job_number": f"{item_code}-WS1", "status": "IN_PROGRESS",
        "product_code": item_code, "product_name": "American Mains Lead",
        "order_number": "ORDER-A", "step_sequence": 1,
    }
    _quantity(api_client, started, 1)
    completed = post(api_client, "/api/v1/production/complete/", {"session": started["session_id"]})
    assert completed.status_code == 201, completed.content
    downstream = _pull(api_client, ws2, first)
    downstream_job = ProductionJob.objects.get(pk=downstream["job_id"])
    assert downstream_job.job_number == f"{item_code}-WS2"
    queue_item, = _queue(api_client, ws2)["items"]
    assert (queue_item["job_number"], queue_item["step_sequence"]) == (
        f"{item_code}-WS2", 2)

    next_job = ProductionJob.objects.get(pk=_pull(api_client, ws1, second)["job_id"])
    assert next_job.job_number == f"{item_code}-WS1-2"


@pytest.mark.django_db
@pytest.mark.parametrize("at_completion", [False, True])
def test_entry_replaces_scrap_without_increasing_plan_or_inventing_wip(
        api_client, job, line, make_user, at_completion):
    select_policy(GOOD_BY_DEFAULT)
    cell, (ws1, ws2, *_remaining) = line
    operator = make_user("replace-scrap", "operator")
    order = _order(job, cell, operator, "FLOW-REPLACE", quantity=15)
    reason = ReasonCode.objects.create(
        site=job.site, code="REJECT", name="Scrapped part", kind=ReasonCode.Kind.SCRAP,
        operator_selectable=True, applies_to=["FIRST_PASS_SCRAP"],
    )
    login(api_client, operator)
    entry = _pull(api_client, ws1, order)
    _quantity(api_client, entry, 15)
    _quantity(api_client, entry, 1, status=409)
    _scrap(api_client, ws1, entry, reason, status=201)

    assert _availability(_queue(api_client, ws1), order) == 1
    assert _availability(_queue(api_client, ws2), order) == 14
    downstream = _pull(api_client, ws2, order)
    _quantity(api_client, downstream, 15, status=409)
    _quantity(api_client, downstream, 14)
    assert _availability(_queue(api_client, ws2), order) == 0
    _quantity(api_client, entry, 2, status=409)
    if at_completion:
        result = post(api_client, "/api/v1/production/complete/", {
            "session": entry["session_id"],
            "final_quantity": {"method": "ADDITIONAL", "value": 1},
            "confirm_over_production": True,
        })
        assert result.status_code == 201, result.content
    else:
        _quantity(api_client, entry, 1)
        _quantity(api_client, entry, 1, status=409)
    assert _availability(_queue(api_client, ws1), order) == 0
    assert _availability(_queue(api_client, ws2), order) == 1
    _quantity(api_client, downstream, 1)
    assert _availability(_queue(api_client, ws2), order) == 0
    assert JobState.objects.get(job_id=entry["job_id"]).processed_total == 16
    order.refresh_from_db()
    assert order.current_planned_quantity == 15


@pytest.mark.django_db
@pytest.mark.parametrize(("scrap_step", "initial_steps"), [(1, 2), (1, 5), (5, 5)])
def test_closed_short_order_can_make_up_one_piece_on_same_order(
        api_client, job, line, make_user, scrap_step, initial_steps):
    from apps.events.models import ProductionEvent
    from apps.orders.quantities import quantity_summary

    select_policy(GOOD_BY_DEFAULT)
    cell, stations = line
    operator = make_user("make-up-operator", "operator")
    order = _order(job, cell, operator, "MAKE-UP", quantity=15)
    reason = ReasonCode.objects.create(
        site=job.site, code="REJECT", name="Scrapped part", kind=ReasonCode.Kind.SCRAP,
        operator_selectable=True, applies_to=["FIRST_PASS_SCRAP"],
    )
    login(api_client, operator)
    sessions = []
    for number, station in enumerate(stations[:initial_steps], 1):
        step = _pull(api_client, station, order)
        sessions.append(step)
        _quantity(api_client, step, 14 if scrap_step == 1 and number > 1 else 15)
        if number == scrap_step:
            _scrap(api_client, station, step, reason, status=201)
        closed = post(api_client, "/api/v1/production/complete/", {"session": step["session_id"]})
        assert closed.status_code == 201, closed.content

    assert quantity_summary(order)["outstanding"] == (1 if initial_steps == 5 else 15)
    entry = stations[0]
    assert _availability(_queue(api_client, entry), order) == 1
    assert _queue(api_client, entry)["items"][0]["can_make_up"] is True
    assert _availability(_queue(api_client, stations[1]), order) == 0
    early = post(api_client, f"/api/v1/workstations/{stations[1].pk}/pull/",
                 {"order_id": str(order.pk)})
    assert early.status_code == 409 and early.json()["error"]["code"] == "no_wip"
    direct = post(api_client, "/api/v1/production/start/", {
        "job": sessions[0]["job_id"], "station": str(entry.pk),
    })
    assert direct.status_code == 409 and direct.json()["error"]["code"] == "job_completed"

    initial_runs = zip(stations[:initial_steps], sessions, strict=True)
    for number, (station, initial) in enumerate(initial_runs, 1):
        item, = _queue(api_client, station)["items"]
        assert item["available_quantity"] == 1 and item["can_make_up"] is True
        historical = ProductionSession.objects.get(pk=initial["session_id"])
        retry_key = uuid.uuid4().hex
        makeup = _pull(api_client, station, order, retry_key)
        assert makeup["job_id"] == initial["job_id"]
        assert makeup["session_id"] != str(historical.id)
        assert _pull(api_client, station, order, retry_key) == makeup
        start_event = ProductionEvent.objects.get(
            session_id=makeup["session_id"], event_type="JOB_STARTED")
        assert start_event.payload["make_up"] is True
        historical.refresh_from_db()
        assert historical.state == "ENDED" and historical.end_reason == "COMPLETED"
        assert historical.ended_at <= start_event.occurred_at
        _quantity(api_client, makeup, 2, status=409)
        _quantity(api_client, makeup, 1)
        closed = post(api_client, "/api/v1/production/complete/", {
            "session": makeup["session_id"],
        })
        assert closed.status_code == 201, (number, closed.content)

    for station in stations[initial_steps:]:
        assert _availability(_queue(api_client, station), order) == 15
        remaining_step = _pull(api_client, station, order)
        _quantity(api_client, remaining_step, 15)
        closed = post(api_client, "/api/v1/production/complete/", {
            "session": remaining_step["session_id"],
        })
        assert closed.status_code == 201, closed.content

    summary = quantity_summary(order)
    assert (summary["current_ordered"], summary["final_accepted"], summary["outstanding"]) == (
        15, 15, 0)
    assert summary["scrap"] == 1
    assert ProductionJob.objects.filter(order=order).count() == 5
    assert _queue(api_client, entry)["items"] == []
    blocked = post(api_client, f"/api/v1/workstations/{entry.pk}/pull/",
                   {"order_id": str(order.pk)})
    assert blocked.status_code == 409 and blocked.json()["error"]["code"] == "order_fulfilled"
