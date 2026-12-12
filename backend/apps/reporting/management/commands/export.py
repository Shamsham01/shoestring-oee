"""Write the versioned reporting extract to stdout.

OEE datasets call the same functions as ``GET /api/v1/export/``. The event
dataset calls ``extract_events``.
"""

import json

from django.core.management.base import BaseCommand, CommandError

from apps.core.errors import ApiError
from apps.reporting.datasets import (
    CHART_COLUMNS,
    EVENT_COLUMNS,
    HOME_COLUMNS,
    JOB_COLUMNS,
    PRODUCT_COLUMNS,
    REASON_COLUMNS,
    STATION_COLUMNS,
    chart_rows,
    charts_dataset,
    events_dataset,
    home_dataset,
    home_rows,
    jobs_dataset,
    products_dataset,
    reasons_dataset,
    stations_dataset,
    to_csv,
)
from apps.reporting.watermark import WatermarkEpochChanged


class Command(BaseCommand):
    help = (
        "Write a reporting extract. Home and charts use the dashboard OEE read. "
        "Events use the transaction-id watermark. Consumers upsert events by id."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--dataset", required=True,
            choices=["home", "charts", "events", "stations", "products", "reasons", "jobs"])
        parser.add_argument("--format", default="csv", choices=["csv", "json"])
        parser.add_argument("--since", default="",
                            help="Event watermark token. Omit it for a full extract.")
        parser.add_argument("--period", default="today")
        parser.add_argument("--department", default="")
        parser.add_argument("--area", default="")
        parser.add_argument("--workstation", default="")
        parser.add_argument("--updated-since", default="",
                            help="Jobs only: include jobs updated at or after this time.")

    def handle(self, *args, **options):
        dataset = options["dataset"]
        try:
            if dataset == "events":
                body = events_dataset(options["since"] or None)
                columns, rows = EVENT_COLUMNS, body["events"]
                watermark = body["watermark"]
            elif dataset == "stations":
                body = stations_dataset()
                columns, rows, watermark = STATION_COLUMNS, body["stations"], None
            elif dataset == "products":
                body = products_dataset()
                columns, rows, watermark = PRODUCT_COLUMNS, body["products"], None
            elif dataset == "reasons":
                body = reasons_dataset()
                columns, rows, watermark = REASON_COLUMNS, body["reasons"], None
            elif dataset == "jobs":
                since = options["updated_since"] or options["since"] or None
                body = jobs_dataset(updated_since=since)
                columns, rows, watermark = JOB_COLUMNS, body["jobs"], None
            elif dataset == "home":
                body = home_dataset(
                    period=options["period"],
                    department=options["department"] or None,
                    area=options["area"] or None,
                )
                columns, rows, watermark = HOME_COLUMNS, home_rows(body), None
            else:
                body = charts_dataset(
                    period=options["period"],
                    department=options["department"] or None,
                    area=options["area"] or None,
                    workstation=options["workstation"] or None,
                )
                columns, rows, watermark = CHART_COLUMNS, chart_rows(body), None
        except WatermarkEpochChanged as exc:
            raise CommandError(
                "The watermark epoch changed. Run again with no --since to reload.") from exc
        except ValueError as exc:
            raise CommandError("since is not a watermark token.") from exc
        except ApiError as exc:
            raise CommandError(str(exc.detail)) from exc

        if options["format"] == "json":
            self.stdout.write(json.dumps(body), ending="\n")
        else:
            self.stdout.write(to_csv(columns, rows), ending="")
            if watermark:
                self.stderr.write(f"watermark {watermark}")
