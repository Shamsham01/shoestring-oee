from django.apps import AppConfig


class CoreConfig(AppConfig):
    name = "apps.core"
    label = "core"
    verbose_name = "Core API"

    def ready(self):
        from apps.core.admin_index import apply_admin_index_ordering

        apply_admin_index_ordering()
