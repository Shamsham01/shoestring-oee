from django.urls import path

from . import views

urlpatterns = [
    path("quality/first-pass-accepted/", views.FirstPassAcceptedView.as_view(),
         name="quality-first-pass-accepted"),
    path("quality/scrap/", views.ScrapView.as_view(), name="quality-scrap"),
    path("quality/rework-required/", views.ReworkRequiredView.as_view(),
         name="quality-rework-required"),
    path("quality/rework-accepted/", views.ReworkAcceptedView.as_view(),
         name="quality-rework-accepted"),
    path("quality/rework-scrap/", views.ReworkScrapView.as_view(), name="quality-rework-scrap"),
    path("quality/rework-completed/", views.ReworkCompletedView.as_view(),
         name="quality-rework-completed"),
    path("quality/policy/", views.QualityPolicyView.as_view(), name="quality-policy"),
    path("quality/reasons/", views.QualityReasonListView.as_view(), name="quality-reasons"),
    path("quality/summary/", views.QualitySummaryView.as_view(), name="quality-summary"),
    path("jobs/<uuid:job_id>/quality/", views.JobQualityView.as_view(), name="job-quality"),
    path("jobs/<uuid:job_id>/quality/events/", views.JobQualityHistoryView.as_view(),
         name="job-quality-events"),
    path("jobs/<uuid:job_id>/scrap/<uuid:event_id>/reason/",
         views.ScrapReasonCorrectionView.as_view(), name="job-scrap-reason"),
]
