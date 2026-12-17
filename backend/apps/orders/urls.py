from django.urls import path

from . import import_views, pull_views, views

urlpatterns = [
    path("cells/<uuid:cell_id>/schedule/", pull_views.ScheduleView.as_view(), name="cell-schedule"),
    path("cells/<uuid:cell_id>/schedule/<uuid:order_id>/",
         pull_views.ScheduleView.as_view(), name="cell-schedule-order"),
    path("cells/<uuid:cell_id>/schedule/scan/", pull_views.ScanScheduleView.as_view(),
         name="cell-schedule-scan"),
    path("cells/<uuid:cell_id>/wip/", pull_views.CellWipView.as_view(), name="cell-wip"),
    path("workstations/<uuid:station_id>/pull-queue/", pull_views.PullQueueView.as_view(),
         name="workstation-pull-queue"),
    path("workstations/<uuid:station_id>/pull/", pull_views.PullView.as_view(),
         name="workstation-pull"),
    path("orders/schedule/template/", import_views.TemplateView.as_view(),
         name="schedule-template"),
    path("orders/schedule/import/preview/", import_views.PreviewView.as_view(),
         name="schedule-preview"),
    path("orders/schedule/import/commit/", import_views.CommitView.as_view(),
         name="schedule-commit"),
    path("orders/schedule/imports/", import_views.ImportListView.as_view(),
         name="schedule-imports"),
    path("orders/schedule/imports/<uuid:import_id>/", import_views.ImportDetailView.as_view(),
         name="schedule-import"),
    path("orders/", views.OrderListCreateView.as_view(), name="orders"),
    path("orders/<uuid:order_id>/", views.OrderDetailView.as_view(), name="order-detail"),
    path("orders/<uuid:order_id>/jobs/", views.OrderJobListView.as_view(), name="order-jobs"),
    path("orders/<uuid:order_id>/quantity/", views.OrderQuantityView.as_view(),
         name="order-quantity"),
    path("orders/<uuid:order_id>/planned-quantity/", views.OrderRevisionView.as_view(),
         name="order-planned-quantity"),
]
