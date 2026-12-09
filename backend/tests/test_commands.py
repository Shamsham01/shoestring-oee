"""Operational management commands."""

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError

from apps.masterdata.models import ReasonCode, Site

from .conftest import TEST_PASSWORD


@pytest.mark.django_db
def test_create_user_reads_password_from_environment(monkeypatch):
    monkeypatch.setenv("NEW_USER_PASSWORD", TEST_PASSWORD)
    call_command("create_user", "sup1", "--role", "supervisor", "--role", "reporting",
                 "--password-env", "NEW_USER_PASSWORD")
    user = get_user_model().objects.get(username="sup1")
    assert user.check_password(TEST_PASSWORD)
    assert sorted(user.groups.values_list("name", flat=True)) == ["reporting", "supervisor"]


@pytest.mark.django_db
def test_create_user_rejects_weak_password_without_creating_user(monkeypatch):
    monkeypatch.setenv("NEW_USER_PASSWORD", "1234")
    with pytest.raises(CommandError):
        call_command("create_user", "weak", "--role", "operator",
                     "--password-env", "NEW_USER_PASSWORD")
    assert not get_user_model().objects.filter(username="weak").exists()


@pytest.mark.django_db
def test_create_user_requires_password_variable_to_be_set(monkeypatch):
    monkeypatch.delenv("MISSING_PASSWORD", raising=False)
    with pytest.raises(CommandError, match="MISSING_PASSWORD"):
        call_command("create_user", "x", "--role", "operator", "--password-env", "MISSING_PASSWORD")


@pytest.mark.django_db
def test_load_example_site_is_idempotent():
    call_command("load_example_site")
    counts = (Site.objects.count(), ReasonCode.objects.count())
    call_command("load_example_site")
    assert (Site.objects.count(), ReasonCode.objects.count()) == counts
    assert Site.objects.get().name == "Example Site"
