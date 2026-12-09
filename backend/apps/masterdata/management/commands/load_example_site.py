import json
from pathlib import Path

from django.core.management.base import BaseCommand
from django.db import transaction

from apps.jobs.models import PLAN_FIELDS, ProductionJob
from apps.masterdata import models as md

DEFAULT_FILE = Path(__file__).resolve().parents[2] / "example_data" / "example_site.json"


class Command(BaseCommand):
    help = ("Load (or refresh) generic example master data. Safe to run repeatedly: the "
            "planned quantity and quantity mode of a job that has production events are "
            "never changed.")

    def add_arguments(self, parser):
        parser.add_argument("--file", type=Path, default=DEFAULT_FILE)

    @transaction.atomic
    def handle(self, *args, file, **options):
        data = json.loads(file.read_text())
        s = data["site"]
        site, _ = md.Site.objects.update_or_create(
            code=s["code"], defaults={"name": s["name"], "time_zone": s["time_zone"]})

        def upsert(model, rows, lookup=("code",), keep_if=None, **resolvers):
            out = {}
            for row in rows:
                row = dict(row)
                for key, (target_map) in resolvers.items():
                    ref = row.pop(key, None)
                    row[key] = target_map[ref] if ref else None
                keys = {k: row.pop(k) for k in lookup}
                if keep_if is not None:
                    existing = model.objects.filter(site=site, **keys).first()
                    kept = keep_if(existing) if existing is not None else ()
                    for field in kept:
                        if row.pop(field) != getattr(existing, field):
                            self.stdout.write(self.style.WARNING(
                                f"{existing} has production events: kept its {field}"))
                obj, _ = model.objects.update_or_create(site=site, **keys, defaults=row)
                out[obj.code if hasattr(obj, "code") else obj.job_number] = obj
            return out

        departments = upsert(md.Department, data["departments"])
        cells = upsert(md.AssemblyCell, data["cells"], department=departments)
        stations = upsert(md.Station, data["stations"], cell=cells)
        families = upsert(md.ProductFamily, data["product_families"])
        products = upsert(md.Product, data["products"], family=families)
        operations = upsert(md.Operation, data["operations"])
        upsert(md.ReasonCode, data["reason_codes"], lookup=("kind", "code"))
        upsert(ProductionJob, data["jobs"], lookup=("job_number",),
               keep_if=lambda job: PLAN_FIELDS if job.plan_locked else (),
               product=products, operation=operations, cell=cells, station=stations)
        self.stdout.write(self.style.SUCCESS(f"Example site '{site.code}' loaded"))
