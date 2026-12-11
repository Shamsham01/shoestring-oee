from django.urls import path

from . import views

urlpatterns = [
    path("calendar/shifts/", views.ShiftListView.as_view(), name="calendar-shifts"),
    path("calendar/shifts/<uuid:row_id>/", views.ShiftDetailView.as_view(),
         name="calendar-shift"),
    path("calendar/assignments/", views.AssignmentListView.as_view(),
         name="calendar-assignments"),
    path("calendar/assignments/<uuid:row_id>/", views.AssignmentDetailView.as_view(),
         name="calendar-assignment"),
    path("calendar/breaks/", views.BreakListView.as_view(), name="calendar-breaks"),
    path("calendar/breaks/<uuid:row_id>/", views.BreakDetailView.as_view(), name="calendar-break"),
    path("calendar/holidays/", views.HolidayListView.as_view(), name="calendar-holidays"),
    path("calendar/holidays/<uuid:row_id>/", views.HolidayDetailView.as_view(),
         name="calendar-holiday"),
    path("calendar/overtime/", views.OvertimeListView.as_view(), name="calendar-overtime-list"),
    path("calendar/overtime/<uuid:row_id>/", views.OvertimeDetailView.as_view(),
         name="calendar-overtime"),
    path("calendar/non-production/", views.NonProductionListView.as_view(),
         name="calendar-non-production-list"),
    path("calendar/non-production/<uuid:row_id>/", views.NonProductionDetailView.as_view(),
         name="calendar-non-production"),
    path("calendar/exceptions/", views.ExceptionListView.as_view(), name="calendar-exceptions"),
    path("calendar/exceptions/<uuid:row_id>/", views.ExceptionDetailView.as_view(),
         name="calendar-exception"),
    path("calendar/planned/", views.PlannedView.as_view(), name="calendar-planned"),
]
