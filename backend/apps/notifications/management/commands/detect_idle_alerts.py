"""Detect unexplained idle gaps and alert their owners. Idempotent.

    python manage.py detect_idle_alerts            # once
    python manage.py detect_idle_alerts --loop 60  # the alerts Compose service
"""

import logging
import pathlib
import time

from django.core.management.base import BaseCommand
from django.db import close_old_connections

from apps.notifications.idle_alerts import detect

log = logging.getLogger(__name__)
HEARTBEAT = pathlib.Path("/tmp/alerts-heartbeat")


class Command(BaseCommand):
    help = "Create, escalate and resolve unexplained idle-gap notifications."

    def add_arguments(self, parser):
        parser.add_argument("--loop", type=int, default=0,
                            help="Run every N seconds until stopped (0 runs once).")

    def handle(self, *args, loop=0, **options):
        while True:
            close_old_connections()
            try:
                stats = detect()
                self.stdout.write("idle alerts: " + str(stats))
                try:
                    HEARTBEAT.touch()
                except OSError:
                    pass
            except Exception:  # noqa: BLE001
                if not loop:
                    raise
                log.exception("Idle alert detection failed; retrying next cycle")
            if not loop:
                return
            time.sleep(max(10, loop))
