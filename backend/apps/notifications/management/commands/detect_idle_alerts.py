"""Detect unexplained idle gaps and alert their owners. Idempotent.

    python manage.py detect_idle_alerts            # once
    python manage.py detect_idle_alerts --purge    # once, then the retention purge
    python manage.py detect_idle_alerts --loop 60  # the alerts Compose service
"""

import logging
import pathlib
import time
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db import close_old_connections
from django.utils import timezone

from apps.notifications.idle_alerts import detect, purge_notifications

log = logging.getLogger(__name__)
# /tmp is a tmpfs in every Compose service (x-hardening), so the heartbeat never
# reaches the SD card.
HEARTBEAT = pathlib.Path("/tmp/alerts-heartbeat")


class Command(BaseCommand):
    help = "Create, escalate and resolve unexplained idle-gap notifications."

    def add_arguments(self, parser):
        parser.add_argument("--loop", type=int, default=0,
                            help="Run every N seconds until stopped (0 runs once).")
        parser.add_argument("--purge", action="store_true",
                            help="Also run the notification retention purge now.")

    def handle(self, *args, loop=0, purge=False, **options):
        last_purge = None
        last_logged = None
        while True:
            close_old_connections()
            try:
                stats = detect()
                now = timezone.now()
                # Retention runs once a day from this loop (and on a single --purge run).
                if purge or (loop and (last_purge is None
                                       or now - last_purge >= timedelta(days=1))):
                    stats["purged"] = purge_notifications(now=now)
                    last_purge = now
                    purge = False
                # Log to stdout only when something changed, so an idle minute writes
                # nothing to the container log (Docker keeps it on disk). "updated" is
                # left out: an ongoing gap grows every minute.
                summary = {k: v for k, v in stats.items()
                           if k not in ("gaps", "updated") and v}
                if (summary and summary != last_logged) or (not loop and not summary):
                    self.stdout.write("idle alerts: " + str(stats))
                last_logged = summary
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
