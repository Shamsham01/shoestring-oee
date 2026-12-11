from django.urls import path

from . import views

urlpatterns = [
    path("participation/suggested-shift/", views.SuggestedShiftView.as_view(),
         name="participation-suggested-shift"),
    path("participation/start/", views.StartShiftView.as_view(), name="participation-start"),
    path("participation/join/", views.JoinJobView.as_view(), name="participation-join"),
    path("participation/leave/", views.LeaveJobView.as_view(), name="participation-leave"),
    path("participation/end/", views.EndShiftView.as_view(), name="participation-end"),
    path("participation/reconcile/", views.ReconcileView.as_view(), name="participation-reconcile"),
    path("participation/coverage/", views.CoverageView.as_view(), name="participation-coverage"),
    path("participation/labour/", views.LabourView.as_view(), name="participation-labour"),
    path("participation/attribution/", views.AttributionView.as_view(),
         name="participation-attribution"),
]
