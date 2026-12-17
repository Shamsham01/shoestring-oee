from django.urls import path

from . import views

urlpatterns = [
    path("cells/", views.ProductionCellView.as_view(), name="production-cells"),
    path("cells/<uuid:row_id>/", views.ProductionCellView.as_view(), name="production-cell-detail"),
    path("cells/<uuid:row_id>/workstations/", views.CellWorkstationView.as_view(),
         name="production-cell-workstations"),
    path("cells/<uuid:row_id>/workstations/<uuid:station_id>/",
         views.CellWorkstationDetailView.as_view(), name="production-cell-workstation-detail"),
    path("cells/<uuid:row_id>/workstation-order/", views.CellWorkstationOrderView.as_view(),
         name="production-cell-workstation-order"),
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
    path("organisation/ownership/", views.OwnershipView.as_view(), name="organisation-ownership"),
    path("organisation/ownership/departments/<uuid:row_id>/",
         views.DepartmentOwnershipView.as_view(), name="organisation-ownership-department"),
    path("organisation/ownership/areas/<uuid:row_id>/",
         views.AreaOwnershipView.as_view(), name="organisation-ownership-area"),
    path("organisation/tree/", views.OrganisationTreeView.as_view(), name="organisation-tree"),
]
