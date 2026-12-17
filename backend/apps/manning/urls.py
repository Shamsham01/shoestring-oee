from django.urls import path

from . import views

urlpatterns = [
    path("manning/options/", views.ManningOptionsView.as_view(), name="manning-options"),
    path("manning/plans/", views.ManningPlansView.as_view(), name="manning-plans"),
    path("manning/plans/copy/", views.ManningCopyView.as_view(), name="manning-copy"),
    path("manning/plans/<uuid:plan_id>/", views.ManningPlanView.as_view(), name="manning-plan"),
    path("manning/assignments/", views.ManningAssignmentsView.as_view(),
         name="manning-assignments"),
    path("manning/assignments/<uuid:assignment_id>/", views.ManningAssignmentView.as_view(),
         name="manning-assignment"),
    path("manning/assignments/<uuid:assignment_id>/split/", views.ManningSplitView.as_view(),
         name="manning-split"),
    path("manning/live/", views.ManningLiveView.as_view(), name="manning-live"),
]
