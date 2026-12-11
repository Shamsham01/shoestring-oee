from django.urls import path

from . import views

urlpatterns = [
    path("orders/", views.OrderListCreateView.as_view(), name="orders"),
    path("orders/<uuid:order_id>/", views.OrderDetailView.as_view(), name="order-detail"),
    path("orders/<uuid:order_id>/jobs/", views.OrderJobListView.as_view(), name="order-jobs"),
    path("orders/<uuid:order_id>/quantity/", views.OrderQuantityView.as_view(),
         name="order-quantity"),
    path("orders/<uuid:order_id>/planned-quantity/", views.OrderRevisionView.as_view(),
         name="order-planned-quantity"),
]
