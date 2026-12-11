from django.urls import path

from . import views

urlpatterns = [
    path("oee/workstations/<uuid:station_id>/", views.WorkstationPeriodView.as_view(),
         name="oee-workstation"),
    path("oee/jobs/<uuid:job_id>/", views.JobRunView.as_view(), name="oee-job"),
]
