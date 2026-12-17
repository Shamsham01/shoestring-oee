from django.urls import include, path
from drf_spectacular.views import SpectacularJSONAPIView, SpectacularSwaggerView

from apps.accounts.views import SystemStatusView

from . import views

urlpatterns = [
    path("health/", views.health, name="health"),
    path("auth/", include("apps.accounts.urls")),
    path("", include("apps.jobs.urls")),
    path("", include("apps.quality.urls")),
    path("", include("apps.catalogue.urls")),
    path("", include("apps.calendar.urls")),
    path("", include("apps.participation.urls")),
    path("", include("apps.standards.urls")),
    path("", include("apps.orders.urls")),
    path("", include("apps.oee.urls")),
    path("", include("apps.reporting.urls")),
    path("", include("apps.masterdata.urls")),
    path("", include("apps.notifications.urls")),
    path("", include("apps.manning.urls")),
    path("system/status/", SystemStatusView.as_view(), name="system-status"),
    path("schema/", SpectacularJSONAPIView.as_view(), name="schema"),
    path("docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="api-docs"),
]
