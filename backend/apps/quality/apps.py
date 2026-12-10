from django.apps import AppConfig


class QualityConfig(AppConfig):
    name = "apps.quality"
    label = "quality"
    verbose_name = "Quality"

    def ready(self):
        from apps.events.projections import register
        from apps.quality.projector import quality_projector

        register(quality_projector)
