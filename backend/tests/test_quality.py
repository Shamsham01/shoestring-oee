"""Quality dispositions of units that were already processed."""

import json
import threading
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from django.db import connection
from django.db.models import Sum

from apps.core.errors import ApiError
from apps.events.models import ProductionEvent
from apps.events.services import IdempotencyConflict, rebuild_projections
from apps.jobs.actor import Actor
from apps.jobs.models import JobState, ProductionSession
from apps.jobs.services import create_job, record_quantity, start_job
from apps.masterdata.models import Operation, Product, ReasonCode, Station
from apps.quality.models import JobQuality
from apps.quality.services import record_disposition
from engines.production import Rejected
from engines.quality import (
    Counts,
    account,
    account_good_by_default,
    allocate,
    allocate_completed_rework,
    good_by_default_rework_required_from_events,
)

NOW = datetime(2026, 12, 9, 10, 0, tzinfo=UTC)
LATER = NOW + timedelta(minutes=30)


def key():
    return uuid.uuid4().hex


def test_reference_case_keeps_processed_and_reports_both_yields():
    counts = Counts(processed=10)
    counts = allocate(counts, "FIRST_PASS_GOOD", 7)
    counts = allocate(counts, "REWORK_REQUIRED", 2)
    counts = allocate(counts, "FIRST_PASS_SCRAP", 1)
    counts = allocate(counts, "REWORK_ACCEPTED", 2)
    body = account(counts)
    assert body["processed"] == 10
    assert body["first_pass_good"] == 7
    assert body["rework_required"] == 2
    assert body["rework_accepted"] == 2
    assert body["rework_scrap"] == 0
    assert body["scrap"] == 1
    assert body["final_accepted"] == 9
    assert body["unclassified"] == 0
    assert body["rework_unresolved"] == 0
    assert body["unresolved"] == 0
    assert body["first_pass_yield"] == {"numerator": 7, "denominator": 10}
    assert body["final_yield"] == {"numerator": 9, "denominator": 10}
    assert body["scrap_rate"] == {"numerator": 1, "denominator": 10}
    assert body["rework_rate"] == {"numerator": 2, "denominator": 10}
    assert body["coverage"] == {"numerator": 10, "denominator": 10}
    assert body["quality_definition"] == "FPY_V1"
    assert "units_awaiting_disposition" not in body["flags"]


def test_missing_disposition_is_not_treated_as_good():
    body = account(allocate(Counts(processed=10), "FIRST_PASS_GOOD", 7))
    assert body["final_accepted"] == 7
    assert body["unclassified"] == 3
    assert body["unresolved"] == 3
    assert body["coverage"] == {"numerator": 7, "denominator": 10}
    assert body["first_pass_yield"] == {"numerator": 7, "denominator": 10}
    assert "units_awaiting_disposition" in body["flags"]


def test_good_by_default_reports_the_remainder_and_does_not_store_it_as_accepted():
    counts = Counts(processed=10, first_pass_scrap=1, rework_required=2, rework_accepted=2)
    body = account_good_by_default(counts)
    assert body["first_pass_good"] == 7
    assert body["final_good"] == 9
    assert body["final_accepted"] == 9
    assert body["successfully_reworked"] == 2
    assert body["unclassified"] == 0
    assert body["allocatable"] == 7
    assert body["first_pass_yield"] == {"numerator": 7, "denominator": 10}
    assert body["final_yield"] == {"numerator": 9, "denominator": 10}
    assert body["quality_definition"] == "GOOD_BY_DEFAULT_V1"
    assert body["flags"] == []
    explicit = account(counts)
    assert explicit["first_pass_good"] == 0
    assert explicit["quality_definition"] == "FPY_V1"


def test_good_by_default_first_pass_is_not_reduced_twice_by_rework_scrap():
    counts = Counts(processed=3, rework_required=2, rework_accepted=1, rework_scrap=1)
    body = account_good_by_default(counts)
    assert body["first_pass_good"] == 1
    assert body["final_good"] == 2
    assert body["scrap"] == 1
    assert body["flags"] == []


def test_good_by_default_keeps_first_pass_yield_while_rework_is_still_open():
    counts = Counts(processed=4, rework_required=2, rework_accepted=1)
    body = account_good_by_default(counts)
    scrap = counts.first_pass_scrap + counts.rework_scrap
    first_pass_good = counts.processed - scrap - counts.rework_required
    assert body["first_pass_good"] == first_pass_good
    assert body["first_pass_yield"] == {
        "numerator": first_pass_good,
        "denominator": counts.processed,
    }
    assert body["rework_unresolved"] == 1
    assert "rework_outcome_pending" in body["flags"]
    assert "policy_counts_do_not_match" not in body["flags"]
    assert body["final_yield"] is None
    assert body["scrap_rate"] is None
    assert body["rework_rate"] is None


def test_explicit_account_keeps_first_pass_yield_while_rework_is_still_open():
    counts = Counts(processed=109, first_pass_good=106, first_pass_scrap=1, rework_required=2)
    body = account(counts)
    assert body["first_pass_yield"] == {"numerator": 106, "denominator": 109}
    assert "rework_outcome_pending" in body["flags"]
    assert body["rework_unresolved"] == 2


def test_good_by_default_rework_required_from_mixed_event_history():
    assert good_by_default_rework_required_from_events(
        rework_required_events=2, rework_accepted=4, rework_completed=3) == 5
    body = account_good_by_default(Counts(
        processed=10, rework_required=5, rework_accepted=4, rework_scrap=1))
    assert "rework_outcomes_exceed_rework_required" not in body["flags"]
    assert body["rework_unresolved"] == 0


def test_completed_rework_moves_both_counters_and_does_not_increase_processed():
    counts = allocate_completed_rework(Counts(processed=4, first_pass_scrap=1), 2)
    assert counts.processed == 4
    assert (counts.rework_required, counts.rework_accepted) == (2, 2)
    assert counts.processed - counts.rework_required - counts.first_pass_scrap == 1
    with pytest.raises(Rejected) as over:
        allocate_completed_rework(counts, 2)
    assert over.value.code == "disposition_exceeds_available"


def test_zero_processed_has_no_rate():
    body = account(Counts())
    assert body["first_pass_yield"] is None
    assert body["final_yield"] is None
    assert body["scrap_rate"] is None
    assert body["rework_rate"] is None


def test_ceilings_reject_before_anything_is_stored():
    counts = Counts(processed=1)
    with pytest.raises(Rejected) as scrap:
        allocate(counts, "FIRST_PASS_SCRAP", 2)
    assert scrap.value.code == "disposition_exceeds_available"
    required = allocate(counts, "REWORK_REQUIRED", 1)
    accepted = allocate(required, "REWORK_ACCEPTED", 1)
    with pytest.raises(Rejected) as again:
        allocate(accepted, "REWORK_SCRAP", 1)
    assert again.value.code == "rework_exceeds_required"
    with pytest.raises(Rejected):
        allocate(allocate(counts, "FIRST_PASS_GOOD", 1), "FIRST_PASS_SCRAP", 1)


def _reason(site, kind, code, applies, selectable=True):
    return ReasonCode.objects.create(
        site=site, kind=kind, code=code, name=code, category="Material",
        operator_selectable=selectable, applies_to=applies)


def _ensure_roles():
    from django.contrib.auth.models import Group

    from apps.accounts.roles import ALL_ROLES
    for role in ALL_ROLES:
        Group.objects.get_or_create(name=role.value)


def _running(site, make_user, code, planned=10, recorded=None, *, explicit=False):
    _ensure_roles()
    if explicit:
        from apps.quality.policy import EXPLICIT, select_policy
        select_policy(EXPLICIT)
    operator_user = make_user(f"op-{code}", "operator")
    supervisor_user = make_user(f"sup-{code}", "supervisor")
    operator, supervisor = Actor(operator_user), Actor(supervisor_user)
    station = Station.objects.create(site=site, code=code, name=code)
    product = Product.objects.create(site=site, code=f"P-{code}", name="Part")
    operation = Operation.objects.create(site=site, code=f"O-{code}", name="Op")
    job = create_job(
        actor=supervisor, idempotency_key=key(), site_id=site.pk, job_number=f"JOB-{code}",
        product_id=product.pk, operation_id=operation.pk, station_id=station.pk,
        quantity_mode="BATCH", planned_quantity=planned).job
    started = start_job(actor=operator, idempotency_key=key(), job_id=job.pk,
                        station_id=station.pk, now=NOW)
    record_quantity(actor=operator, idempotency_key=key(), session_id=started.session.pk,
                    method="ADDITIONAL", value=planned if recorded is None else recorded, now=NOW)
    return operator, operator_user, supervisor_user, station, job, started.session


def _record(operator, job, station, command, quantity, reason=None, idempotency_key=None,
            notes="", occurred_at=None):
    return record_disposition(
        command=command, actor=operator, idempotency_key=idempotency_key or key(),
        job_id=job.pk, station_id=station.pk, quantity=quantity,
        reason_id=None if reason is None else reason.pk, notes=notes,
        occurred_at=occurred_at, now=LATER)


@pytest.mark.django_db
def test_reference_case_is_stored_without_adding_output(site, make_user):
    operator, _, _, station, job, session = _running(
        site, make_user, "REF", planned=10, explicit=True)
    started_at = session.started_at
    good = _reason(site, "REWORK", "FP", ["FIRST_PASS_GOOD"])
    rework = _reason(site, "REWORK", "ASM", ["REWORK_REQUIRED"])
    scrap = _reason(site, "SCRAP", "DMG", ["FIRST_PASS_SCRAP", "REWORK_SCRAP"])
    _record(operator, job, station, "first_pass_accepted", 7, good)
    _record(operator, job, station, "rework_required", 2, rework)
    _record(operator, job, station, "scrap", 1, scrap)
    _record(operator, job, station, "rework_accepted", 2)
    state = JobState.objects.get(job=job)
    row = JobQuality.objects.get(job=job)
    session.refresh_from_db()
    assert state.processed_total == 10
    assert row.processed_total == 10
    assert (row.first_pass_good, row.rework_required, row.first_pass_scrap) == (7, 2, 1)
    assert (row.rework_accepted, row.rework_scrap) == (2, 0)
    assert session.started_at == started_at
    assert session.state == "ACTIVE"
    assert ProductionSession.objects.filter(job=job).count() == 1
    assert ProductionEvent.objects.filter(job=job, event_type="QUANTITY_RECORDED").count() == 1
    stored = ProductionEvent.objects.get(job=job, event_type="SCRAP_RECORDED")
    assert stored.session_id is None
    assert stored.job_sequence is None
    assert stored.station_sequence is None
    assert stored.quantity_category == "FIRST_PASS_SCRAP"
    assert stored.command_id is not None and stored.command_index == 1


@pytest.mark.django_db
def test_single_unit_scrap_and_rework_then_scrap(site, make_user):
    operator, _, _, station, job, _session = _running(site, make_user, "ONE", planned=1)
    scrap = _reason(site, "SCRAP", "DMG", ["FIRST_PASS_SCRAP", "REWORK_SCRAP"])
    _record(operator, job, station, "scrap", 1, scrap)
    body = account_of(job)
    assert body["processed"] == 1
    assert body["scrap"] == 1
    assert body["final_accepted"] == 0
    assert body["first_pass_yield"] == {"numerator": 0, "denominator": 1}

    operator, _, _, station, job, _session = _running(
        site, make_user, "TWO", planned=2, explicit=True)
    rework = _reason(site, "REWORK", "ASM", ["REWORK_REQUIRED"])
    again = _reason(site, "SCRAP", "INS", ["FIRST_PASS_SCRAP", "REWORK_SCRAP"])
    _record(operator, job, station, "rework_required", 2, rework)
    _record(operator, job, station, "rework_accepted", 1)
    _record(operator, job, station, "rework_scrap", 1, again)
    body = account_of(job)
    assert body["processed"] == 2
    assert body["rework_required"] == 2
    assert body["rework_accepted"] == 1
    assert body["scrap"] == 1
    assert body["final_accepted"] == 1
    assert body["rework_unresolved"] == 0
    assert body["first_pass_good"] == 0
    assert JobState.objects.get(job=job).processed_total == 2


def account_of(job):
    from apps.quality.reads import job_account
    return job_account(job.pk)


@pytest.mark.django_db
def test_invalid_transition_stores_nothing(site, make_user):
    operator, _, _, station, job, _session = _running(site, make_user, "BAD", planned=4)
    scrap = _reason(site, "SCRAP", "DMG", ["FIRST_PASS_SCRAP", "REWORK_SCRAP"])
    rework = _reason(site, "REWORK", "ASM", ["REWORK_REQUIRED"])
    with pytest.raises(ApiError) as over:
        _record(operator, job, station, "scrap", 5, scrap)
    assert over.value.get_codes() == "disposition_exceeds_available"
    _record(operator, job, station, "rework_required", 1, rework)
    _record(operator, job, station, "rework_accepted", 1)
    with pytest.raises(ApiError) as extra:
        _record(operator, job, station, "rework_scrap", 1, scrap)
    assert extra.value.get_codes() == "rework_exceeds_required"
    untouched = create_job(
        actor=Actor(make_user("sup-none", "supervisor")), idempotency_key=key(), site_id=site.pk,
        job_number="JOB-NONE", product_id=job.product_id, operation_id=job.operation_id,
        station_id=station.pk, quantity_mode="BATCH", planned_quantity=4).job
    with pytest.raises(ApiError) as early:
        _record(operator, untouched, station, "scrap", 1, scrap)
    assert early.value.get_codes() == "disposition_exceeds_available"
    assert not ProductionEvent.objects.filter(job=untouched, event_type="SCRAP_RECORDED").exists()
    assert JobQuality.objects.get(job=job).first_pass_scrap == 0
    assert JobQuality.objects.get(job=job).rework_scrap == 0
    assert ProductionEvent.objects.filter(job=job, event_type="SCRAP_RECORDED").count() == 0


@pytest.mark.django_db
def test_identical_retry_does_not_double_count(site, make_user):
    operator, _, _, station, job, _session = _running(site, make_user, "IDEM", planned=4)
    scrap = _reason(site, "SCRAP", "DMG", ["FIRST_PASS_SCRAP", "REWORK_SCRAP"])
    shared = key()
    at = NOW + timedelta(minutes=5)
    first = _record(operator, job, station, "scrap", 1, scrap, shared, notes="edge",
                    occurred_at=at)
    second = _record(operator, job, station, "scrap", 1, scrap, shared, notes="edge",
                     occurred_at=at)
    assert first.created is True
    assert second.created is False
    assert second.events[0].id == first.events[0].id
    assert JobQuality.objects.get(job=job).first_pass_scrap == 1
    with pytest.raises(IdempotencyConflict):
        _record(operator, job, station, "scrap", 2, scrap, shared, occurred_at=at)


@pytest.mark.django_db
def test_rebuild_reproduces_the_quality_row(site, make_user):
    operator, _, _, station, job, _session = _running(
        site, make_user, "RBLD", planned=10, explicit=True)
    scrap = _reason(site, "SCRAP", "DMG", ["FIRST_PASS_SCRAP", "REWORK_SCRAP"])
    rework = _reason(site, "REWORK", "ASM", ["REWORK_REQUIRED"])
    _record(operator, job, station, "first_pass_accepted", 7)
    _record(operator, job, station, "rework_required", 2, rework)
    _record(operator, job, station, "scrap", 1, scrap)
    _record(operator, job, station, "rework_accepted", 2)
    JobQuality.objects.all().delete()
    report = rebuild_projections()
    assert report.trusted
    row = JobQuality.objects.get(job=job)
    assert row.processed_total == 10
    assert (row.first_pass_good, row.rework_required, row.first_pass_scrap,
            row.rework_accepted) == (7, 2, 1, 2)


@pytest.mark.django_db
def test_missing_projection_fails_closed_and_a_later_quantity_still_adds(site, make_user):
    operator, _, _, station, job, session = _running(
        site, make_user, "MISS", planned=20, recorded=10)
    scrap = _reason(site, "SCRAP", "DMG", ["FIRST_PASS_SCRAP", "REWORK_SCRAP"])
    JobQuality.objects.filter(job=job).delete()
    _record(operator, job, station, "scrap", 1, scrap)
    row = JobQuality.objects.get(job=job)
    assert (row.processed_total, row.first_pass_scrap) == (10, 1)
    record_quantity(actor=operator, idempotency_key=key(), session_id=session.pk,
                    method="ADDITIONAL", value=1, now=LATER)
    row.refresh_from_db()
    assert (row.processed_total, row.first_pass_scrap) == (11, 1)
    assert JobState.objects.get(job=job).processed_total == 11
    JobQuality.objects.filter(job=job).delete()
    with pytest.raises(ApiError) as missing:
        account_of(job)
    assert missing.value.get_codes() == "projection_inconsistent"


@pytest.mark.django_db(transaction=True)
def test_concurrent_scrap_cannot_allocate_the_same_unit_twice(site, make_user):
    operator, _, _, station, job, _session = _running(site, make_user, "RACE", planned=1)
    scrap = _reason(site, "SCRAP", "DMG", ["FIRST_PASS_SCRAP", "REWORK_SCRAP"])
    results = []

    def scrap_one(idempotency_key):
        from django.db import close_old_connections
        close_old_connections()
        try:
            results.append(_record(operator, job, station, "scrap", 1, scrap, idempotency_key))
        except Exception as exc:  # noqa: BLE001
            results.append(exc)
        finally:
            connection.close()

    threads = [threading.Thread(target=scrap_one, args=(key(),)) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)
        assert not thread.is_alive()
    assert len(results) == 2
    assert sum(1 for result in results if not isinstance(result, Exception)) == 1
    assert any(isinstance(result, ApiError)
               and result.get_codes() == "disposition_exceeds_available" for result in results)
    assert JobQuality.objects.get(job=job).first_pass_scrap == 1
    assert JobState.objects.get(job=job).processed_total == 1


def post(client, path, body, idempotency_key=None):
    return client.post(path, body, format="json", HTTP_IDEMPOTENCY_KEY=idempotency_key or key())


def assert_error(response, status, code):
    assert response.status_code == status, response.content
    body = json.loads(response.content)
    assert body["error"]["code"] == code


@pytest.mark.django_db
def test_api_records_reads_and_enforces_roles(api_client, csrf_client, site, make_user):
    operator, operator_user, supervisor_user, station, job, _session = _running(
        site, make_user, "API", planned=10, explicit=True)
    scrap = _reason(site, "SCRAP", "DMG", ["FIRST_PASS_SCRAP", "REWORK_SCRAP"])
    hidden = _reason(site, "SCRAP", "HID", ["FIRST_PASS_SCRAP"], selectable=False)
    rework = _reason(site, "REWORK", "ASM", ["REWORK_REQUIRED"])
    reporting = make_user("rep-api", "reporting")
    administrator = make_user("adm-api", "administrator")
    body = {"workstation": str(station.pk), "job": str(job.pk), "quantity": 7,
            "occurred_at": "2026-12-09T10:30:00+00:00"}
    assert_error(post(api_client, "/api/v1/quality/first-pass-accepted/", body), 401,
                 "not_authenticated")
    api_client.force_login(reporting)
    assert_error(post(api_client, "/api/v1/quality/first-pass-accepted/", body), 403,
                 "permission_denied")
    assert_error(api_client.get(f"/api/v1/jobs/{job.pk}/quality/"), 403, "permission_denied")
    assert_error(api_client.get("/api/v1/quality/summary/"), 403, "permission_denied")

    api_client.force_login(operator_user)
    assert_error(api_client.get("/api/v1/quality/summary/"), 403, "permission_denied")
    assert_error(post(api_client, "/api/v1/quality/scrap/", {
        "workstation": str(station.pk), "job": str(job.pk), "quantity": 1, "reason": str(hidden.pk),
    }), 403, "reason_not_permitted")
    created = post(api_client, "/api/v1/quality/first-pass-accepted/", body)
    assert created.status_code == 201, created.content
    assert created.json()["quality"]["first_pass_good"] == 7
    assert created.json()["quality"]["unclassified"] == 3
    shared = key()
    scrap_body = {"workstation": str(station.pk), "job": str(job.pk), "quantity": 1,
                  "reason": str(scrap.pk), "notes": "chipped",
                  "occurred_at": "2026-12-09T10:30:00+00:00"}
    first = post(api_client, "/api/v1/quality/scrap/", scrap_body, shared)
    second = post(api_client, "/api/v1/quality/scrap/", scrap_body, shared)
    assert first.status_code == 201, first.content
    assert second.status_code == 200, second.content
    assert second["Idempotent-Replayed"] == "true"
    assert second.json()["events"][0]["id"] == first.json()["events"][0]["id"]
    assert JobQuality.objects.get(job=job).first_pass_scrap == 1
    changed = dict(scrap_body, quantity=2)
    assert_error(post(api_client, "/api/v1/quality/scrap/", changed, shared), 409,
                 "idempotency_conflict")
    post(api_client, "/api/v1/quality/rework-required/", {
        "workstation": str(station.pk), "job": str(job.pk), "quantity": 2, "reason": str(rework.pk),
        "occurred_at": "2026-12-09T10:30:00+00:00",
    })
    status = api_client.get(f"/api/v1/jobs/{job.pk}/quality/").json()
    assert status["processed"] == 10
    assert status["rework_unresolved"] == 2
    assert status["rework_rate"] == {"numerator": 2, "denominator": 10}
    history = api_client.get(f"/api/v1/jobs/{job.pk}/quality/events/").json()
    assert history["count"] == 3
    assert history["results"][0]["notes"] in {"", "chipped"}
    assert history["results"][0]["sequence"] >= history["results"][-1]["sequence"]
    reasons = api_client.get("/api/v1/quality/reasons/?disposition=FIRST_PASS_SCRAP").json()
    assert {row["code"] for row in reasons["results"]} == {"DMG"}

    api_client.force_login(supervisor_user)
    summary = api_client.get("/api/v1/quality/summary/").json()
    assert summary["processed"] == 10
    assert summary["first_pass_good"] == 7
    assert summary["scrap"] == 1
    assert summary["first_pass_yield"] == {"numerator": 7, "denominator": 10}
    assert any(row["code"] == "DMG" and row["quantity"] == 1 for row in summary["by_reason"])
    filtered = api_client.get(f"/api/v1/quality/summary/?reason={scrap.pk}").json()
    assert filtered["processed"] == 10
    assert filtered["scrap"] == 1
    assert filtered["first_pass_good"] == 0
    window = api_client.get("/api/v1/quality/summary/?from=2026-12-09T10:20:00Z").json()
    assert window["processed"] == 0
    assert window["first_pass_yield"] is None
    assert "dispositions_exceed_processed" in window["flags"]
    by_station = api_client.get(
        f"/api/v1/quality/summary/?workstation={station.pk}&job={job.pk}"
        f"&product={job.product_id}&operation={job.operation_id}").json()
    assert by_station["processed"] == 10

    api_client.force_login(administrator)
    assert_error(post(api_client, "/api/v1/quality/scrap/", {
        "workstation": str(station.pk), "job": str(job.pk), "quantity": 1,
        "reason": str(hidden.pk), "occurred_at": "2026-12-09T10:31:00+00:00",
    }), 409, "disposition_exceeds_available")

    csrf_client.force_login(operator_user)
    assert_error(post(csrf_client, "/api/v1/quality/scrap/", scrap_body), 403, "permission_denied")


@pytest.mark.django_db
def test_inactive_reason_and_inactive_station_are_rejected(site, make_user):
    operator, _, _, station, job, _session = _running(site, make_user, "OFF", planned=2)
    scrap = _reason(site, "SCRAP", "DMG", ["FIRST_PASS_SCRAP", "REWORK_SCRAP"])
    scrap.is_active = False
    scrap.save(update_fields=["is_active"])
    with pytest.raises(ApiError) as inactive:
        _record(operator, job, station, "scrap", 1, scrap)
    assert inactive.value.get_codes() == "not_found"
    station.is_active = False
    station.save(update_fields=["is_active"])
    scrap.is_active = True
    scrap.save(update_fields=["is_active"])
    with pytest.raises(ApiError) as closed:
        _record(operator, job, station, "scrap", 1, scrap)
    assert closed.value.get_codes() == "not_found"


@pytest.mark.django_db
def test_summary_groups_every_disposition_quantity(site, make_user):
    operator, _, supervisor_user, station, job, _session = _running(
        site, make_user, "SUM", planned=6)
    scrap = _reason(site, "SCRAP", "DMG", ["FIRST_PASS_SCRAP", "REWORK_SCRAP"])
    other = _reason(site, "SCRAP", "OTH", ["FIRST_PASS_SCRAP", "REWORK_SCRAP"])
    _record(operator, job, station, "scrap", 2, scrap)
    _record(operator, job, station, "scrap", 1, other)
    from rest_framework.test import APIClient
    client = APIClient()
    client.force_login(supervisor_user)
    body = client.get("/api/v1/quality/summary/").json()
    assert body["scrap"] == 3
    assert body["scrap_rate"] == {"numerator": 3, "denominator": 6}
    assert sum(row["quantity"] for row in body["by_reason"]) == 3
    assert ProductionEvent.objects.filter(job=job, quantity_category="FIRST_PASS_SCRAP").aggregate(
        total=Sum("quantity"))["total"] == 3


@pytest.mark.django_db
def test_good_by_default_is_stamped_on_new_jobs_and_leaves_history_alone(site, make_user):
    from django.db import IntegrityError, transaction

    from apps.quality.models import QualityPolicy
    from apps.quality.policy import EXPLICIT, GOOD_BY_DEFAULT, select_policy

    operator, operator_user, supervisor_user, station, explicit_job, _session = _running(
        site, make_user, "GBD", planned=4, explicit=True)
    _record(operator, explicit_job, station, "first_pass_accepted", 3)
    assert account_of(explicit_job)["quality_definition"] == "FPY_V1"
    assert account_of(explicit_job)["first_pass_good"] == 3
    assert account_of(explicit_job)["unclassified"] == 1

    current, created = select_policy(GOOD_BY_DEFAULT)
    assert created is True
    assert current.code == GOOD_BY_DEFAULT
    again, again_created = select_policy(GOOD_BY_DEFAULT)
    assert again_created is False
    assert again.pk == current.pk
    explicit_job.refresh_from_db()
    assert explicit_job.quality_policy.code == EXPLICIT
    assert account_of(explicit_job)["first_pass_good"] == 3
    assert account_of(explicit_job)["quality_definition"] == "FPY_V1"

    later = create_job(
        actor=Actor(supervisor_user), idempotency_key=key(), site_id=site.pk,
        job_number="JOB-GBD-NEW", product_id=explicit_job.product_id,
        operation_id=explicit_job.operation_id, station_id=station.pk,
        quantity_mode="BATCH", planned_quantity=4).job
    assert later.quality_policy_id == current.pk
    assert later.quality_policy.code == GOOD_BY_DEFAULT
    started = start_job(actor=operator, idempotency_key=key(), job_id=later.pk,
                        station_id=station.pk, now=NOW)
    record_quantity(actor=operator, idempotency_key=key(), session_id=started.session.pk,
                    method="ADDITIONAL", value=4, now=NOW)
    scrap = _reason(site, "SCRAP", "DMG2", ["FIRST_PASS_SCRAP", "REWORK_SCRAP"])
    rework = _reason(site, "REWORK", "ASM2", ["REWORK_REQUIRED"])
    _record(operator, later, station, "scrap", 1, scrap)
    _record(operator, later, station, "rework_required", 1, rework)
    _record(operator, later, station, "rework_accepted", 1)
    with pytest.raises(ApiError) as other:
        _record(operator, explicit_job, station, "rework_completed", 1, rework)
    assert other.value.get_codes() == "policy_command_not_permitted"
    with pytest.raises(ApiError) as over:
        _record(operator, later, station, "rework_completed", 3, rework)
    assert over.value.get_codes() == "disposition_exceeds_available"

    row = JobQuality.objects.get(job=later)
    assert row.processed_total == 4
    assert row.first_pass_good == 0
    assert (row.rework_required, row.rework_accepted, row.first_pass_scrap) == (1, 1, 1)
    body = account_of(later)
    assert body["quality_policy"] == GOOD_BY_DEFAULT
    assert body["quality_definition"] == "GOOD_BY_DEFAULT_V1"
    assert body["first_pass_good"] == 2
    assert body["final_good"] == 3
    assert body["successfully_reworked"] == 1
    assert body["unclassified"] == 0
    assert body["first_pass_yield"] == {"numerator": 2, "denominator": 4}
    assert body["final_yield"] == {"numerator": 3, "denominator": 4}
    stored = ProductionEvent.objects.get(job=later, quantity_category="REWORK_ACCEPTED")
    assert stored.payload["quality_policy"] == GOOD_BY_DEFAULT
    assert stored.event_type == "REWORK_RECORDED"
    assert ProductionEvent.objects.filter(job=later, event_type="FIRST_PASS_ACCEPTED").count() == 0

    JobQuality.objects.filter(job=later).delete()
    report = rebuild_projections()
    assert report.trusted
    rebuilt = JobQuality.objects.get(job=later)
    assert (rebuilt.rework_required, rebuilt.rework_accepted, rebuilt.first_pass_good,
            rebuilt.first_pass_scrap) == (1, 1, 0, 1)

    explicit_job.quality_policy = current
    with pytest.raises(IntegrityError, match="cannot change"), transaction.atomic():
        explicit_job.save()
    current.version = "FPY_V1"
    with pytest.raises(IntegrityError, match="append-only"), transaction.atomic():
        current.save()

    from rest_framework.test import APIClient
    client = APIClient()
    client.force_login(operator_user)
    assert_error(client.post("/api/v1/quality/policy/", {"code": EXPLICIT}, format="json"),
                 403, "permission_denied")
    client.force_login(supervisor_user)
    chosen = client.post("/api/v1/quality/policy/", {"code": EXPLICIT}, format="json")
    assert chosen.status_code == 201, chosen.content
    assert chosen.json()["code"] == EXPLICIT
    listing = client.get("/api/v1/quality/policy/").json()
    assert listing["current"]["code"] == EXPLICIT
    assert {row["code"] for row in listing["policies"]} >= {EXPLICIT, GOOD_BY_DEFAULT}
    later.refresh_from_db()
    assert later.quality_policy.code == GOOD_BY_DEFAULT

    summary = client.get("/api/v1/quality/summary/").json()
    assert summary["mixed_policies"] is True
    assert "first_pass_yield" not in summary
    by_code = {section["quality_policy"]: section for section in summary["policies"]}
    assert by_code[EXPLICIT]["first_pass_good"] == 3
    assert by_code[EXPLICIT]["quality_definition"] == "FPY_V1"
    assert by_code[GOOD_BY_DEFAULT]["first_pass_good"] == 2
    assert by_code[GOOD_BY_DEFAULT]["final_good"] == 3
    assert by_code[GOOD_BY_DEFAULT]["processed"] == 4
    assert QualityPolicy.objects.filter(code=EXPLICIT).count() >= 2


@pytest.mark.django_db
def test_quality_summary_counts_mixed_legacy_and_one_step_rework(site, make_user):
    from rest_framework.test import APIClient

    from apps.quality.policy import GOOD_BY_DEFAULT, select_policy

    select_policy(GOOD_BY_DEFAULT)
    operator, _operator_user, supervisor_user, station, job, _session = _running(
        site, make_user, "MIX", planned=10)
    rework = _reason(site, "REWORK", "ASMX", ["REWORK_REQUIRED"])
    _record(operator, job, station, "rework_required", 2, rework)
    _record(operator, job, station, "rework_accepted", 1)
    _record(operator, job, station, "rework_completed", 2, rework)
    projected = account_of(job)
    assert projected["rework_required"] == 4
    assert projected["rework_accepted"] == 3
    assert "rework_outcomes_exceed_rework_required" not in projected["flags"]

    client = APIClient()
    client.force_login(supervisor_user)
    summary_body = client.get("/api/v1/quality/summary/", {"job": str(job.pk)}).json()
    assert summary_body["rework_required"] == 4
    assert summary_body["rework_accepted"] == 3
    assert "rework_outcomes_exceed_rework_required" not in summary_body["flags"]
