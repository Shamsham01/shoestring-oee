from django.urls import path

from . import views

urlpatterns = [
    path("notifications/", views.NotificationListView.as_view(), name="notifications"),
    path("notifications/read-all/", views.NotificationReadAllView.as_view(),
         name="notifications-read-all"),
    path("notifications/attention/", views.AttentionView.as_view(),
         name="notifications-attention"),
    path("notifications/<uuid:notification_id>/read/", views.NotificationReadView.as_view(),
         name="notification-read"),
    path("production/idle-gap/defer/", views.DeferIdleGapView.as_view(),
         name="production-idle-gap-defer"),
]
