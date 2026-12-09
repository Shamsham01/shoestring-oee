from django.apps import AppConfig


class JobsConfig(AppConfig):
    name = "apps.jobs"
    label = "jobs"
    verbose_name = "Production jobs"

    def ready(self):
        from apps.events.projections import register

        from .projector import jobs_projector

        register(jobs_projector)
