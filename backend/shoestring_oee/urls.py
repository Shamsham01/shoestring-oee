from django.contrib import admin
from django.urls import include, path

admin.site.site_header = "Shoestring OEE administration"
admin.site.site_title = "Shoestring OEE"
admin.site.index_title = "Configuration and master data"

urlpatterns = [
    path("api/v1/", include("apps.core.urls")),
    path("django-admin/", admin.site.urls),
]

handler404 = "apps.core.errors.json_404"
handler500 = "apps.core.errors.json_500"
