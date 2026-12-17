"""Supervisor planning endpoints and the public-to-Andon operational read shape."""

from datetime import UTC, date, datetime, time

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from apps.calendar.models import CalendarAssignment, Shift
from apps.manning.models import ManningAssignment, ManningPlan
from apps.masterdata.models import AssemblyCell, Department, ProductionCell, Station
from apps.participation.models import ParticipationInterval

M = "/api/v1/manning/"
DAY = date(2026, 7, 13)
NEXT = date(2026, 7, 14)


@pytest.fixture
def setup_board(site, make_user):
    site.time_zone = "Europe/London"
    site.save(update_fields=["time_zone"])
    department = Department.objects.create(site=site, code="A", name="Assembly")
    cell = AssemblyCell.objects.create(site=site, code="A1", name="Line 1", department=department)
    first = Station.objects.create(site=site, code="A", name="Workbench A", cell=cell)
    second = Station.objects.create(site=site, code="B", name="Workbench B", cell=cell)
    third = Station.objects.create(site=site, code="C", name="Workbench C")
    operator = make_user("op1", "operator")
    deputy = make_user("op2", "operator")
    supervisor = make_user("manning-supervisor", "supervisor")
    administrator = make_user("manning-admin", "administrator")
    reporter = make_user("manning-reporter", "reporting")
    shift = Shift.objects.create(
        site=site, name="Day shift", effective_from=DAY, local_start=time(6), local_end=time(14),
        working_days=[1, 2, 3, 4, 5, 6, 7],
    )
    return site, department, cell, first, second, third, operator, deputy, (
        supervisor, administrator, reporter), shift


def _post(client, path, body, expected=201):
    response = client.post(M + path, body, format="json")
    assert response.status_code == expected, response.content
    return response.json()


def _block(plan, station, operator, start="06:00", end="10:00", note="Lead"):
    return {
        "plan": plan, "workstation": str(station.pk), "operator": operator.pk,
        "start_time": start, "end_time": end, "note": note,
    }


@pytest.mark.django_db
def test_manning_permissions(api_client, setup_board):
    _, _, _, station, _, _, operator, _, (supervisor, administrator, reporter), shift = setup_board
    assert api_client.get(M + "live/").status_code == 401
    api_client.force_login(operator)
    assert api_client.get(M + "live/").status_code == 200
    for route in ("options/", "plans/", "assignments/"):
        assert api_client.get(M + route).status_code == 403
    for route in ("plans/", "plans/copy/", "assignments/"):
        assert api_client.post(M + route, {}, format="json").status_code == 403
    api_client.force_login(reporter)
    assert api_client.get(M + "live/").status_code == 403
    assert api_client.get(M + "assignments/").status_code == 403
    api_client.force_login(supervisor)
    options = api_client.get(M + "options/", {"date": DAY.isoformat()}).json()
    assert {r["id"] for r in options["operators"]} >= {operator.pk}
    assert supervisor.pk not in {r["id"] for r in options["operators"]}
    plan = _post(api_client, "plans/", {"date": DAY.isoformat(), "shift": str(shift.pk)})
    block = _post(api_client, "assignments/", _block(plan["id"], station, operator))
    api_client.force_login(operator)
    assert api_client.get(M + f"assignments/{block['id']}/").status_code == 403
    assert api_client.patch(M + f"assignments/{block['id']}/", {}, format="json").status_code == 403
    assert api_client.delete(M + f"assignments/{block['id']}/").status_code == 403
    assert api_client.post(M + f"assignments/{block['id']}/split/", {}).status_code == 403
    assert api_client.delete(M + f"plans/{plan['id']}/").status_code == 403
    api_client.force_login(administrator)
    result = api_client.patch(
        M + f"assignments/{block['id']}/", {"note": "Relief"}, format="json")
    assert result.status_code == 200
    assert result.json()["note"] == "Relief"
    assert api_client.delete(M + f"plans/{plan['id']}/").status_code == 204
    assert not ManningAssignment.objects.exists()


@pytest.mark.django_db
def test_workstation_rotation_and_multiple_operators(api_client, setup_board, monkeypatch):
    _, dept, area, first, second, third, op, deputy, (manager, _, _), shift = setup_board
    api_client.force_login(manager)
    plan = _post(api_client, "plans/", {"date": DAY.isoformat(), "shift": str(shift.pk)})["id"]
    _post(api_client, "assignments/", _block(plan, first, op))
    _post(api_client, "assignments/", _block(plan, first, deputy))
    _post(api_client, "assignments/", _block(plan, second, op, "10:00", "14:00"))
    bad = _post(api_client, "assignments/", _block(plan, third, op, "09:00", "11:00"), 409)
    assert bad["error"]["code"] == "manning_overlap"
    assert "Workbench A" in bad["error"]["message"]
    invalid = _post(api_client, "assignments/", _block(plan, third, op, "07:00", "06:00"), 400)
    assert invalid["error"]["code"] == "validation_error"
    other = _post(api_client, "plans/", {"date": DAY.isoformat()})
    assert _post(
        api_client, "assignments/", _block(other["id"], third, op, "07:00", "09:00"), 409,
    )["error"]["code"] == "manning_overlap"
    filtered = api_client.get(M + "assignments/", {
        "date": DAY.isoformat(), "shift": str(shift.pk), "department": dept.pk,
        "area": area.pk, "workstation": first.pk,
    }).json()
    assert len(filtered) == 2
    assert all(row["starts_at"] == "2026-07-13T05:00:00+00:00" for row in filtered)
    assert not ParticipationInterval.objects.exists()

    monkeypatch.setattr(
        "apps.manning.services.timezone.now", lambda: datetime(2026, 7, 13, 8, 30, tzinfo=UTC))
    api_client.force_login(op)
    result = api_client.get(M + "live/", {"department": dept.pk}).json()
    assert result["shift"]["name"] == shift.name
    assert result["scope_label"] == dept.name
    assert result["site"]["time_zone"] == "Europe/London"
    assert [row["workstation"]["code"] for row in result["stations"]] == ["A", "B"]
    assert len(result["stations"][0]["active"]) == 2
    assert not result["stations"][1]["active"]
    assert result["stations"][1]["timeline"][0]["operator"]["id"] == op.pk
    assert result["moves"] == [{
        "at": "2026-07-13T09:00:00+00:00", "operator": {"id": op.pk, "name": "op1"},
        "from": {"id": str(first.pk), "name": first.name, "code": first.code},
        "to": {"id": str(second.pk), "name": second.name, "code": second.code},
    }]
    scoped = api_client.get(M + "live/", {"workstation": first.pk}).json()
    assert [row["workstation"]["id"] for row in scoped["stations"]] == [str(first.pk)]
    assert scoped["moves"] == result["moves"]  # A handover leaving this station is relevant.
    assert not api_client.get(M + "live/", {"workstation": third.pk}).json()["moves"]
    assert all(word not in str(result).lower() for word in ("cost", "margin", "price"))

    monkeypatch.setattr(
        "apps.manning.services.timezone.now", lambda: datetime(2026, 7, 13, 9, tzinfo=UTC))
    at_move = api_client.get(M + "live/", {"department": dept.pk}).json()
    assert not at_move["stations"][0]["active"]
    assert at_move["stations"][1]["active"][0]["operator"]["id"] == op.pk


@pytest.mark.django_db
def test_copy_split_edit_and_delete(api_client, setup_board):
    _, _, _, first, second, _, op, _, (manager, _, _), shift = setup_board
    api_client.force_login(manager)
    ref = {"date": DAY.isoformat(), "shift": str(shift.pk)}
    plan = _post(api_client, "plans/", ref)["id"]
    block = _post(api_client, "assignments/", _block(plan, first, op, "06:00", "14:00"))
    split = _post(api_client, f"assignments/{block['id']}/split/", {
        "start_time": "10:00", "workstation": str(second.pk),
    })
    assert split["start_time"] == "10:00:00"
    assert split["end_time"] == "14:00:00"
    assert split["operator"]["id"] == op.pk
    assert split["workstation"]["id"] == str(second.pk)
    original = api_client.get(M + f"assignments/{block['id']}/").json()
    assert original["end_time"] == "10:00:00"
    ref["date"] = NEXT.isoformat()
    copied = _post(api_client, "plans/copy/", ref)
    rows = api_client.get(M + "assignments/", {"plan": copied["id"]}).json()
    assert {(r["start_time"], r["end_time"]) for r in rows} == {
        ("06:00:00", "10:00:00"), ("10:00:00", "14:00:00"),
    }
    assert all(r["starts_at"].startswith(NEXT.isoformat()) and r["note"] == "Lead" for r in rows)
    _post(api_client, "plans/copy/", ref, 409)
    edited = api_client.patch(
        M + f"plans/{copied['id']}/", {"date": "2026-07-15"}, format="json")
    assert edited.status_code == 200, edited.content
    assert api_client.get(M + f"assignments/{rows[0]['id']}/").json()["starts_at"].startswith(
        "2026-07-15")
    assert api_client.delete(M + f"assignments/{split['id']}/").status_code == 204
    assert api_client.get(M + f"assignments/{split['id']}/").status_code == 404


@pytest.mark.django_db
def test_copy_conflict_rolls_back_everything(api_client, setup_board):
    _, _, _, first, second, _, op, _, (manager, _, _), shift = setup_board
    api_client.force_login(manager)
    source = _post(api_client, "plans/", {"date": DAY.isoformat(), "shift": str(shift.pk)})
    _post(api_client, "assignments/", _block(source["id"], first, op))
    target_unlinked = _post(api_client, "plans/", {"date": NEXT.isoformat()})
    _post(api_client, "assignments/", _block(target_unlinked["id"], second, op))
    result = _post(
        api_client, "plans/copy/", {"date": NEXT.isoformat(), "shift": str(shift.pk)}, 409)
    assert result["error"]["code"] == "manning_overlap"
    assert not ManningPlan.objects.filter(date=NEXT, shift=shift).exists()
    assert ManningAssignment.objects.count() == 2


@pytest.mark.django_db
def test_overnight_calendar_and_department_placement(api_client, setup_board, monkeypatch):
    site, dept, _, first, second, outside, op, _, (manager, _, _), _ = setup_board
    night = Shift.objects.create(
        site=site, name="Night", effective_from=DAY, working_days=[1, 2, 3, 4, 5, 6, 7],
        local_start=time(22), local_end=time(6),
    )
    CalendarAssignment.objects.create(
        site=site, department=dept, shift=night, name="Assembly nights", effective_from=DAY)
    api_client.force_login(manager)
    plan = _post(api_client, "plans/", {"date": DAY.isoformat(), "shift": str(night.pk)})["id"]
    _post(api_client, "assignments/", _block(plan, outside, op, "22:00", "06:00"), 400)
    result = _post(api_client, "assignments/", _block(plan, first, op, "22:00", "02:00"))
    assert result["starts_at"] == "2026-07-13T21:00:00+00:00"
    assert result["ends_at"] == "2026-07-14T01:00:00+00:00"
    _post(api_client, "assignments/", _block(plan, second, op, "02:00", "06:00"))
    tomorrow = _post(api_client, "plans/", {"date": NEXT.isoformat()})
    _post(api_client, "assignments/", _block(tomorrow["id"], outside, op, "03:00", "04:00"), 409)
    monkeypatch.setattr(
        "apps.manning.services.timezone.now", lambda: datetime(2026, 7, 14, 0, tzinfo=UTC))
    response = api_client.get(M + "live/").json()
    assert response["date"] == DAY.isoformat()
    assert response["shift"]["name"] == "Night"
    assert response["stations"][0]["active"][0]["id"] == result["id"]
    assert response["moves"][0]["at"] == "2026-07-14T01:00:00+00:00"


@pytest.mark.django_db
def test_model_rejects_end_before_start_and_duplicate_plan(setup_board):
    site, _, _, first, _, _, op, _, _, _ = setup_board
    plan = ManningPlan.objects.create(site=site, date=DAY)
    assert plan.to_instant(time(0), is_end=True) > plan.to_instant(time(23))
    invalid = ManningAssignment(
        plan=plan, workstation=first, operator=op,
        starts_at=plan.to_instant(time(10)), ends_at=plan.to_instant(time(9)),
    )
    with pytest.raises(ValidationError, match="End must be after start"):
        invalid.full_clean()
    with pytest.raises(IntegrityError), transaction.atomic():
        ManningPlan.objects.create(site=site, date=DAY)
    dst = ManningPlan(site=site, date=date(2026, 3, 29))
    with pytest.raises(ValidationError, match="skipped"):
        dst.to_instant(time(1, 30))


@pytest.mark.django_db
def test_copy_earlier_shift_same_day_shifts_clock_times(api_client, setup_board):
    site, _, _, first, _, _, op, _, (manager, _, _), early = setup_board
    late = Shift.objects.create(
        site=site, name="Late", effective_from=DAY, working_days=[1, 2, 3, 4, 5, 6, 7],
        local_start=time(14), local_end=time(22),
    )
    api_client.force_login(manager)
    plan = _post(api_client, "plans/", {"date": DAY.isoformat(), "shift": str(early.pk)})
    _post(api_client, "assignments/", _block(plan["id"], first, op))
    copied = _post(api_client, "plans/copy/", {
        "date": DAY.isoformat(), "shift": str(late.pk),
        "source_date": DAY.isoformat(), "source_shift": str(early.pk),
    })
    row, = api_client.get(M + "assignments/", {"plan": copied["id"]}).json()
    assert (row["start_time"], row["end_time"]) == ("14:00:00", "18:00:00")

@pytest.mark.django_db
def test_cell_metadata_on_planner_and_scoped_tv(api_client, setup_board):
    site, _, area, first, _, _, operator, _, (manager, _, _), _ = setup_board
    cell = ProductionCell.objects.create(site=site, area=area, code="P1", name="First cell")
    empty = ProductionCell.objects.create(site=site, area=area, code="P2", name="Empty cell")
    first.production_cell = cell
    first.step_sequence = 1
    first.save()
    api_client.force_login(manager)
    options = api_client.get(M + "options/").json()
    assert {row["id"] for row in options["production_cells"]} == {str(cell.pk), str(empty.pk)}
    station = next(row for row in options["workstations"] if row["id"] == str(first.pk))
    assert station["production_cell"]["name"] == "First cell"
    assert station["step_sequence"] == 1
    api_client.force_login(operator)
    data = api_client.get(M + "live/", {"workstation": first.pk}).json()
    assert [row["workstation"] for row in data["stations"]] == [station]
