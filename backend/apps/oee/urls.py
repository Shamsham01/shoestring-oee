from django.urls import path

from . import andon_api, views

urlpatterns = [
    path("oee/workstations/<uuid:station_id>/", views.WorkstationPeriodView.as_view(),
         name="oee-workstation"),
    path("oee/workstations/<uuid:station_id>/today/", views.WorkstationTodayView.as_view(),
         name="oee-workstation-today"),
    path("oee/workstations/<uuid:station_id>/timeline/",
         views.WorkstationTimelineView.as_view(), name="oee-workstation-timeline"),
    path("oee/workstations/<uuid:station_id>/jobs/",
         views.WorkstationDayJobsView.as_view(), name="oee-workstation-jobs"),
    path("interruptions/unexplained/", views.UnexplainedIdleView.as_view(),
         name="interruptions-unexplained"),
    path("oee/jobs/<uuid:job_id>/", views.JobRunView.as_view(), name="oee-job"),
    path("oee/operator-panel/", views.OperatorPanelView.as_view(), name="oee-operator-panel"),
    path("dashboards/home/", views.HomeView.as_view(), name="dashboard-home"),
    path("dashboards/charts/", views.ChartsView.as_view(), name="dashboard-charts"),
    path("dashboards/live/", views.LiveView.as_view(), name="dashboard-live"),
    path("dashboards/overview/", views.OverviewView.as_view(), name="dashboard-overview"),
    path("dashboards/filter-options/", views.FilterOptionsView.as_view(),
         name="dashboard-filter-options"),
    path("andon-views/", andon_api.AndonViewListView.as_view(), name="andon-view-list"),
    path("andon-views/live/", andon_api.AndonLiveQuickView.as_view(), name="andon-live-quick"),
    path("andon-views/slug/<slug:slug>/", andon_api.AndonViewSlugView.as_view(),
         name="andon-view-slug"),
    path("andon-views/slug/<slug:slug>/live/", andon_api.AndonLiveSlugView.as_view(),
         name="andon-live-slug"),
    path("andon-views/<uuid:view_id>/", andon_api.AndonViewDetailView.as_view(),
         name="andon-view-detail"),
    path("andon-views/<uuid:view_id>/live/", andon_api.AndonLiveViewView.as_view(),
         name="andon-live-view"),
]
