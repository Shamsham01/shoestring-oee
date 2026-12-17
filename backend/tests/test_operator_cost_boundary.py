"""The operator's necessary operational reads never expose financial fields."""

from datetime import UTC, datetime
from decimal import Decimal
from unittest import mock

import pytest

from apps.jobs.actor import Actor
from apps.masterdata.models import Station

from .test_api_auth import assert_error
from .test_calendar import _assign, _shift
from .test_oee_api import AS_OF, _run, _standard
from .test_production_api import login

COST_FIELDS = {
    "costs", "unit_cost", "selling_price", "labour_cost_per_hour", "output_value",
    "scrap_cost", "downtime_cost", "potential_sales", "sales_value", "gross_margin",
    "material_unit_cost", "labour_unit_cost", "total_unit_cost", "currency",
}


def assert_no_money(value):
    if isinstance(value, dict):
        assert not COST_FIELDS.intersection(value)
        for row in value.values():
            assert_no_money(row)
    elif isinstance(value, list):
        for row in value:
            assert_no_money(row)


@pytest.mark.django_db
def test_operator_analytics_history_chat_and_andon_stay_cost_free(api_client, make_user, job):
    from datetime import time

    site = job.site
    site.labour_cost_per_hour = Decimal("48")
    site.save()
    product = job.product
    product.unit_cost = Decimal("3.2")
    product.selling_price = Decimal("12.5")
    product.save()
    station = Station.objects.create(
        site=site, code="COST-01", name="Priced workstation", labour_cost_per_hour=55,
    )
    _assign(site, _shift(site, "Day", time(8), time(16)), "Day", workstation=station)
    op = make_user("safe-analytics-op", "operator")
    _standard(job, op, cycle_ms=120_000, effective=datetime(2026, 6, 1, tzinfo=UTC))
    _run(Actor(op), job, station, accept=10)

    with mock.patch("django.utils.timezone.now", return_value=AS_OF):
        login(api_client, make_user("safe-analytics-rep", "reporting"))
        response = api_client.get("/api/v1/dashboards/overview/", {"period": "today"})
        assert response.status_code == 200, response.content
        expected = response.json()
        assert expected["headline"]["sales_value"]["available"]

        login(api_client, make_user("safe-analytics-sup", "supervisor"))
        created = api_client.post("/api/v1/andon-views/", {"name": "Loss TV"}, format="json")
        assert created.status_code == 201, created.content
        view = created.json()

        login(api_client, op)
        assert_error(api_client.get("/api/v1/dashboards/overview/"), 403, "permission_denied")
        today = f"/api/v1/oee/workstations/{station.id}/today/"
        factors = api_client.get(today)
        assert factors.status_code == 200, factors.content
        assert factors.json() == {key: expected["workstations"][0][key]
                                  for key in ("oee", "availability", "performance", "quality")}
        assert factors.json()["oee"]["available"]
        assert_no_money(factors.json())

        paths = [
            ("/api/v1/oee/operator-panel/", {"workstation": station.id, "job": job.id}),
            (f"/api/v1/oee/workstations/{station.id}/timeline/", {}),
            (f"/api/v1/oee/workstations/{station.id}/jobs/", {}),
            (f"/api/v1/workstations/{station.id}/chat/", {}),
            ("/api/v1/products/", {}),
            (f"/api/v1/stations/{station.id}/", {}),
            ("/api/v1/andon-views/live/", {}),
            (f"/api/v1/andon-views/{view['id']}/live/", {}),
            (f"/api/v1/andon-views/slug/{view['slug']}/live/", {}),
        ]
        for path, params in paths:
            response = api_client.get(path, params)
            assert response.status_code == 200, (path, response.content)
            payload = response.json()
            assert_no_money(payload)
            if "andon-views/" in path and path != "/api/v1/andon-views/live/":
                assert {"loss_ticker", "demo_paretos"} <= payload.keys()

        for dataset in ("home", "charts", "events", "stations", "products", "jobs", "reasons"):
            assert_error(api_client.get(f"/api/v1/export/{dataset}/"), 403, "permission_denied")
