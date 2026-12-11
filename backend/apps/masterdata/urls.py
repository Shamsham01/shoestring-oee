from django.urls import path

from . import views

urlpatterns = [
    path("departments/", views.DepartmentListView.as_view(), name="departments"),
    path(
        "departments/<uuid:row_id>/",
        views.DepartmentDetailView.as_view(),
        name="department-detail",
    ),
    path("areas/", views.AreaListView.as_view(), name="areas"),
    path("areas/<uuid:row_id>/", views.AreaDetailView.as_view(), name="area-detail"),
    path("organisation/workstations/", views.WorkstationOrganisationView.as_view(),
         name="organisation-workstations"),
    path("organisation/workstations/<uuid:station_id>/",
         views.WorkstationOrganisationDetailView.as_view(),
         name="organisation-workstation-detail"),
    path("organisation/tree/", views.OrganisationTreeView.as_view(), name="organisation-tree"),
]
