"""Django settings for Shoestring OEE.

All deployment-specific values come from environment variables. There are no
built-in secrets: the backend refuses to start without DJANGO_SECRET_KEY and
POSTGRES_PASSWORD.
"""

import os
from decimal import Decimal, InvalidOperation
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent

VERSION = "0.1.0.dev0"


def env(name, default=None, required=False):
    value = os.environ.get(name, default)
    if required and not value:
        raise ImproperlyConfigured(f"Environment variable {name} is required")
    return value


def env_bool(name, default=False):
    value = os.environ.get(name)
    if value is None or value == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def env_list(name, default=""):
    return [item.strip() for item in env(name, default).split(",") if item.strip()]


def env_int(name, default):
    value = env(name, "") or str(default)
    try:
        number = int(value)
    except ValueError:
        raise ImproperlyConfigured(f"{name} must be a whole number, got {value!r}") from None
    if number < 1:
        raise ImproperlyConfigured(f"{name} must be at least 1, got {number}")
    return number


DEBUG = env_bool("DJANGO_DEBUG", False)
SECRET_KEY = env("DJANGO_SECRET_KEY", required=True)
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1")
CSRF_TRUSTED_ORIGINS = env_list("DJANGO_CSRF_TRUSTED_ORIGINS", "")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "drf_spectacular",
    "drf_spectacular_sidecar",
    "apps.core",
    "apps.accounts",
    "apps.masterdata",
    "apps.catalogue",
    "apps.calendar",
    "apps.orders",
    "apps.jobs",
    "apps.participation",
    "apps.events",
    "apps.downtime",
    "apps.quality",
    "apps.standards",
    "apps.oee",
    "apps.reporting",
    "apps.notifications",
    "apps.manning",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "shoestring_oee.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        # Searched before installed apps, so these files override Django admin.
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "shoestring_oee.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "HOST": env("POSTGRES_HOST", "db"),
        "PORT": env("POSTGRES_PORT", "5432"),
        "NAME": env("POSTGRES_DB", "shoestring_oee"),
        "USER": env("POSTGRES_USER", "shoestring_oee"),
        "PASSWORD": env("POSTGRES_PASSWORD", required=True),
        "CONN_MAX_AGE": int(env("POSTGRES_CONN_MAX_AGE", "60")),
        "CONN_HEALTH_CHECKS": True,
        "OPTIONS": {"connect_timeout": int(env("POSTGRES_CONNECT_TIMEOUT", "5"))},
    }
}

# PostgreSQL role names that apply_db_privileges grants to. The connection above
# uses the runtime role in production; the migrate service connects as the migrator.
DB_APP_USER = env("DB_APP_USER", "shoestring_app")
DB_REPORTING_USER = env("DB_REPORTING_USER", "shoestring_reporting")

# Safeguards against mistyped production quantities (docs/09 section 3.2), passed to
# the production engine as QuantityLimits by apps.jobs.limits.production_limits().
PRODUCTION_MAX_QUANTITY_PER_ENTRY = env_int("PRODUCTION_MAX_QUANTITY_PER_ENTRY", 1_000_000)
PRODUCTION_MAX_JOB_TOTAL = env_int("PRODUCTION_MAX_JOB_TOTAL", 100_000_000)
if PRODUCTION_MAX_QUANTITY_PER_ENTRY > PRODUCTION_MAX_JOB_TOTAL:
    raise ImproperlyConfigured(
        "PRODUCTION_MAX_QUANTITY_PER_ENTRY cannot exceed PRODUCTION_MAX_JOB_TOTAL")

# Who may create jobs. Operators are included on purpose (decision 11, 11 Dec 2026):
# the owner decided operators add jobs from a scan. Reporting stays refused.
# Changing this set is a code change. An environment value cannot add a role
# that is not listed here.
_JOB_CREATION_PERMITTED = ("operator", "supervisor", "administrator")


def job_creation_roles(value):
    roles = tuple(part.strip() for part in value.split(",") if part.strip())
    if not roles or any(role not in _JOB_CREATION_PERMITTED for role in roles):
        raise ImproperlyConfigured(
            "JOB_CREATION_ROLES must list only operator, supervisor and administrator "
            f"(got {value!r}).")
    return roles


JOB_CREATION_ROLES = job_creation_roles(
    env("JOB_CREATION_ROLES", "operator,supervisor,administrator"))

# Target Learning (docs/04 section 4.4, docs/15 M5). The first standard for a
# scope activates automatically at LEARNING_MIN_OBSERVATIONS valid observations.
# Later recalibration proposals use manual supervisor approval.
_LEARNING_STATISTICS = ("median", "mean")
LEARNING_STATISTIC = env("LEARNING_STATISTIC", "median")
if LEARNING_STATISTIC not in _LEARNING_STATISTICS:
    raise ImproperlyConfigured(
        "LEARNING_STATISTIC must be median or mean "
        f"(got {LEARNING_STATISTIC!r}).")
if env("LEARNING_APPROVAL_POLICY", "MANUAL") != "MANUAL":
    raise ImproperlyConfigured(
        "LEARNING_APPROVAL_POLICY must be MANUAL. Automatic approval is not enabled.")
LEARNING_APPROVAL_POLICY = "MANUAL"
if env("LEARNING_OUTLIER_METHOD", "mad") != "mad":
    raise ImproperlyConfigured(
        "LEARNING_OUTLIER_METHOD must be mad. Other methods are not enabled.")
LEARNING_OUTLIER_METHOD = "mad"
LEARNING_MIN_OBSERVATIONS = env_int("LEARNING_MIN_OBSERVATIONS", 10)
LEARNING_ROLLING_SAMPLE_SIZE = env_int("LEARNING_ROLLING_SAMPLE_SIZE", 20)
LEARNING_OUTLIER_K = env_int("LEARNING_OUTLIER_K", 3)
LEARNING_OUTLIER_MIN_SAMPLE = env_int("LEARNING_OUTLIER_MIN_SAMPLE", 4)
LEARNING_MIN_QUANTITY = env_int("LEARNING_MIN_QUANTITY", 1)


def _env_non_negative_int(name, default):
    value = env(name, "") or str(default)
    try:
        number = int(value)
    except ValueError:
        raise ImproperlyConfigured(f"{name} must be a whole number, got {value!r}") from None
    if number < 0:
        raise ImproperlyConfigured(f"{name} must be zero or more, got {number}")
    return number


def _env_optional_decimal(name):
    raw = env(name, "") or ""
    if raw == "":
        return None
    try:
        number = Decimal(raw)
    except InvalidOperation:
        raise ImproperlyConfigured(f"{name} must be a decimal, got {raw!r}") from None
    if number < 0:
        raise ImproperlyConfigured(f"{name} must be zero or more, got {number}")
    return number


# In-app notifications that were read, resolved or closed as stale are deleted once
# they are older than this many days (0 keeps them forever). Unread open alerts stay.
NOTIFICATION_RETENTION_DAYS = _env_non_negative_int("NOTIFICATION_RETENTION_DAYS", 90)

# 0 means no day limit. The rolling sample size still limits the statistic.
LEARNING_WINDOW_DAYS = _env_non_negative_int("LEARNING_WINDOW_DAYS", 0)
# 0 means any unassigned pause in the window flags the observation.
LEARNING_UNASSIGNED_DOWNTIME_FRACTION = _env_optional_decimal(
    "LEARNING_UNASSIGNED_DOWNTIME_FRACTION")
if LEARNING_UNASSIGNED_DOWNTIME_FRACTION is None:
    LEARNING_UNASSIGNED_DOWNTIME_FRACTION = Decimal(0)
# Empty means the coefficient-of-variation gate is off. No default threshold
# is invented.
LEARNING_MAX_CV_FOR_PROPOSAL = _env_optional_decimal("LEARNING_MAX_CV_FOR_PROPOSAL")

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-gb"
# Storage is always UTC; each Site carries its own IANA time zone for shift logic and display.
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_URL = "/media/"
MEDIA_ROOT = Path(env("MEDIA_ROOT", str(BASE_DIR / "media")))
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}
if DEBUG:
    STORAGES["staticfiles"] = {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"
    }

# The SPA and API share one origin behind the frontend reverse proxy, so CORS is
# deliberately not enabled. The browser therefore blocks cross-origin API calls.
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_AGE = int(env("DJANGO_SESSION_COOKIE_AGE", str(12 * 60 * 60)))
SESSION_COOKIE_SECURE = env_bool("DJANGO_SECURE_COOKIES", False)
CSRF_COOKIE_SECURE = SESSION_COOKIE_SECURE
CSRF_COOKIE_SAMESITE = "Lax"
# The SPA reads the CSRF token from this cookie and echoes it in X-CSRFToken.
CSRF_COOKIE_HTTPONLY = False
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"
if env_bool("DJANGO_BEHIND_TLS_PROXY", False):
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# Catalogue CSV is streamed, then rejected above this size by the import itself.
DATA_UPLOAD_MAX_MEMORY_SIZE = 32 * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 32 * 1024 * 1024

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "apps.accounts.authentication.SessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "EXCEPTION_HANDLER": "apps.core.errors.api_exception_handler",
    "DEFAULT_THROTTLE_RATES": {
        "login": env("DJANGO_LOGIN_THROTTLE", "10/min"),
        "commands": env("DJANGO_COMMAND_THROTTLE", "120/min"),
    },
    "UNAUTHENTICATED_USER": "django.contrib.auth.models.AnonymousUser",
}

SPECTACULAR_SETTINGS = {
    "TITLE": "Shoestring OEE API",
    "DESCRIPTION": "Versioned REST API for Shoestring OEE. All endpoints except health and "
    "login require an authenticated session.",
    "VERSION": "v1",
    "SERVE_INCLUDE_SCHEMA": False,
    "SERVE_PERMISSIONS": ["rest_framework.permissions.IsAuthenticated"],
    "SWAGGER_UI_DIST": "SIDECAR",
    "SWAGGER_UI_FAVICON_HREF": "SIDECAR",
    "REDOC_DIST": "SIDECAR",
    "COMPONENT_SPLIT_REQUEST": True,
}

# Optional read-only token for Power BI Web.Contents and other scheduled extract
# clients. Blank disables token auth; export URLs still require a supervisor session.
EXPORT_API_TOKEN = env("EXPORT_API_TOKEN", "")

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"plain": {"format": "%(asctime)s %(levelname)s %(name)s %(message)s"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "plain"}},
    "root": {"handlers": ["console"], "level": env("DJANGO_LOG_LEVEL", "INFO")},
}
