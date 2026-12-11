from django.urls import path

from . import views

urlpatterns = [
    path("export/home/", views.HomeExportView.as_view(), name="export-home"),
    path("export/charts/", views.ChartsExportView.as_view(), name="export-charts"),
    path("export/events/", views.EventsExportView.as_view(), name="export-events"),
]
