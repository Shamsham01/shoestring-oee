from django.urls import path

from . import views

urlpatterns = [
    path("catalogue/template/", views.TemplateView.as_view(), name="catalogue-template"),
    path("catalogue/import/preview/", views.PreviewView.as_view(), name="catalogue-preview"),
    path("catalogue/import/commit/", views.CommitView.as_view(), name="catalogue-commit"),
    path("catalogue/imports/", views.ImportListView.as_view(), name="catalogue-imports"),
    path("catalogue/imports/<uuid:import_id>/", views.ImportDetailView.as_view(),
         name="catalogue-import"),
    path("products/item/", views.ItemLookupView.as_view(), name="product-item"),
]
