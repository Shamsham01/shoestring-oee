from django.urls import path

from . import views

urlpatterns = [
    path("reporting/labour/", views.LabourReportView.as_view(), name="reporting-labour"),
    path("reporting/labour/export.csv", views.LabourReportView.as_view(export_csv=True),
         name="reporting-labour-csv"),
    path("export/home/", views.HomeExportView.as_view(), name="export-home"),
    path("export/charts/", views.ChartsExportView.as_view(), name="export-charts"),
    path("export/events/", views.EventsExportView.as_view(), name="export-events"),
    path("export/stations/", views.StationsExportView.as_view(), name="export-stations"),
    path("export/products/", views.ProductsExportView.as_view(), name="export-products"),
    path("export/reasons/", views.ReasonsExportView.as_view(), name="export-reasons"),
    path("export/jobs/", views.JobsExportView.as_view(), name="export-jobs"),
]
