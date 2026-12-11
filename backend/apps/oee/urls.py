from django.urls import path

from . import views

urlpatterns = [
    path("oee/workstations/<uuid:station_id>/", views.WorkstationPeriodView.as_view(),
         name="oee-workstation"),
    path("oee/jobs/<uuid:job_id>/", views.JobRunView.as_view(), name="oee-job"),
    path("oee/operator-panel/", views.OperatorPanelView.as_view(), name="oee-operator-panel"),
    path("dashboards/home/", views.HomeView.as_view(), name="dashboard-home"),
    path("dashboards/charts/", views.ChartsView.as_view(), name="dashboard-charts"),
    path("dashboards/live/", views.LiveView.as_view(), name="dashboard-live"),
    path("dashboards/overview/", views.OverviewView.as_view(), name="dashboard-overview"),
]
