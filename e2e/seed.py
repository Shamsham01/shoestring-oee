import json

from django.contrib.auth import get_user_model

from apps.jobs.actor import Actor
from apps.jobs.models import ProductionJob
from apps.jobs.services import create_job
from apps.masterdata.models import Operation, Product, Site, Station

User = get_user_model()
actor = Actor(user=User.objects.get(username="e2e-sup"))
site = Site.objects.get()
product = Product.objects.get(code="WIDGET-A100")
operation = Operation.objects.get(code="OP20")
stations = {row.code: row for row in Station.objects.all()}

jobs = [
    ("E2E-WALK-A", "ST-01", "BATCH", 20),
    ("E2E-WALK-B", "ST-01", "BATCH", 10),
    ("E2E-WALK-C", "ST-01", "BATCH", 20),
    ("E2E-WALK-D", "ST-01", "BATCH", 10),
    ("E2E-UNIT", "ST-01", "SINGLE_UNIT", 3),
    ("E2E-SHORT", "ST-01", "BATCH", 10),
    ("E2E-OVER", "ST-01", "BATCH", 5),
    ("E2E-ONLY", "ST-01", "BATCH", 4),
    ("E2E-INCR", "ST-01", "BATCH", 20),
    ("E2E-DUP", "ST-01", "BATCH", 8),
    ("E2E-NET", "ST-01", "BATCH", 20),
    ("E2E-DOWN", "ST-01", "BATCH", 12),
    ("E2E-SUSP", "ST-01", "BATCH", 12),
    ("E2E-SCAN", "ST-01", "BATCH", 6),
    ("E2E-DONE", "ST-01", "BATCH", 2),
    ("E2E-OTHER", "ST-02", "BATCH", 3),
    ("E2E-QUAL", "ST-01", "BATCH", 10),
    ("E2E-QUAL-UNIT", "ST-01", "SINGLE_UNIT", 1),
    ("E2E-QUAL-OPEN", "ST-01", "BATCH", 4),
    ("E2E-QUAL-LEFT", "ST-01", "BATCH", 8),
    ("E2E-QUAL-REWORK", "ST-01", "BATCH", 3),
    ("E2E-QUAL-RETRY", "ST-01", "BATCH", 6),
    ("E2E-QUAL-SHOW", "ST-01", "BATCH", 4),
]
jobs.extend((f"E2E-PAGE-{index:03d}", "ST-01", "BATCH", 1) for index in range(1, 56))

created = 0
for number, code, mode, planned in jobs:
    if ProductionJob.objects.filter(job_number=number).exists():
        continue
    create_job(
        actor=actor,
        idempotency_key=f"e2e-create-{number}",
        site_id=site.pk,
        job_number=number,
        product_id=product.pk,
        operation_id=operation.pk,
        quantity_mode=mode,
        planned_quantity=planned,
        station_id=stations[code].pk,
        cell_id=stations[code].cell_id,
    )
    created += 1

print("E2E_SEED " + json.dumps({
    "created": created,
    "jobs": ProductionJob.objects.filter(job_number__startswith="E2E-").count(),
    "st01": str(stations["ST-01"].pk),
    "product": str(product.pk),
    "operation": str(operation.pk),
}))
