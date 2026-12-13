"""The versioned export matches the dashboard and the watermark.

The reporting database role's insert, update, and delete refusals stay in
``test_db_privileges.py``. Late commits stay in ``test_watermark.py``.
"""

import csv
import io
import json
from datetime import UTC, datetime
from io import StringIO
from unittest import mock

import pytest
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.core.management.base import CommandError

from apps.accounts.roles import ALL_ROLES
from apps.events.services import record_event
from apps.jobs.actor import Actor
from apps.masterdata.models import Station
from apps.reporting.datasets import to_csv
from apps.reporting.watermark import restamp_after_restore

from .test_api_auth import assert_error
from .test_dashboard_api import CHARTS, HOME, _attach, _calendar, _open
from .test_oee_api import AS_OF, _run, _standard

EXPORT_HOME = "/api/v1/export/home/"
EXPORT_CHARTS = "/api/v1/export/charts/"
EXPORT_EVENTS = "/api/v1/export/events/"


@pytest.fixture
def station(site):
    return Station.objects.create(site=site, code="ST-OEE", name="OEE bench")


@pytest.fixture
def operator(make_user):
    return Actor(make_user("export-actor", "operator"))


def _ensure_roles():
    """Transaction tests flush auth_group, which holds the roles migration data."""
    for role in ALL_ROLES:
        Group.objects.get_or_create(name=role.value)


def _csv_rows(response):
    assert response.status_code == 200, response.content
    assert response["Content-Type"].startswith("text/csv")
    assert "attachment;" in response["Content-Disposition"]
    assert response["X-Export-Contract"] == "versioned_api"
    return list(csv.DictReader(io.StringIO(response.content.decode("utf-8"))))


def _ready(operator, job, station):
    department, cell = _attach(job.site, job, station, "CUT", "Cutting")
    _calendar(job.site, station)
    _standard(job, operator.user, cycle_ms=120_000,
              effective=datetime(2026, 6, 1, tzinfo=UTC))
    _run(operator, job, station)
    return department, cell


@pytest.mark.django_db
def test_export_requires_the_dashboard_login(api_client, make_user, site):
    for path in (EXPORT_HOME, EXPORT_CHARTS, EXPORT_EVENTS):
        assert_error(api_client.get(path), 401, "not_authenticated")
    api_client.force_login(make_user("export-op", "operator"))
    assert_error(api_client.get(EXPORT_HOME), 403, "permission_denied")
    api_client.force_login(make_user("export-rep", "reporting"))
    assert_error(api_client.get(EXPORT_HOME), 403, "permission_denied")
    assert_error(api_client.get(EXPORT_EVENTS), 403, "permission_denied")
    api_client.force_login(make_user("export-sup", "supervisor"))
    opened = _open(api_client, EXPORT_HOME)
    assert opened.status_code == 200, opened.content
    assert_error(api_client.post(EXPORT_HOME, {}, format="json"), 405, "method_not_allowed")
    assert_error(api_client.put(EXPORT_EVENTS, {}, format="json"), 405, "method_not_allowed")
    assert_error(api_client.delete(EXPORT_CHARTS), 405, "method_not_allowed")


@pytest.mark.django_db
def test_home_export_matches_the_dashboard_total(
        api_client, make_user, operator, job, station):
    department, cell = _ready(operator, job, station)
    api_client.force_login(make_user("export-sup2", "supervisor"))
    params = {"department": str(department.id), "area": str(cell.id)}

    dashboard = _open(api_client, HOME, params).json()
    exported = _open(api_client, EXPORT_HOME, {**params, "format": "json"})
    assert exported.status_code == 200, exported.content
    body = exported.json()
    assert body["contract"] == "versioned_api"
    assert body["definition"] == dashboard["definition"] == "OEE_V1"
    assert exported["X-Export-Definition"] == "OEE_V1"
    assert body["totals"] == dashboard["totals"]
    assert body["rows"] == dashboard["rows"]
    assert dashboard["totals"]["oee"]["available"] is True
    assert dashboard["totals"]["counts"]["output"] == 10

    rows = _csv_rows(_open(api_client, EXPORT_HOME, {**params, "format": "csv"}))
    total = next(row for row in rows if row["row_role"] == "total")
    assert total["definition"] == "OEE_V1"
    assert total["contract"] == "versioned_api"
    assert int(total["output"]) == dashboard["totals"]["counts"]["output"]
    assert int(total["oee_numerator"]) == dashboard["totals"]["oee"]["numerator"]
    assert int(total["oee_denominator"]) == dashboard["totals"]["oee"]["denominator"]
    assert "event_type" not in total

    charts = _open(api_client, CHARTS, params).json()
    chart_export = _open(api_client, EXPORT_CHARTS, {**params, "format": "json"}).json()
    assert chart_export["contract"] == "versioned_api"
    assert chart_export["definition"] == charts["definition"] == "OEE_V1"
    assert chart_export["trend"] == charts["trend"]
    chart_csv = _csv_rows(_open(api_client, EXPORT_CHARTS, {**params, "format": "csv"}))
    assert chart_csv
    assert "output" not in chart_csv[0]
    assert chart_csv[0]["definition"] == "OEE_V1"


@pytest.mark.django_db
def test_unknown_filter_export_matches_the_empty_dashboard(api_client, make_user, site):
    api_client.force_login(make_user("export-sup3", "supervisor"))
    params = {"department": "00000000-0000-4000-8000-000000000099"}
    dashboard = _open(api_client, HOME, params).json()
    exported = _open(api_client, EXPORT_HOME, params).json()
    assert exported["empty_reason"] == dashboard["empty_reason"] == "unknown_department"
    assert exported["totals"] is None
    assert exported["rows"] == []
    rows = _csv_rows(_open(api_client, EXPORT_HOME, {**params, "format": "csv"}))
    assert rows == []
    text = _open(api_client, EXPORT_HOME, {**params, "format": "csv"}).content.decode()
    assert "0" not in text.split("\r\n", 1)[-1]
    assert_error(_open(api_client, EXPORT_HOME, {"period": "week"}), 400, "validation_error")
    assert_error(_open(api_client, EXPORT_HOME, {"format": "parquet"}), 400, "validation_error")
    assert_error(_open(api_client, EXPORT_HOME, {"product": "widget"}), 400, "validation_error")


@pytest.mark.django_db(transaction=True)
def test_event_extract_is_incremental_and_upserts_by_id(api_client, make_user, event_fields):
    _ensure_roles()
    api_client.force_login(make_user("export-sup4", "supervisor"))
    first = record_event(idempotency_key="export-1", **event_fields()).event
    opened = api_client.get(EXPORT_EVENTS)
    assert opened.status_code == 200, opened.content
    body = opened.json()
    assert body["contract"] == "versioned_api"
    assert body["upsert_key"] == "id"
    assert body["dataset"] == "events"
    assert {row["id"] for row in body["events"]} == {str(first.id)}
    assert "oee_numerator" not in body["events"][0]
    token = body["watermark"]
    assert opened["X-Export-Watermark"] == token

    second = record_event(idempotency_key="export-2", **event_fields(quantity=3)).event
    nxt = api_client.get(EXPORT_EVENTS, {"since": token}).json()
    assert {row["id"] for row in nxt["events"]} == {str(second.id)}
    assert nxt["events"][0]["quantity"] == 3
    assert api_client.get(EXPORT_EVENTS, {"since": nxt["watermark"]}).json()["events"] == []

    sheet = _csv_rows(api_client.get(EXPORT_EVENTS, {"format": "csv"}))
    assert {row["id"] for row in sheet} == {str(first.id), str(second.id)}
    assert "oee_numerator" not in sheet[0]
    assert api_client.get(EXPORT_EVENTS, {"format": "csv"})["X-Export-Watermark"]

    assert_error(api_client.get(EXPORT_EVENTS, {"since": "garbage"}), 400, "validation_error")
    stale = token
    restamp_after_restore()
    assert_error(api_client.get(EXPORT_EVENTS, {"since": stale}), 409, "watermark_epoch_changed")
    reloaded = api_client.get(EXPORT_EVENTS).json()
    assert {row["id"] for row in reloaded["events"]} == {str(first.id), str(second.id)}


@pytest.mark.django_db
def test_export_command_uses_the_same_home_total(api_client, make_user, operator, job, station):
    department, cell = _ready(operator, job, station)
    api_client.force_login(make_user("export-sup5", "supervisor"))
    params = {"department": str(department.id), "area": str(cell.id), "period": "today"}
    out = StringIO()
    with (
        mock.patch("apps.oee.dashboard.timezone.now", return_value=AS_OF),
        mock.patch("apps.oee.assemble.timezone.now", return_value=AS_OF),
    ):
        http = api_client.get(EXPORT_HOME, params).json()
        call_command(
            "export", "--dataset", "home", "--format", "json",
            "--period", "today", "--department", params["department"], "--area", params["area"],
            stdout=out)
    assert json.loads(out.getvalue())["totals"] == http["totals"]
    assert http["definition"] == "OEE_V1"
    with pytest.raises(CommandError, match="Unknown period"):
        call_command("export", "--dataset", "home", "--period", "week")


def test_csv_leaves_a_missing_figure_blank_and_escapes_formula_text():
    blank = to_csv(("oee_numerator", "name"), [{
        "oee_numerator": None, "name": "=Example Site",
    }])
    assert "0" not in blank
    assert "'=Example Site" in blank


@pytest.mark.django_db(transaction=True)
def test_export_command_prints_the_event_watermark(event_fields):
    event = record_event(idempotency_key="export-cmd", **event_fields()).event
    out, err = StringIO(), StringIO()
    call_command("export", "--dataset", "events", "--format", "csv", stdout=out, stderr=err)
    rows = list(csv.DictReader(io.StringIO(out.getvalue())))
    assert rows[0]["id"] == str(event.id)
    assert err.getvalue().startswith("watermark ")
    with pytest.raises(CommandError, match="not a watermark token"):
        call_command("export", "--dataset", "events", "--since", "nope")


def test_published_compose_has_no_mqtt_or_grafana():
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    for name in ("docker-compose.yml", "docker-compose.pi.yml", "docker-compose.tls.yml"):
        text = (root / name).read_text().lower()
        assert "mqtt" not in text
        assert "grafana" not in text
        assert "mosquitto" not in text
    pi = (root / "docker-compose.pi.yml").read_text().splitlines()
    services = [
        line[2:-1] for line in pi
        if line.startswith("  ") and not line.startswith("   ") and line.endswith(":")
    ]
    assert services == ["db", "db-init", "migrate", "backend", "alerts", "frontend"]
