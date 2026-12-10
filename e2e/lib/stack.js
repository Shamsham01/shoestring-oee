import { execFileSync } from 'node:child_process'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const here = dirname(fileURLToPath(import.meta.url))
export const repoRoot = resolve(here, '../..')

function composeArgs(args) {
  const project = process.env.COMPOSE_PROJECT_NAME
  return project ? ['-p', project, ...args] : args
}

export function compose(args) {
  return execFileSync('docker', ['compose', ...composeArgs(args)], {
    cwd: repoRoot,
    encoding: 'utf8',
    env: process.env,
    maxBuffer: 20 * 1024 * 1024,
  })
}

export function django(code, env = {}) {
  const flags = []
  for (const [key, value] of Object.entries(env)) flags.push('-e', `${key}=${value}`)
  return compose(['exec', '-T', ...flags, 'backend', 'python', 'manage.py', 'shell', '-c', code])
}

export function manage(args, env = {}) {
  const flags = []
  for (const [key, value] of Object.entries(env)) flags.push('-e', `${key}=${value}`)
  return compose(['exec', '-T', ...flags, 'backend', 'python', 'manage.py', ...args])
}

function jsonLine(output) {
  const line = output.trim().split('\n').filter((item) => item.startsWith('{') || item.startsWith('[')).pop()
  if (!line) throw new Error(`No JSON from Django shell:\n${output}`)
  return JSON.parse(line)
}

export function jobFacts(jobNumber) {
  const output = django(`
import json, os
from apps.jobs.models import ProductionJob, WorkstationState
from apps.events.models import ProductionEvent
from apps.quality.models import JobQuality
job = ProductionJob.objects.get(job_number=os.environ["E2E_JOB"])
events = []
for event in ProductionEvent.objects.filter(job=job).order_by("sequence"):
    events.append({
        "type": event.event_type,
        "quantity": event.quantity,
        "key": event.idempotency_key,
        "payload": event.payload,
        "occurred_at": event.occurred_at.isoformat(),
        "user": event.recorded_by.username if event.recorded_by_id else None,
        "reason_id": str(event.reason_id) if event.reason_id else None,
    })
state = job.state
workstation_session = None
if job.station_id:
    station_state = WorkstationState.objects.filter(station_id=job.station_id).first()
    if station_state is not None and station_state.current_session_id:
        workstation_session = str(station_state.current_session_id)
quality_row = JobQuality.objects.filter(job=job).first()
quality = None if quality_row is None else {
    "processed": quality_row.processed_total,
    "first_pass_good": quality_row.first_pass_good,
    "rework_required": quality_row.rework_required,
    "first_pass_scrap": quality_row.first_pass_scrap,
    "rework_accepted": quality_row.rework_accepted,
    "rework_scrap": quality_row.rework_scrap,
}
print(json.dumps({
    "status": state.status,
    "processed": state.processed_total,
    "quality": quality,
    "planned": job.planned_quantity,
    "plan_state": state.current_planned_quantity,
    "short": state.short_closed,
    "over": state.over_produced,
    "quality_policy": job.quality_policy.code,
    "events": events,
    "workstation_session": workstation_session,
}))
`, { E2E_JOB: jobNumber })
  return jsonLine(output)
}

export function integrityReport() {
  const output = django(`
import json
from collections import Counter
from django.db import connection, transaction
from apps.events.models import ProductionEvent
from apps.jobs.models import ProductionJob, ProductionSession

seqs = list(ProductionEvent.objects.order_by("sequence").values_list("sequence", flat=True))
contiguous = seqs == list(range(1, len(seqs) + 1))
sessions = Counter(
    str(station) for station in ProductionSession.objects.filter(
        state__in=["ACTIVE", "PAUSED"]).values_list("station_id", flat=True)
)
missing_actor = ProductionEvent.objects.exclude(payload__actor_method="SESSION_LOGIN").count()
missing_user = ProductionEvent.objects.filter(recorded_by__isnull=True).count()
totals = {
    job.job_number: job.state.processed_total
    for job in ProductionJob.objects.filter(job_number__startswith="E2E-").select_related("state")
}
blocked = False
try:
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("UPDATE events_productionevent SET quantity = quantity")
except Exception:
    blocked = True
plan_blocked = False
job = ProductionJob.objects.get(job_number="E2E-OVER")
try:
    with transaction.atomic():
        job.planned_quantity = job.planned_quantity + 1
        job.save(update_fields=["planned_quantity"])
except Exception:
    plan_blocked = True
job.refresh_from_db()
print(json.dumps({
    "events": len(seqs),
    "contiguous": contiguous,
    "max_current_sessions": max(sessions.values() or [0]),
    "missing_actor": missing_actor,
    "missing_user": missing_user,
    "event_update_blocked": blocked,
    "plan_update_blocked": plan_blocked,
    "over_planned": job.planned_quantity,
    "totals": totals,
}))
`)
  return jsonLine(output)
}
