"""Pareto aggregation for the live overview, and the zones query that scopes it."""

import uuid
from datetime import UTC, datetime, time
from unittest import mock

import pytest

from apps.jobs.actor import Actor
from apps.jobs.models import ProductionJob
from apps.jobs.services import pause_job, record_quantity, resume_job, start_job
from apps.masterdata.models import AssemblyCell, ReasonCode, Station
from apps.oee.dashboard import home
from apps.oee.overview import overview
from apps.oee.pareto import pack_pareto
from apps.quality.policy import GOOD_BY_DEFAULT, select_policy
from apps.quality.services import record_disposition
from engines.quality import WindowQuantity, attribute_job_window, window_reason_charges

from .test_api_auth import assert_error
from .test_calendar import _assign, _shift
from .test_learning import key
from .test_oee_api import _plan
from .test_production_api import login

OVERVIEW = "/api/v1/dashboards/overview/"
HOME = "/api/v1/dashboards/home/"
NOW = datetime(2026, 6, 2, 12, 0, tzinfo=UTC)
YESTERDAY_START = datetime(2026, 6, 1, 9, 0, tzinfo=UTC)
YESTERDAY_QTY = datetime(2026, 6, 1, 10, 0, tzinfo=UTC)
TODAY_QTY = datetime(2026, 6, 2, 9, 0, tzinfo=UTC)
TODAY_SCRAP = datetime(2026, 6, 2, 9, 30, tzinfo=UTC)
PAUSE_AT = datetime(2026, 6, 2, 10, 0, tzinfo=UTC)
RESUME_AT = datetime(2026, 6, 2, 10, 10, tzinfo=UTC)


def test_window_charges_follow_the_quality_window():
    yesterday = (
        WindowQuantity("PROCESSED", 20, in_window=False),
        WindowQuantity("PROCESSED", 10, in_window=True),
        WindowQuantity("FIRST_PASS_SCRAP", 20, in_window=True, reason_key="scratch"),
        WindowQuantity("FIRST_PASS_SCRAP", 4, in_window=True, reason_key="scratch"),
    )
    charges = window_reason_charges("GOOD_BY_DEFAULT", yesterday)
    assert charges == {"scratch": {"scrap": 4, "rework": 0}}
    window = attribute_job_window("GOOD_BY_DEFAULT", yesterday)
    assert window.first_pass_scrap + window.rework_scrap == 4

    one_step = (
        WindowQuantity("PROCESSED", 10, in_window=True),
        WindowQuantity(
            "REWORK_ACCEPTED", 2, in_window=True, rework_completed=True, reason_key="bend"),
    )
    assert window_reason_charges("GOOD_BY_DEFAULT", one_step) == {
        "bend": {"scrap": 0, "rework": 2},
    }
    assert attribute_job_window("GOOD_BY_DEFAULT", one_step).rework_required == 2

    both = (
        WindowQuantity("PROCESSED", 10, in_window=True),
        WindowQuantity("REWORK_REQUIRED", 3, in_window=True, reason_key="bend"),
        WindowQuantity("REWORK_SCRAP", 2, in_window=True, reason_key="dent"),
    )
    assert window_reason_charges("GOOD_BY_DEFAULT", both) == {
        "bend": {"scrap": 0, "rework": 3},
        "dent": {"scrap": 2, "rework": 0},
    }


def test_pack_keeps_the_top_eight_and_rolls_minutes_up_once():
    rows = [{"id": str(index), "name": f"R{index}", "value": index} for index in range(1, 10)]
    packed = pack_pareto(rows, unit="quantity")
    assert packed["total"] == 45
    assert [row["value"] for row in packed["rows"]] == [9, 8, 7, 6, 5, 4, 3, 2, 1]
    assert packed["rows"][-1]["name"] == "Other"
    assert packed["rows"][-1]["other"] is True
    assert packed["rows"][-1]["cumulative_percent"] == 100.0
    assert packed["rows"][0]["percent"] == 20.0

    minutes = pack_pareto(
        [
            {"id": "a", "name": "Alpha", "value": 30},
            {"id": "b", "name": "Beta", "value": 30},
        ],
        unit="minutes",
    )
    assert minutes["total"] == 1.0
    assert [row["value"] for row in minutes["rows"]] == [0.5, 0.5]
    assert minutes["rows"][-1]["cumulative_percent"] == 100.0


def _days(site):
    shift = _shift(site, "Days", time(8, 0), time(16, 0))
    _assign(site, shift, "Site days")


def _reason(job, kind, code, name, applies_to):
    return ReasonCode.objects.create(
        site_id=job.site_id, kind=kind, code=code, name=name, category="Process",
        operator_selectable=True, applies_to=applies_to)


def _policy(job):
    policy, _created = select_policy(GOOD_BY_DEFAULT)
    job.quality_policy = policy
    job.save(update_fields=["quality_policy"])


def _series(body, name):
    return next(row for row in body["charts"]["paretos"][name]["rows"] if not row["other"])


def _open(client, path, params=None):
    with (
        mock.patch("apps.oee.overview.timezone.now", return_value=NOW),
        mock.patch("apps.oee.dashboard.timezone.now", return_value=NOW),
        mock.patch("apps.oee.assemble.timezone.now", return_value=NOW),
    ):
        return client.get(path, params or {})


@pytest.mark.django_db
def test_pareto_counts_this_windows_share_and_obeys_zones(operator_world):
    world = operator_world
    with mock.patch("apps.oee.assemble.timezone.now", return_value=NOW):
        wide = overview(period="today", department=None, area=None, now=NOW)
        only_a = overview(
            period="today", department=None, area=None, now=NOW,
            zones=(str(world["cell_a"].id),))
        only_b = overview(
            period="today", department=None, area=None, now=NOW,
            zones=(str(world["cell_b"].id),))
        rolled = home(
            period="today", department=None, area=None, now=NOW,
            zones=(str(world["cell_a"].id),))

    assert wide["charts"]["paretos"]["scrap"]["total"] == 7
    scrap = {row["name"]: row["value"] for row in wide["charts"]["paretos"]["scrap"]["rows"]}
    assert scrap == {"Scratch": 4, "Dent": 3}
    assert _series(wide, "rework")["name"] == "Bend"
    assert _series(wide, "rework")["value"] == 2
    assert _series(wide, "downtime")["value"] == 10.0
    assert wide["charts"]["paretos"]["downtime"]["unit"] == "minutes"

    assert only_a["charts"]["paretos"]["scrap"]["total"] == 4
    assert {row["name"] for row in only_a["workstations"]} == {"Bench A"}
    assert only_a["charts"]["paretos"]["rework"]["total"] == 2
    assert only_a["charts"]["paretos"]["downtime"]["total"] == 10.0
    assert {row["id"] for row in only_a["zone_choices"]} >= {
        str(world["cell_a"].id), str(world["cell_b"].id),
    }

    assert only_b["charts"]["paretos"]["scrap"]["total"] == 3
    assert only_b["charts"]["paretos"]["rework"]["rows"] == []
    assert only_b["charts"]["paretos"]["downtime"]["rows"] == []
    assert {row["name"] for row in only_b["areas"]} == {"Cell B"}
    assert rolled["totals"]["counts"]["output"] == 10


@pytest.fixture
def operator_world(make_user, job):
    _days(job.site)
    _policy(job)
    _plan(job, 40)
    cell_a = job.cell
    cell_b = AssemblyCell.objects.create(site=job.site, code="C2", name="Cell B")
    station_a = Station.objects.create(
        site=job.site, code="ST-A", name="Bench A", cell=cell_a)
    station_b = Station.objects.create(
        site=job.site, code="ST-B", name="Bench B", cell=cell_b)
    other = ProductionJob.objects.create(
        site=job.site, job_number="J2", product=job.product, operation=job.operation,
        cell=cell_b, quantity_mode="BATCH", planned_quantity=10,
        quality_policy=job.quality_policy)
    actor = Actor(make_user("pareto-op", "operator"))
    scratch = _reason(
        job, ReasonCode.Kind.SCRAP, "SCRATCH", "Scratch", ["FIRST_PASS_SCRAP"])
    dent = _reason(job, ReasonCode.Kind.SCRAP, "DENT", "Dent", ["FIRST_PASS_SCRAP"])
    bend = _reason(job, ReasonCode.Kind.REWORK, "BEND", "Bend", ["REWORK_REQUIRED"])
    _run_job(actor, job, station_a, scratch, bend)
    _run_job(actor, other, station_b, dent, None)
    return {"cell_a": cell_a, "cell_b": cell_b, "station_a": station_a}


def _run_job(actor, job, station, scrap_reason, rework_reason):
    started = YESTERDAY_START if rework_reason is not None else TODAY_QTY
    session = start_job(
        actor=actor, idempotency_key=key(), job_id=job.id, station_id=station.id,
        occurred_at=started, now=NOW).session
    if rework_reason is not None:
        record_quantity(
            actor=actor, idempotency_key=key(), session_id=session.id,
            method="ADDITIONAL", value=20, occurred_at=YESTERDAY_QTY, now=NOW)
        record_quantity(
            actor=actor, idempotency_key=key(), session_id=session.id,
            method="ADDITIONAL", value=10, occurred_at=TODAY_QTY, now=NOW)
        record_disposition(
            command="scrap", actor=actor, idempotency_key=key(), job_id=job.id,
            station_id=station.id, quantity=20, reason_id=scrap_reason.pk,
            occurred_at=TODAY_SCRAP, now=NOW)
        record_disposition(
            command="scrap", actor=actor, idempotency_key=key(), job_id=job.id,
            station_id=station.id, quantity=4, reason_id=scrap_reason.pk,
            occurred_at=datetime(2026, 6, 2, 9, 40, tzinfo=UTC), now=NOW)
        record_disposition(
            command="rework_completed", actor=actor, idempotency_key=key(),
            job_id=job.id, station_id=station.id, quantity=2, reason_id=rework_reason.pk,
            occurred_at=datetime(2026, 6, 2, 9, 50, tzinfo=UTC), now=NOW)
        pause_job(
            actor=actor, idempotency_key=key(), session_id=session.id,
            occurred_at=PAUSE_AT, now=NOW)
        resume_job(
            actor=actor, idempotency_key=key(), session_id=session.id,
            occurred_at=RESUME_AT, now=NOW)
        return
    record_quantity(
        actor=actor, idempotency_key=key(), session_id=session.id,
        method="ADDITIONAL", value=5,
        occurred_at=datetime(2026, 6, 2, 9, 5, tzinfo=UTC), now=NOW)
    record_disposition(
        command="scrap", actor=actor, idempotency_key=key(), job_id=job.id,
        station_id=station.id, quantity=3, reason_id=scrap_reason.pk,
        occurred_at=TODAY_SCRAP, now=NOW)


@pytest.mark.django_db
def test_zones_query_rejects_bad_ids_and_keeps_permissions(api_client, make_user, job, site):
    station = Station.objects.create(site=site, code="ST-Z", name="Zone bench", cell=job.cell)
    login(api_client, make_user("pareto-sup", "supervisor"))
    assert_error(_open(api_client, OVERVIEW, {"zones": "nope"}), 400, "validation_error")
    crowded = ",".join(str(uuid.uuid4()) for _ in range(41))
    assert_error(_open(api_client, OVERVIEW, {"zones": crowded}), 400, "validation_error")

    missing = str(uuid.uuid4())
    unknown = _open(api_client, OVERVIEW, {"period": "today", "zones": missing}).json()
    assert unknown["empty_reason"] == "unknown_area"
    assert unknown["workstations"] == []
    assert unknown["charts"]["paretos"]["scrap"]["rows"] == []
    assert unknown["charts"]["paretos"]["rework"]["rows"] == []
    assert unknown["charts"]["paretos"]["downtime"]["rows"] == []
    assert any(row["id"] == str(job.cell_id) for row in unknown["zone_choices"])

    chosen = _open(
        api_client, OVERVIEW, {"period": "today", "zones": f"{job.cell_id},{job.cell_id}"},
    ).json()
    assert chosen["empty_reason"] is None
    assert chosen["filters"]["zones"] == [str(job.cell_id)]
    assert [row["id"] for row in chosen["workstations"]] == [str(station.id)]

    unassigned = _open(api_client, OVERVIEW, {"period": "today", "zones": "none"}).json()
    assert unassigned["filters"]["zones"] == ["none"]
    assert unassigned["workstations"] == []

    login(api_client, make_user("pareto-floor", "operator"))
    assert _open(api_client, OVERVIEW, {"zones": str(job.cell_id)}).status_code == 200
    assert_error(api_client.get(HOME, {"zones": str(job.cell_id)}), 403, "permission_denied")
    login(api_client, make_user("pareto-report", "reporting"))
    assert _open(api_client, OVERVIEW, {"zones": "none"}).status_code == 200
    assert_error(api_client.get(HOME, {"zones": "none"}), 403, "permission_denied")


@pytest.mark.django_db
def test_andon_ticker_matches_overview_paretos_and_does_not_leak_other_zones(operator_world):
    from apps.oee.andon_live import live_for_view
    from apps.oee.models import AndonView

    cell = operator_world["cell_a"]
    view = AndonView(site=cell.site, name="Bench A TV", scope_type="ZONE", zone=cell)
    tv = live_for_view(view, now=NOW)
    board = overview(period="today", department=None, area=None, now=NOW, zones=(str(cell.id),))
    expected = board["charts"]["paretos"]
    assert tv["demo_paretos"] == {
        part: expected[part] for part in ("downtime", "scrap", "rework")
    }
    assert tv["loss_ticker"]["downtime"] == expected["downtime"]["rows"][:3]
    assert [(row["name"], row["value"]) for row in tv["loss_ticker"]["scrap_rework"]] == [
        ("Scratch", 4), ("Bend", 2),
    ]
    assert [row["workstation"]["name"] for row in tv["tiles"]] == ["Bench A"]
