# ruff: noqa: F811
"""Fewer SD-card writes: change-only alert updates, the stale cutoff and retention."""

from datetime import timedelta
from io import StringIO

import pytest
from django.core.management import call_command
from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.notifications.idle_alerts import STALE_AFTER_DAYS, detect, purge_notifications
from apps.notifications.models import Notification

from .test_notifications import NOW, org  # noqa: F401  (fixture re-export)

pytestmark = pytest.mark.django_db


def _versions():
    """ctid changes whenever PostgreSQL writes a new row version."""

    with connection.cursor() as cursor:
        cursor.execute("SELECT id, ctid::text FROM notifications_notification")
        return dict(cursor.fetchall())


def _writes(queries):
    return [q["sql"] for q in queries.captured_queries
            if q["sql"].lstrip().upper().startswith(("UPDATE", "INSERT", "DELETE"))]


def test_a_repeat_pass_with_nothing_changed_writes_nothing(org):
    station = org["stations"]["SA"]
    later = NOW.replace(hour=17)  # shifts ended: everything escalated already
    detect(now=later, station_ids=[station.id])
    before = _versions()
    assert before
    with CaptureQueriesContext(connection) as queries:
        stats = detect(now=later + timedelta(minutes=1), station_ids=[station.id])
    assert stats["created"] == stats["updated"] == stats["resolved"] == stats["stale"] == 0
    assert _writes(queries) == []
    assert _versions() == before


def test_only_rows_whose_values_changed_are_written(org):
    station = org["stations"]["SA"]
    detect(now=NOW, station_ids=[station.id])
    before = _versions()
    grown = {r.id: r.unexplained_seconds
             for r in Notification.objects.filter(gap_date=NOW.date())}
    stats = detect(now=NOW + timedelta(minutes=30), station_ids=[station.id])
    after = _versions()
    assert stats["updated"] >= 1
    # Today's ongoing gap grew, so its rows were rewritten.
    changed = [pk for pk, seconds in grown.items()
               if Notification.objects.get(pk=pk).unexplained_seconds != seconds]
    assert changed and all(after[pk] != before[pk] for pk in changed)
    unchanged = [pk for pk in grown if pk not in changed]
    assert all(after[pk] == before[pk] for pk in unchanged)
    # Yesterday's finished gap did not change, so its rows were left alone.
    yesterday = [r.id for r in Notification.objects.filter(gap_date=NOW.date() - timedelta(days=1))]
    assert yesterday and all(after[pk] == before[pk] for pk in yesterday)


def test_alerts_older_than_the_cutoff_are_closed_as_stale_once(api_client, org):
    from .test_production_api import login

    station = org["stations"]["SA"]
    detect(now=NOW, station_ids=[station.id])
    rows = Notification.objects.filter(workstation=station)
    old_day = NOW.date() - timedelta(days=STALE_AFTER_DAYS)
    rows.update(gap_date=old_day)
    stats = detect(now=NOW, station_ids=[station.id])
    assert stats["stale"] == rows.count()
    for row in rows:
        row.refresh_from_db()
        assert row.stale_at == NOW and row.resolved_at is None  # still unexplained

    # Closed once: the next pass does not touch them again.
    versions = _versions()
    assert detect(now=NOW + timedelta(minutes=1), station_ids=[station.id])["stale"] == 0
    assert _versions() == versions

    # They leave the bell count and the Home card ...
    login(api_client, org["sup"])
    assert api_client.get("/api/v1/notifications/").json()["unread_count"] == 0
    assert api_client.get("/api/v1/notifications/attention/").json()["count"] == 0
    # ... but the gap stays visible and unexplained in the supervisor queue.
    queue = api_client.get("/api/v1/interruptions/unexplained/",
                           {"date": old_day.isoformat(), "scope": "all"}).json()
    assert any(r["workstation"]["code"] == "SA" for r in queue["results"])


def test_alerts_inside_the_cutoff_are_not_stale(org):
    station = org["stations"]["SA"]
    detect(now=NOW, station_ids=[station.id])
    Notification.objects.update(gap_date=NOW.date() - timedelta(days=STALE_AFTER_DAYS - 1))
    assert detect(now=NOW, station_ids=[station.id])["stale"] == 0
    assert not Notification.objects.filter(stale_at__isnull=False).exists()


def test_a_request_refresh_does_not_close_alerts_as_stale(org):
    from apps.notifications.idle_alerts import refresh_station

    station = org["stations"]["SA"]
    detect(now=NOW, station_ids=[station.id])
    refresh_station(station.id)  # wall clock is months after NOW
    assert not Notification.objects.filter(stale_at__isnull=False).exists()


def _age(row, days):
    Notification.objects.filter(pk=row.pk).update(created_at=NOW - timedelta(days=days))


def test_retention_purges_only_old_read_resolved_or_stale_notifications(org, settings):
    station = org["stations"]["SA"]
    detect(now=NOW, station_ids=[station.id])
    rows = list(Notification.objects.order_by("created_at", "id"))
    assert len(rows) >= 3
    old_read, old_unread, recent_read = rows[0], rows[1], rows[2]
    Notification.objects.filter(pk=old_read.pk).update(read_at=NOW)
    Notification.objects.filter(pk=recent_read.pk).update(resolved_at=NOW)
    _age(old_read, 91)
    _age(old_unread, 400)
    _age(recent_read, 10)

    settings.NOTIFICATION_RETENTION_DAYS = 0
    assert purge_notifications(now=NOW) == 0

    settings.NOTIFICATION_RETENTION_DAYS = 90
    assert purge_notifications(now=NOW) == 1
    assert not Notification.objects.filter(pk=old_read.pk).exists()
    assert Notification.objects.filter(pk=old_unread.pk).exists()  # unread and open: kept
    assert Notification.objects.filter(pk=recent_read.pk).exists()

    settings.NOTIFICATION_RETENTION_DAYS = 5
    assert purge_notifications(now=NOW) == 1
    assert not Notification.objects.filter(pk=recent_read.pk).exists()


def test_purge_command_runs(org, monkeypatch):
    from apps.notifications.management.commands import detect_idle_alerts

    # The command drops old connections between passes, which would end the test transaction.
    monkeypatch.setattr(detect_idle_alerts, "close_old_connections", lambda: None)
    out = StringIO()
    call_command("detect_idle_alerts", "--purge", stdout=out)
    assert "purged" in out.getvalue()
