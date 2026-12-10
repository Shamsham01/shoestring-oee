from django.urls import path

from . import downtime_views, views

urlpatterns = [
    path("products/", views.ProductListView.as_view(), name="products"),
    path("products/lookup/", views.ProductLookupView.as_view(), name="product-lookup"),
    path("operations/", views.OperationListView.as_view(), name="operations"),
    path("operations/lookup/", views.OperationLookupView.as_view(), name="operation-lookup"),
    path("stations/", views.StationListView.as_view(), name="stations"),
    path("stations/<uuid:station_id>/", views.StationDetailView.as_view(), name="station-detail"),
    path("jobs/", views.JobListCreateView.as_view(), name="jobs"),
    path("jobs/lookup/", views.JobLookupView.as_view(), name="job-lookup"),
    path("jobs/<uuid:job_id>/", views.JobDetailView.as_view(), name="job-detail"),
    path("jobs/<uuid:job_id>/planned-quantity/", views.JobPlanRevisionView.as_view(),
         name="job-planned-quantity"),
    path("jobs/<uuid:job_id>/events/", views.JobEventListView.as_view(), name="job-events"),
    path("jobs/<uuid:job_id>/time/", downtime_views.JobTimeView.as_view(), name="job-time"),
    path("stations/<uuid:station_id>/time/", downtime_views.WorkstationTimeView.as_view(),
         name="station-time"),
    path("interruptions/", downtime_views.InterruptionListView.as_view(), name="interruptions"),
    path("interruptions/summary/", downtime_views.InterruptionSummaryView.as_view(),
         name="interruption-summary"),
    path("reason-codes/", views.ReasonCodeListView.as_view(), name="reason-codes"),
    path("production/start/", views.StartView.as_view(), name="production-start"),
    path("production/pause/", views.PauseView.as_view(), name="production-pause"),
    path("production/pause-reason/", views.PauseReasonView.as_view(),
         name="production-pause-reason"),
    path("production/resume/", views.ResumeView.as_view(), name="production-resume"),
    path("production/suspend/", views.SuspendView.as_view(), name="production-suspend"),
    path("production/quantity/", views.QuantityView.as_view(), name="production-quantity"),
    path("production/complete/", views.CompleteView.as_view(), name="production-complete"),
]
