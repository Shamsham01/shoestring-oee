"""Django startup, PostgreSQL connectivity, migrations and secure settings."""

import os
import subprocess
import sys
from io import StringIO
from pathlib import Path

import pytest
from django.conf import settings
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.db import connection

BACKEND_DIR = Path(__file__).resolve().parents[1]


def test_database_is_postgresql(db):
    assert connection.vendor == "postgresql"
    with connection.cursor() as cursor:
        cursor.execute("SHOW server_version_num")
        assert int(cursor.fetchone()[0]) >= 160000


def test_no_missing_migrations(db):
    out = StringIO()
    call_command("makemigrations", "--check", "--dry-run", stdout=out)
    assert "No changes detected" in out.getvalue()


def test_migrations_created_roles_and_event_guard(db):
    assert set(Group.objects.values_list("name", flat=True)) >= {
        "operator", "supervisor", "administrator", "reporting"}
    with connection.cursor() as cursor:
        cursor.execute("SELECT tgname FROM pg_trigger WHERE tgrelid = "
                       "'events_productionevent'::regclass AND NOT tgisinternal")
        triggers = {row[0] for row in cursor.fetchall()}
    assert triggers == {
        "production_event_guard_row",
        "production_event_guard_truncate",
        "production_event_plan_revised",
    }


def test_system_checks_pass():
    call_command("check")


def test_secure_defaults():
    assert settings.DEBUG is False
    assert settings.SESSION_COOKIE_HTTPONLY is True
    assert settings.X_FRAME_OPTIONS == "DENY"
    assert "corsheaders" not in settings.INSTALLED_APPS
    assert "*" not in settings.ALLOWED_HOSTS
    assert settings.REST_FRAMEWORK["DEFAULT_PERMISSION_CLASSES"] == [
        "rest_framework.permissions.IsAuthenticated"]


@pytest.mark.parametrize("missing", ["DJANGO_SECRET_KEY", "POSTGRES_PASSWORD"])
def test_startup_refuses_missing_secrets(missing):
    env = {k: v for k, v in os.environ.items() if k != missing}
    result = subprocess.run(
        [sys.executable, "-c", "import django; django.setup()"],
        cwd=BACKEND_DIR, env={**env, "DJANGO_SETTINGS_MODULE": "shoestring_oee.settings"},
        capture_output=True, text=True,
    )
    assert result.returncode != 0
    assert f"Environment variable {missing} is required" in result.stderr
