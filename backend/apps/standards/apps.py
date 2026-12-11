from django.apps import AppConfig


class StandardsConfig(AppConfig):
    name = "apps.standards"
    label = "standards"
    verbose_name = "Cycle-time standards"

    def ready(self):
        from apps.events.projections import register
        from apps.standards.projector import learning_projector

        register(learning_projector)
