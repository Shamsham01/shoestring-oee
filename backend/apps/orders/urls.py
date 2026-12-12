from django.urls import path

from . import import_views, views

urlpatterns = [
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
