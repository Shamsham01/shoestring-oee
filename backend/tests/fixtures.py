import uuid
from datetime import UTC, datetime

import pytest
from django.contrib.auth.models import Group, User
from django.db import connection
from rest_framework.test import APIClient

from apps.jobs.models import ProductionJob
from apps.masterdata import models as md

TEST_PASSWORD = "correct-horse-battery-staple-" + uuid.uuid4().hex[:8]


def _allow_flush_truncate(execute, sql, params, many, context):
    """Let Django's test-database flush TRUNCATE the guarded event table.

    The bypass is transaction-local (set_config(..., true)) and applies only to the
    TRUNCATE statements issued by ``flush`` between transactional tests.
    """
    if sql.lstrip().startswith('TRUNCATE "'):
        context["cursor"].execute(
            "SELECT set_config('shoestring_oee.allow_event_maintenance', 'on', true)"
        )
    return execute(sql, params, many, context)


@pytest.fixture(scope="session", autouse=True)
def flush_bypass():
    # Installed for the whole session so it is still present when pytest-django
    # flushes after transactional tests. Matches only flush's quoted TRUNCATE form.
    connection.execute_wrappers.append(_allow_flush_truncate)
    yield
    connection.execute_wrappers.remove(_allow_flush_truncate)


@pytest.fixture(autouse=True)
def plain_static_storage(settings):
    # The hashed-manifest storage needs collectstatic output, which exists in the image.
    settings.STORAGES = {**settings.STORAGES, "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"}}


@pytest.fixture
def make_user(db):
    def _make(username, *roles, superuser=False):
        user = User.objects.create_user(username=username, password=TEST_PASSWORD,
                                        is_superuser=superuser, is_staff=superuser)
        user.groups.set(Group.objects.filter(name__in=roles))
        return user

    return _make


@pytest.fixture
def api_client():
    return APIClient()


@pytest.fixture
def csrf_client():
    return APIClient(enforce_csrf_checks=True)


@pytest.fixture
def site(db):
    return md.Site.objects.create(code="test-site", name="Test Site", time_zone="UTC")


@pytest.fixture
def job(site):
    product = md.Product.objects.create(site=site, code="P1", name="Product 1")
    operation = md.Operation.objects.create(site=site, code="OP10", name="Op 10")
    cell = md.AssemblyCell.objects.create(site=site, code="C1", name="Cell 1")
    return ProductionJob.objects.create(site=site, job_number="J1", product=product,
                                        operation=operation, cell=cell,
                                        quantity_mode="BATCH", planned_quantity=10)


@pytest.fixture
def event_fields(site, job):
    def _fields(**overrides):
        fields = {
            "event_type": "QUANTITY_RECORDED",
            "occurred_at": datetime(2026, 12, 9, 8, 0, tzinfo=UTC),
            "source": "OPERATOR_UI",
            "site": site,
            "job": job,
            "product": job.product,
            "operation": job.operation,
            "cell": job.cell,
            "quantity": 5,
            "quantity_category": "PROCESSED",
        }
        fields.update(overrides)
        return fields

    return _fields
