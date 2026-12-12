"""Django admin index: manufacturing-first app order on /django-admin/."""

from django.contrib import admin

# Labels only; display names come from each app's AppConfig.verbose_name.
ADMIN_INDEX_APP_ORDER = (
    "masterdata",
    "catalogue",
    "calendar",
    "orders",
    "standards",
    "events",
    "quality",
    "jobs",
    "participation",
    "auth",
)

_original_get_app_list = admin.AdminSite.get_app_list


def _app_sort_key(app_dict):
    label = app_dict.get("app_label", "")
    try:
        return (0, ADMIN_INDEX_APP_ORDER.index(label))
    except ValueError:
        return (1, label)


def shoestring_get_app_list(self, request, app_label=None):
    app_list = _original_get_app_list(self, request, app_label=app_label)
    app_list.sort(key=_app_sort_key)
    return app_list


def apply_admin_index_ordering():
    admin.AdminSite.get_app_list = shoestring_get_app_list
