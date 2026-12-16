"""Home site-efficiency board. OEE stays on the engine. Missing money stays blank."""

from datetime import UTC, datetime
from decimal import Decimal
from unittest import mock

import pytest

from apps.calendar.models import CalendarAssignment
from apps.jobs.actor import Actor
from apps.masterdata.models import Station
from apps.participation.models import ParticipationInterval
from apps.reporting.datasets import HOME_COLUMNS, home_dataset, home_rows, to_csv

from .test_dashboard_api import HOME, _attach, _calendar, _open
from .test_oee_api import AS_OF, START, _run, _standard
from .test_production_api import login


@pytest.fixture
def station(site):
    return Station.objects.create(site=site, code="ST-OEE", name="OEE bench")


@pytest.fixture
def operator(make_user):
    return Actor(make_user("board-actor", "operator"))


def _point(hourly, label):
    return next(point for point in hourly["points"] if point["label"] == label)


@pytest.mark.django_db
def test_home_board_keeps_oee_and_adds_pace_profit_and_manning(
        api_client, make_user, operator, job, station):
    _attach(job.site, job, station, "CUT", "Cutting")
    _calendar(job.site, station)
    _standard(job, operator.user, cycle_ms=120_000, effective=datetime(2026, 6, 1, tzinfo=UTC))
    _run(operator, job, station)
    Station.objects.create(site=job.site, code="LOOSE", name="Loose tablet")
    login(api_client, make_user("board-sup", "supervisor"))

    body = _open(api_client, HOME).json()
    assert body["definition"] == "OEE_V1"
    assert body["summary"]["oee"] == body["totals"]["oee"]
    assert body["summary"]["good_output"]["output"] == 7
    sales = body["summary"]["sales_value"]
    assert sales["available"] is False
    assert sales["amount"] is None
    assert sales["reason"] == "no_cost_set"
    priced = body["summary"]["coverage"]["products_priced"]
    assert priced["configured"] == 0
    assert priced["total"] >= 1

    cutting = next(row for row in body["hierarchy"]["children"] if row["name"] == "Cutting")
    assert cutting["oee"]["available"] is True
    area = cutting["children"][0]
    assert area["kind"] == "area"
    bench = next(row for row in area["children"] if row["code"] == station.code)
    assert bench["kind"] == "workstation"
    assert bench["good_output"]["output"] == 7
    assert bench["workstation"]["id"] == str(station.id)

    hourly = body["hourly"]
    assert hourly["anchor_label"] == "08:00"
    early = _point(hourly, "08:00")
    assert early["status"] == "learning"
    assert early["target"] is None
    assert early["good"] == 0
    current = _point(hourly, "10:00")
    assert current["good"] == 7
    assert current["target"] == 13
    assert current["status"] == "below"

    with (
        mock.patch("apps.oee.dashboard.timezone.now", return_value=AS_OF),
        mock.patch("apps.oee.assemble.timezone.now", return_value=AS_OF),
    ):
        dataset = home_dataset(period="today", department=None, area=None)
    flat = home_rows(dataset)
    assert flat
    assert list(flat[0]) == list(HOME_COLUMNS)
    to_csv(HOME_COLUMNS, flat)
    assert "summary" not in flat[0]
    assert {row["name"] for row in body["rows"]} == {"Cutting", "No department"}

    product = job.product
    product.unit_cost = Decimal("2.5000")
    product.selling_price = Decimal("4.0000")
    product.save(update_fields=["unit_cost", "selling_price"])
    priced_body = _open(api_client, HOME).json()
    assert priced_body["summary"]["sales_value"]["amount"] == "28.0000"
    assert priced_body["summary"]["gross_margin"]["amount"] == "10.5000"
    assert priced_body["summary"]["sales_value"]["amount"] != "0.0000"

    station.standard_manning = Decimal("1.50")
    station.save(update_fields=["standard_manning"])
    manned = _open(api_client, HOME).json()
    manning = manned["summary"]["manning"]
    assert manning["standard"] == "1.50"
    assert manning["labour_efficiency"]["available"] is False
    assert manning["labour_efficiency"]["reason"] == "no_labour"
    assert manned["summary"]["coverage"]["standard_manning"] == {"configured": 1, "total": 2}

    ParticipationInterval.objects.create(
        operator=operator.user,
        scheduled_shift=CalendarAssignment.objects.get(workstation=station).shift,
        workstation=station,
        job=job,
        started_at=START,
        ended_at=None,
        data_quality="CONFIRMED",
    )
    staffed = _open(api_client, HOME).json()
    staffed_manning = staffed["summary"]["manning"]
    assert staffed_manning["active"] == 1
    assert staffed_manning["labour_seconds"] == 1500
    efficiency = staffed_manning["labour_efficiency"]
    assert efficiency["available"] is True
    assert efficiency["denominator"] == 1500
    assert efficiency["numerator"] > 0
    # One operator is staffing ONE and the approved standard was approved while
    # nobody was signed in. The target belongs to the product, operation, and
    # area, so a crew-size label does not withhold it.
    staffed_hour = _point(staffed["hourly"], "10:00")
    assert staffed_hour["good"] == 7
    assert staffed_hour["status"] == "below"
    assert staffed_hour["target"] == 13
