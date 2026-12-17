import * as chatImage from '../operator/locationChatImage'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import App from '../App'
import { AuthProvider } from '../auth/AuthContext'
import { clock } from '../operator/clock'
import { QUEUE_KEY, resetInflight } from '../operator/queue'
import Operator from '../pages/Operator'

const OPERATOR = { username: 'op1', display_name: 'Op One', roles: ['operator'] }
const SUPERVISOR = { username: 'sup', display_name: 'Sup Visor', roles: ['operator', 'supervisor'] }
const OTHER = { username: 'op2', display_name: 'Other Person', roles: ['operator'] }

function operatorPanelBody(scope, worldState) {
  const performance = worldState.runPerformance || unavailableRun()
  return {
    view: scope,
    scope: scope === 'shift' ? 'workstation_period' : 'job_run',
    performance,
    hourly: performance.oee?.available ? [{
      label: '10:00',
      start: '2026-12-09T10:00:00.000Z',
      end: '2026-12-09T11:00:00.000Z',
      oee: performance.oee,
      availability: performance.availability,
      performance: performance.performance,
      quality: performance.quality,
    }] : [],
    bars: {
      downtime: {
        operating_minutes: performance.availability?.operating_minutes ?? null,
        verified_loss_minutes: performance.availability?.verified_loss_minutes ?? 0,
        unverified_seconds: performance.unverified_downtime_seconds || 0,
        planned_minutes: performance.availability?.planned_minutes ?? null,
        recorded_seconds: 0,
      },
      quality: { processed: 10, good: 7, rework: 0, scrap: 0 },
      pareto: {
        downtime_by_reason: [],
        downtime_totals: { minutes: 0, seconds: 0, stops: 0 },
        active_stop: null,
        scrap_by_reason: [],
        scrap_totals: { quantity: 0, percent_of_processed: null, processed: 10 },
        rework_quantity: 0,
      },
    },
    shift_window: scope === 'shift'
      ? { status: 'ok', start: '2026-12-09T08:00:00.000Z', end: '2026-12-09T16:00:00.000Z' }
      : null,
  }
}

function unavailableRun() {
  const missing = (reason) => ({
    available: false, numerator: null, denominator: null, reason,
  })
  return {
    definition: 'OEE_V1',
    calendar_status: 'missing',
    availability: { ...missing('no_planned_production_time'), planned_minutes: null, operating_minutes: null },
    performance: { ...missing('no_approved_standard'), ideal_minutes: null, operating_minutes: null },
    quality: { ...missing('no_processed_quantity'), definition: 'FPY_V1' },
    oee: missing('no_planned_production_time'),
    unverified_downtime_seconds: 0,
    eta_at_standard: {
      available: false, reason: 'learning', finish_at: null, assumes_no_further_downtime: false,
    },
    eta_at_current_pace: {
      available: false, reason: 'no_output', finish_at: null, assumes_no_further_downtime: true,
    },
    progress: { done: 0, planned: 40, remaining: 40 },
  }
}

function json(status, body, headers = {}) {
  return new Response(body === null ? null : JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json', ...headers },
  })
}

function job(overrides = {}) {
  const row = {
    id: 'job-1',
    job_number: 'J-100',
    site: 'site-1',
    product: 'p',
    product_code: 'WIDGET-A100',
    product_name: 'Widget',
    product_unit_of_measure: 'pcs',
    operation: 'o',
    operation_code: 'OP20',
    operation_name: 'Assemble',
    cell: 'cell-1',
    station: 'st-1',
    station_code: 'ST-01',
    station_name: 'Bench 1',
    quantity_mode: 'BATCH',
    planned_quantity: 40,
    external_reference: '',
    status: 'NOT_STARTED',
    processed_total: 0,
    current_planned_quantity: 40,
    current_session: null,
    current_session_status: null,
    open_pause: null,
    short_closed: false,
    over_produced: false,
    ...overrides,
  }
  if (overrides.planned_quantity !== undefined && overrides.current_planned_quantity === undefined) {
    row.current_planned_quantity = overrides.planned_quantity
  }
  if (!Number.isInteger(row.good_total)) {
    row.good_total = row.processed_total
  }
  return row
}

function sessionFor(row, state, id = 'sess-1') {
  return {
    id,
    job: row.id,
    station: 'st-1',
    state,
    started_at: '2026-12-09T10:00:00.000Z',
    ended_at: state === 'ENDED' ? '2026-12-09T10:30:00.000Z' : null,
    end_reason: state === 'ENDED' ? 'COMPLETED' : '',
  }
}

function page(results) {
  return { count: results.length, next: null, previous: null, results }
}

function renderScreen(path = '/operator') {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <AuthProvider><Operator /></AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

function renderApp(path) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <AuthProvider><App /></AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('operator screen', () => {
  let world
  let posts
  let gets
  let failNext
  let currentUser
  const originalNow = clock.now
  const originalKey = clock.key

  beforeEach(() => {
    let key = 0
    let tick = 0
    const stamps = ['2026-12-09T10:15:00.000Z', '2026-12-09T10:16:00.000Z', '2026-12-09T10:17:00.000Z']
    clock.key = () => `key-${++key}`
    clock.now = () => new Date(stamps[Math.min(tick++, stamps.length - 1)])
    currentUser = OPERATOR
    posts = []
    gets = []
    failNext = null
    const first = job()
    const second = job({ id: 'job-2', job_number: 'J-200', status: 'NOT_STARTED' })
    world = {
      jobs: { 'job-1': first, 'job-2': second },
      station: {
        id: 'st-1', code: 'ST-01', name: 'Bench 1', site: 'site-1', cell: 'cell-1',
        current_session: null,
        unfinished_jobs: [first, second],
      },
      reasons: [
        { id: 'reason-1', code: 'MAT', name: 'Waiting for material', kind: 'PAUSE', classification: 'UNPLANNED_DOWNTIME', operator_selectable: true, site: 'site-1' },
        { id: 'reason-2', code: 'MEET', name: 'Team briefing', kind: 'PAUSE', classification: 'PLANNED_NON_PRODUCTION', operator_selectable: false, site: 'site-1' },
        { id: 'suspend-1', code: 'S-CMP', name: 'Awaiting components', kind: 'SUSPEND', operator_selectable: true, site: 'site-1' },
        { id: 'suspend-2', code: 'S-HID', name: 'Hidden handover', kind: 'SUSPEND', operator_selectable: false, site: 'site-1' },
      ],
      lastInterruption: null,
      schedule: {
        id: null,
        workstation: { id: 'st-1', code: 'ST-01', name: 'Bench 1' },
        local_date: '2026-12-11',
        time_zone: 'UTC',
        period: 'day',
        shift: null,
        entries: [],
        completed_entries: [],
      },
      events: [{
        id: 'ev-1', event_type: 'JOB_STARTED', occurred_at: '2026-12-09T10:00:00.000Z',
        operator_name: 'Sam Lee', station_name: 'Bench 1', quantity: null,
        quantity_method: null, quantity_entered: null, reason_name: null,
      }],
    }
    localStorage.setItem('shoestring.workstation', JSON.stringify({
      id: 'st-1', code: 'ST-01', name: 'Bench 1', cell: 'cell-1',
    }))
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (url, options = {}) => {
      const path = String(url)
      if (path === '/api/v1/auth/csrf/') {
        document.cookie = 'csrftoken=t; path=/'
        return new Response(null, { status: 204 })
      }
      if (path === '/api/v1/auth/me/') {
        return currentUser
          ? json(200, currentUser)
          : json(401, { error: { code: 'not_authenticated', message: 'Log in.', details: null } })
      }
      if (path === '/api/v1/auth/login/' && options.method === 'POST') {
        const body = JSON.parse(options.body)
        if (body.password !== 'right') {
          return json(401, { error: { code: 'invalid_credentials', message: 'Invalid username or password.', details: null } })
        }
        currentUser = body.username === 'op2' ? OTHER : OPERATOR
        return json(200, currentUser)
      }
      if (path === '/api/v1/auth/logout/') {
        currentUser = null
        return new Response(null, { status: 204 })
      }
      const parsed = new URL(path, 'http://test')
      const pathname = parsed.pathname
      if (!options.method || options.method === 'GET') {
        gets.push({ pathname, search: parsed.search })
      }
      if (pathname === '/api/v1/cells/operator-directory/') {
        return json(200, world.cellDirectory || { cells: [], standalone_stations: [world.station] })
      }
      if (pathname === '/api/v1/cells/flow-1/chat/' && options.method === 'POST') {
        const fields = options.body instanceof FormData ? options.body : new Map(Object.entries(JSON.parse(options.body)))
        const image = fields.get('image')
        posts.push({ url: path, body: fields })
        const row = {
          id: 'shared-note', scope: 'cell', body: fields.get('body'), author: 'Sam Lee',
          image_url: image ? '/api/v1/cells/flow-1/chat/shared-note/image/' : null,
          created_at: '2026-12-09T10:00:00Z',
        }
        world.cellCockpit.messages.unshift(row)
        return json(201, row)
      }
      if (pathname === '/api/v1/cells/flow-1/cockpit/') return json(200, world.cellCockpit)
      if (pathname === '/api/v1/stations/st-2/' && world.bench2) return json(200, world.bench2)
      if (pathname === '/api/v1/stations/st-3/' && world.bench3) return json(200, world.bench3)
      if (pathname === '/api/v1/stations/') return json(200, page([world.station]))
      if (pathname === '/api/v1/stations/st-1/') return json(200, world.station)
      if (pathname === '/api/v1/workstations/st-1/pull-queue/') {
        return world.pullQueueResponse || json(200, world.pullQueue)
      }
      if (pathname === '/api/v1/jobs/') {
        if (world.listFailure === 'network') throw new TypeError('Failed to fetch')
        if (world.listFailure === 401) {
          return json(401, { error: { code: 'not_authenticated', message: 'Log in.', details: null } })
        }
        const term = parsed.searchParams.get('search') || ''
        const status = parsed.searchParams.get('status') || 'open'
        const pageNumber = Number(parsed.searchParams.get('page') || '1')
        const pageSize = Number(parsed.searchParams.get('page_size') || '50')
        let rows = Object.values(world.jobs).filter((row) => !term || row.job_number.includes(term))
        if (status === 'active') {
          rows = rows.filter((row) => row.status === 'NOT_STARTED' || row.status === 'IN_PROGRESS')
        } else if (status === 'suspended') {
          rows = rows.filter((row) => row.status === 'SUSPENDED')
        } else if (status === 'completed') {
          rows = rows.filter((row) => row.status === 'COMPLETED')
        } else if (status === 'open') {
          rows = rows.filter((row) => row.status !== 'COMPLETED')
        }
        rows.sort((left, right) => left.job_number.localeCompare(right.job_number))
        const start = (pageNumber - 1) * pageSize
        const slice = rows.slice(start, start + pageSize)
        return json(200, {
          count: rows.length,
          next: start + pageSize < rows.length ? `/api/v1/jobs/?page=${pageNumber + 1}` : null,
          previous: pageNumber > 1 ? `/api/v1/jobs/?page=${pageNumber - 1}` : null,
          results: slice,
        })
      }
      if (pathname === '/api/v1/jobs/lookup/' || pathname === '/api/v1/jobs/scan/') {
        const code = parsed.searchParams.get('code')
        if (world.scanLookupFailure && pathname === '/api/v1/jobs/scan/') {
          const failure = world.scanLookupFailure
          world.scanLookupFailure = null
          return json(failure.status, { error: failure })
        }
        const release = world.holdLookup?.[code]
        if (release) await new Promise((resolve) => { release.push(resolve) })
        world.lookupFinished?.push(code)
        const found = Object.values(world.jobs).find((row) => row.job_number === code)
        if (pathname === '/api/v1/jobs/lookup/') {
          return found
            ? json(200, found)
            : json(404, { error: { code: 'not_found', message: 'Unknown job.', details: null } })
        }
        if (found) {
          return json(200, {
            code, outcome: 'job', message: '', job: found, product: null, order: null,
            choices: [], operation: null, operations: [], quantity_mode: null,
            suggested_quantity: null, can_create: false,
          })
        }
        if (world.scans?.[code]) return json(200, { code, ...world.scans[code] })
        return json(200, {
          code, outcome: 'none',
          message: `Nothing matches ${code}. Choose the product from the catalogue.`,
          job: null, product: null, order: null, choices: [],
          operation: world.scanOperation || { id: 'o', code: 'OP20', name: 'Assemble' },
          operations: [], quantity_mode: null, suggested_quantity: null, can_create: false,
        })
      }
      if (pathname === '/api/v1/products/') {
        const term = (parsed.searchParams.get('search') || '').toLowerCase()
        const rows = (world.products || []).filter((product) => (
          !term || product.code.toLowerCase().includes(term) || product.name.toLowerCase().includes(term)
        ))
        return json(200, page(rows))
      }
      if (pathname === '/api/v1/jobs/from-scan/' && options.method === 'POST') {
        const body = JSON.parse(options.body)
        posts.push({ url: path, body })
        if (world.scanFailure) {
          const failure = world.scanFailure
          world.scanFailure = null
          return json(failure.status, { error: failure })
        }
        if (world.scanReply) return json(world.scanReply.status, world.scanReply.body)
        const created = job({
          id: 'job-new',
          job_number: body.code,
          product_name: 'Created product',
          quantity_mode: body.planned_quantity > 1 ? 'BATCH' : 'SINGLE_UNIT',
          planned_quantity: body.planned_quantity || 1,
          current_planned_quantity: body.planned_quantity || 1,
          status: 'IN_PROGRESS',
          current_session: 'sess-new',
          current_session_status: 'ACTIVE',
        })
        world.jobs[created.id] = created
        const session = sessionFor(created, 'ACTIVE', 'sess-new')
        world.station.current_session = session
        world.station.unfinished_jobs = [...(world.station.unfinished_jobs || []), created]
        return json(201, {
          outcome: 'created', message: '', created: true, started: true,
          job: created, session, events: [],
        })
      }
      if (pathname.includes('/quality/events')) return json(200, page(world.qualityEvents || []))
      if (pathname.endsWith('/quality/')) {
        const id = pathname.split('/')[4]
        return json(200, world.quality || {
          job: id, processed: world.jobs[id]?.processed_total ?? 0,
          first_pass_good: 0, rework_required: 0, rework_accepted: 0, rework_scrap: 0,
          first_pass_scrap: 0, scrap: 0, final_accepted: 0, unclassified: world.jobs[id]?.processed_total ?? 0,
          rework_unresolved: 0, unresolved: world.jobs[id]?.processed_total ?? 0,
          first_pass_yield: null, final_yield: null, scrap_rate: null, rework_rate: null,
          flags: [], quality_definition: 'FPY_V1',
        })
      }
      if (pathname === '/api/v1/quality/reasons/') return json(200, page(world.qualityReasons || []))
      if (pathname.match(/^\/api\/v1\/workstations\/[^/]+\/chat\/$/) && options.method !== 'POST') {
        return json(200, { messages: world.chatMessages || [] })
      }
      if (pathname.endsWith('/events/')) return json(200, page(world.events))
      if (pathname.endsWith('/time/')) {
        const paused = Boolean(world.jobs['job-1'].open_pause)
        return json(200, {
          as_of: '2026-12-09T10:20:00.000Z',
          production_elapsed_seconds: 900,
          recorded_interruption_seconds: paused || world.lastInterruption ? 180 : 0,
          net_productive_seconds: paused ? 720 : 900,
          scheduled_non_production_seconds: 0,
          open_interruption: paused,
        })
      }
      if (pathname === '/api/v1/interruptions/') {
        const row = world.jobs['job-1']
        const open = row.open_pause
        const item = open ? {
          id: open.pause_event,
          job: row.id,
          job_number: row.job_number,
          started_at: open.started_at,
          ended_at: null,
          duration_seconds: 180,
          reason: open.reason_name ? { name: open.reason_name, code: open.reason_code } : null,
          classification_status: 'UNVERIFIED',
          data_quality: open.reason_name ? 'ONGOING' : 'ONGOING_UNCLASSIFIED',
        } : world.lastInterruption
        return json(200, page(item ? [item] : []))
      }
      if (pathname.startsWith('/api/v1/jobs/')) {
        const id = pathname.split('/')[4]
        return world.jobs[id]
          ? json(200, world.jobs[id])
          : json(404, { error: { code: 'not_found', message: 'Unknown job.', details: null } })
      }
      if (pathname === '/api/v1/reason-codes/') {
        const kind = parsed.searchParams.get('kind')
        const rows = world.reasons.filter((reason) => !kind || reason.kind === kind)
        return json(200, page(rows))
      }
      if (options.method === 'POST' && path.startsWith('/api/v1/production/')) {
        const body = JSON.parse(options.body)
        const recorded = {
          url: path,
          key: options.headers['Idempotency-Key'],
          body,
        }
        posts.push(recorded)
        if (failNext === 'network') {
          failNext = null
          throw new TypeError('Failed to fetch')
        }
        if (failNext === 'hang') return new Promise(() => {})
        if (failNext) {
          const failure = failNext
          failNext = null
          if (failure.status === 401) currentUser = null
          return json(failure.status, { error: failure })
        }
        return json(201, applyCommand(path, body))
      }
      if (options.method === 'POST' && path.startsWith('/api/v1/quality/')) {
        const body = JSON.parse(options.body)
        posts.push({ url: path, key: options.headers['Idempotency-Key'], body })
        if (failNext === 'network') {
          failNext = null
          throw new TypeError('Failed to fetch')
        }
        const account = {
          ...(world.quality || {}),
          job: body.job,
          unclassified: Math.max(0, (world.quality?.unclassified ?? 0) - body.quantity),
        }
        world.quality = account
        world.qualityEvents = [{
          id: `q-${posts.length}`, disposition: 'FIRST_PASS_SCRAP', quantity: body.quantity,
          reason_name: 'Damaged component',
        }, ...(world.qualityEvents || [])]
        return json(201, { events: [], session: null, job: world.jobs[body.job], quality: account })
      }
      if (pathname === '/api/v1/participation/suggested-shift/') {
        return json(200, world.suggestion || {
          status: 'ok',
          shift: { id: 'shift-1', name: 'Days' },
          segment_kind: 'production',
          conflicts: [],
          workstation: { id: 'st-1', code: 'ST-01', name: 'Bench 1' },
        })
      }
      if (pathname === '/api/v1/participation/coverage/') {
        if (world.coverage) return json(200, world.coverage)
        const session = world.station.current_session
        const running = session?.state === 'ACTIVE'
        return json(200, {
          production_running: running,
          unattended: running,
          session_state: session?.state || null,
          job: session ? {
            id: session.job,
            job_number: world.jobs[session.job]?.job_number || '',
          } : null,
          intervals: [],
          uncertain_intervals: world.uncertainIntervals || [],
        })
      }
      if (pathname === '/api/v1/participation/start/' && options.method === 'POST') {
        const body = JSON.parse(options.body)
        posts.push({ url: path, body })
        const interval = {
          id: 'int-1',
          operator: { id: 1, username: currentUser.username },
          scheduled_shift: { id: body.shift, name: world.suggestion?.shift?.name || 'Days' },
          job: null,
          ended_at: null,
          reconciliation: 'confirmed',
          data_quality: 'CONFIRMED',
          workstation: { id: 'st-1', code: 'ST-01', name: 'Bench 1' },
        }
        const session = world.station.current_session
        world.coverage = {
          production_running: session?.state === 'ACTIVE',
          unattended: false,
          session_state: session?.state || null,
          job: session ? { id: session.job, job_number: world.jobs[session.job]?.job_number || '' } : null,
          intervals: [interval],
          uncertain_intervals: world.uncertainIntervals || [],
        }
        return json(201, { ...interval, transferred_from: world.transferredFrom })
      }
      if (pathname === '/api/v1/participation/join/' && options.method === 'POST') {
        const body = JSON.parse(options.body)
        posts.push({ url: path, body })
        const current = world.coverage?.intervals?.[0]
        if (current?.job?.id === body.job) {
          return json(409, { error: { code: 'already_joined', message: 'This operator is already on that job.', details: null } })
        }
        const interval = {
          id: 'int-joined',
          operator: current?.operator || { id: 1, username: currentUser.username },
          scheduled_shift: current?.scheduled_shift || { id: 'shift-1', name: 'Days' },
          job: { id: body.job, job_number: world.jobs[body.job]?.job_number || 'J-100' },
          ended_at: null,
          reconciliation: 'confirmed',
          data_quality: 'CONFIRMED',
          workstation: { id: 'st-1', code: 'ST-01', name: 'Bench 1' },
        }
        const session = world.station.current_session
        world.coverage = {
          ...(world.coverage || {}),
          production_running: session?.state === 'ACTIVE',
          unattended: false,
          intervals: [interval],
          uncertain_intervals: world.uncertainIntervals || [],
        }
        if (world.learning) world.learning = { ...world.learning, staffing_arrangement: 'ONE' }
        return json(200, interval)
      }
      if (pathname === '/api/v1/participation/leave/' && options.method === 'POST') {
        const body = JSON.parse(options.body)
        posts.push({ url: path, body })
        const current = world.coverage?.intervals?.[0]
        const interval = {
          ...(current || {}),
          id: 'int-open',
          job: null,
          ended_at: null,
          operator: current?.operator || { username: currentUser.username },
          scheduled_shift: current?.scheduled_shift || { id: 'shift-1', name: 'Days' },
        }
        world.coverage = { ...(world.coverage || {}), intervals: [interval], unattended: false }
        return json(200, interval)
      }
      if (pathname === '/api/v1/participation/end/' && options.method === 'POST') {
        posts.push({ url: path, body: {} })
        const session = world.station.current_session
        const running = session?.state === 'ACTIVE'
        world.coverage = {
          production_running: running,
          unattended: running,
          session_state: session?.state || null,
          job: session ? { id: session.job, job_number: world.jobs[session.job]?.job_number || '' } : null,
          intervals: [],
          uncertain_intervals: [],
        }
        return json(200, { intervals: [] })
      }
      if (pathname === '/api/v1/participation/reconcile/' && options.method === 'POST') {
        const body = JSON.parse(options.body)
        posts.push({ url: path, body })
        const session = world.station.current_session
        const running = session?.state === 'ACTIVE'
        world.coverage = {
          ...(world.coverage || {}),
          production_running: running,
          uncertain_intervals: (world.coverage?.uncertain_intervals || [])
            .filter((row) => row.id !== body.interval_id),
        }
        return json(200, {
          id: body.interval_id,
          data_quality: 'CONFIRMED',
          reconciliation: 'confirmed',
          ended_at: body.ended_at || '2026-01-13T14:00:00.000Z',
        })
      }
      if (/^\/api\/v1\/learning\/jobs\//.test(pathname)) {
        return json(200, world.learning || {
          learning_mode: true, valid_observations: 3, min_observations: 10, open_rework: false,
        })
      }
      if (pathname === '/api/v1/oee/operator-panel/') {
        const scope = parsed.searchParams.get('scope') || 'run'
        const body = world.operatorPanel?.[scope] || operatorPanelBody(scope, world)
        return json(200, body)
      }
      if (options.method === 'POST' && path.startsWith('/api/v1/learning/rework-time/')) {
        const body = JSON.parse(options.body)
        posts.push({ url: path, key: options.headers['Idempotency-Key'], body })
        world.learning = {
          ...(world.learning || {
            learning_mode: true, valid_observations: 3, min_observations: 10,
          }),
          open_rework: path.endsWith('/start/'),
        }
        return json(201, {
          rework_time: {
            id: 'rw-1', session: body.session, started_at: body.occurred_at,
            ended_at: path.endsWith('/end/') ? body.occurred_at : null,
          },
        })
      }
      if (pathname === '/api/v1/schedules/current/') {
        return json(200, schedulePayload())
      }
      if (pathname === '/api/v1/schedules/entries/' && options.method === 'POST') {
        const body = JSON.parse(options.body)
        posts.push({ url: path, body })
        const row = world.jobs[body.job]
        if (!row) {
          return json(404, { error: { code: 'not_found', message: 'Unknown job.', details: null } })
        }
        if (row.status === 'COMPLETED') {
          return json(409, { error: { code: 'job_completed', message: 'That job is finished.', details: null } })
        }
        const existing = world.schedule.entries.find((entry) => entry.job.id === body.job)
        if (existing) {
          return json(200, { schedule: schedulePayload(), added: false, entry_id: existing.id })
        }
        world.schedule.id = world.schedule.id || 'sched-1'
        const entry = { id: `entry-${body.job}`, done: false, job: row }
        world.schedule.entries.push(entry)
        return json(201, { schedule: schedulePayload(), added: true, entry_id: entry.id })
      }
      if (pathname === '/api/v1/schedules/from-scan/' && options.method === 'POST') {
        const body = JSON.parse(options.body)
        posts.push({ url: path, body })
        const created = job({
          id: 'job-sched',
          job_number: body.code,
          product_name: 'Created product',
          quantity_mode: body.planned_quantity > 1 ? 'BATCH' : 'SINGLE_UNIT',
          planned_quantity: body.planned_quantity || 1,
          current_planned_quantity: body.planned_quantity || 1,
          status: 'NOT_STARTED',
          current_session: null,
          current_session_status: null,
        })
        world.jobs[created.id] = created
        world.schedule.id = 'sched-1'
        const entry = { id: 'entry-sched', done: false, job: created }
        world.schedule.entries.push(entry)
        return json(201, {
          schedule: schedulePayload(),
          added: true,
          entry_id: entry.id,
          created: true,
          started: false,
          outcome: 'created',
          message: '',
          job: created,
        })
      }
      if (pathname === '/api/v1/schedules/reorder/' && options.method === 'POST') {
        const body = JSON.parse(options.body)
        posts.push({ url: path, body })
        const byId = new Map(world.schedule.entries.map((entry) => [entry.id, entry]))
        const open = body.entries.map((id) => byId.get(id)).filter(Boolean)
        const done = world.schedule.entries.filter((entry) => (
          entry.done || entry.job?.status === 'COMPLETED'
        ))
        world.schedule.entries = [...open, ...done]
        return json(200, { schedule: schedulePayload() })
      }
      if (options.method === 'DELETE' && pathname.startsWith('/api/v1/schedules/entries/')) {
        const id = pathname.split('/').filter(Boolean).pop()
        posts.push({ url: path, method: 'DELETE' })
        world.schedule.entries = world.schedule.entries.filter((entry) => entry.id !== id)
        return json(200, { schedule: schedulePayload() })
      }
      if (pathname === '/api/v1/oee/workstations/st-1/today/') {
        const factor = (numerator, denominator) => ({
          available: true, numerator, denominator,
        })
        return json(200, world.overviewWorkstations?.[0] || {
          oee: factor(80, 100),
          availability: factor(90, 100),
          performance: factor(4, 5),
          quality: factor(95, 100),
        })
      }
      if (pathname === '/api/v1/oee/workstations/st-1/timeline/') {
        const date = parsed.searchParams.get('date') || '2026-12-09'
        return json(200, {
          date,
          calendar_status: 'ok',
          window: { start: `${date}T00:00:00.000Z`, end: `${date}T23:59:59.000Z` },
          shifts: [],
          segments: [],
          markers: [],
          gaps: [],
          totals: {},
        })
      }
      if (pathname === '/api/v1/oee/workstations/st-1/jobs/') {
        const date = parsed.searchParams.get('date') || '2026-12-09'
        const rows = world.dayJobs?.[date] || []
        const next = new Date(`${date}T00:00:00.000Z`)
        next.setUTCDate(next.getUTCDate() + 1)
        return json(200, {
          date,
          window: {
            start: `${date}T00:00:00.000Z`,
            end: next.toISOString(),
          },
          rule: 'A job is listed when it had a production session on this day.',
          jobs: rows,
        })
      }
      const lossDay = (parsed.searchParams.get('date_from') || '').slice(0, 10)
      if (pathname === '/api/v1/interruptions/summary/') {
        return json(200, world.interruptionSummaryByDay?.[lossDay] || world.interruptionSummary || {
          by_reason: [{
            id: 'reason-wait', code: 'WAIT', name: 'Waiting for material', seconds: 180, count: 2,
          }],
        })
      }
      if (pathname === '/api/v1/quality/summary/') {
        return json(200, world.qualitySummaryByDay?.[lossDay] || world.qualitySummary || { by_reason: [] })
      }
      if (pathname === '/api/v1/workstations/st-1/pull-queue/' && world.pullQueue) {
        return json(200, world.pullQueue)
      }
      return json(404, { error: { code: 'not_found', message: 'Not found.', details: null } })
    })
  })

  afterEach(() => {
    clock.now = originalNow
    clock.key = originalKey
    resetInflight()
    vi.restoreAllMocks()
  })

  function applyCommand(path, body) {
    const row = world.jobs[body.job] || Object.values(world.jobs).find((item) => item.current_session === body.session) || world.jobs['job-1']
    if (path.endsWith('/start/')) {
      const next = world.jobs[body.job]
      const active = sessionFor(next, 'ACTIVE', `sess-${next.id}`)
      next.status = 'IN_PROGRESS'
      next.current_session = active.id
      next.current_session_status = 'ACTIVE'
      world.station.current_session = active
      if (body.job !== 'job-1' && world.jobs['job-1'].current_session_status === 'ACTIVE') {
        world.jobs['job-1'].status = 'SUSPENDED'
        world.jobs['job-1'].current_session = null
        world.jobs['job-1'].current_session_status = null
      }
      return { events: [], session: active, job: next }
    }
    if (path.endsWith('/pause/')) {
      row.current_session_status = 'PAUSED'
      row.open_pause = {
        pause_event: 'pause-1', started_at: '2026-12-09T10:05:00.000Z',
        classification: 'UNKNOWN_INTERRUPTION', classification_status: 'UNVERIFIED',
        reason: null, reason_code: null, reason_name: null,
      }
      world.station.current_session = { ...world.station.current_session, state: 'PAUSED' }
      return { events: [], session: world.station.current_session, job: row }
    }
    if (path.endsWith('/pause-reason/')) {
      row.open_pause = { ...row.open_pause, reason: body.reason, reason_code: 'MAT', reason_name: 'Waiting for material' }
      return { events: [], session: world.station.current_session, job: row }
    }
    if (path.endsWith('/resume/')) {
      const pause = row.open_pause
      world.lastInterruption = {
        id: pause?.pause_event || 'pause-1',
        job: row.id,
        job_number: row.job_number,
        started_at: pause?.started_at,
        ended_at: '2026-12-09T10:08:00.000Z',
        duration_seconds: 180,
        reason: pause?.reason_name ? { name: pause.reason_name, code: pause.reason_code } : null,
        classification_status: 'UNVERIFIED',
        data_quality: pause?.reason_name ? 'RECORDED' : 'UNCLASSIFIED',
      }
      row.current_session_status = 'ACTIVE'
      row.open_pause = null
      world.station.current_session = { ...world.station.current_session, state: 'ACTIVE' }
      return { events: [], session: world.station.current_session, job: row }
    }
    if (path.endsWith('/quantity/')) {
      const next = body.method === 'CUMULATIVE' ? body.value : row.processed_total + body.value
      if (next > row.planned_quantity && !body.confirm_over_production) {
        failNext = null
        posts.pop()
        return null
      }
      row.processed_total = next
      row.good_total = next
      return { events: [], session: world.station.current_session, job: row }
    }
    if (path.endsWith('/suspend/')) {
      row.status = 'SUSPENDED'
      row.current_session = null
      row.current_session_status = null
      world.station.current_session = null
      return { events: [], session: null, job: row }
    }
    if (path.endsWith('/complete/')) {
      if (body.final_quantity) {
        const added = body.final_quantity.method === 'CUMULATIVE'
          ? body.final_quantity.value
          : row.processed_total + body.final_quantity.value
        row.processed_total = added
        row.good_total = added
      }
      const batchComplete = world.batchComplete && Number(world.station.step_sequence) > 1
      row.status = batchComplete ? 'SUSPENDED' : 'COMPLETED'
      row.current_session_status = null
      row.current_session = null
      row.short_closed = !batchComplete && row.processed_total < row.planned_quantity
      row.over_produced = row.processed_total > row.planned_quantity
      const ended = sessionFor(row, 'ENDED', world.station.current_session?.id || 'sess-1')
      world.station.current_session = null
      world.events = [{
        id: 'ev-complete', event_type: batchComplete ? 'SESSION_SUSPENDED' : 'JOB_COMPLETED',
        ...(batchComplete ? { batch_complete: true } : {}), occurred_at: '2026-12-09T11:00:00.000Z',
        operator_name: 'Sam Lee', station_name: 'Bench 1', quantity: null,
        quantity_method: null, quantity_entered: null, reason_name: null,
      }, ...(world.events || [])]
      return { events: world.events, session: ended, job: row }
    }
    return { events: [], session: world.station.current_session, job: row }
  }

  function markOnShift(jobId = null) {
    const interval = {
      id: 'int-1',
      operator: { id: 1, username: currentUser.username, display_name: currentUser.display_name },
      scheduled_shift: { id: 'shift-1', name: 'Days' },
      job: jobId ? { id: jobId, job_number: world.jobs[jobId]?.job_number || '' } : null,
      ended_at: null,
      reconciliation: 'confirmed',
      data_quality: 'CONFIRMED',
      workstation: { id: 'st-1', code: 'ST-01', name: 'Bench 1' },
    }
    const session = world.station.current_session
    world.coverage = {
      production_running: session?.state === 'ACTIVE',
      unattended: false,
      session_state: session?.state || null,
      job: session ? {
        id: session.job,
        job_number: world.jobs[session.job]?.job_number || '',
        status: world.jobs[session.job]?.status,
      } : null,
      intervals: [interval],
      uncertain_intervals: world.uncertainIntervals || [],
    }
  }

  function running(overrides = {}) {
    const row = world.jobs['job-1']
    Object.assign(row, {
      status: 'IN_PROGRESS',
      current_session: 'sess-1',
      current_session_status: 'ACTIVE',
      ...overrides,
    })
    if (Number.isInteger(row.processed_total) && !Number.isInteger(row.good_total)) {
      row.good_total = row.processed_total
    }
    if (overrides.planned_quantity !== undefined && overrides.current_planned_quantity === undefined) {
      row.current_planned_quantity = overrides.planned_quantity
    }
    if (Number.isInteger(overrides.processed_total) && overrides.good_total === undefined) {
      row.good_total = overrides.processed_total
    }
    world.station.current_session = sessionFor(row, overrides.current_session_status || 'ACTIVE')
    world.station.unfinished_jobs = [row, world.jobs['job-2']]
  }

  function schedulePayload() {
    const mapped = world.schedule.entries.map((entry, index) => ({
      ...entry,
      position: index + 1,
      done: Boolean(entry.done || entry.job?.status === 'COMPLETED'),
    }))
    const open = mapped.filter((entry) => !entry.done)
    const completedFromEntries = mapped.filter((entry) => entry.done)
    const completed = completedFromEntries.length > 0
      ? completedFromEntries
      : (world.schedule.completed_entries || []).map((entry, index) => ({
        ...entry,
        position: index + 1,
        done: true,
      }))
    return {
      ...world.schedule,
      entries: open,
      completed_entries: completed,
    }
  }

  function jobCardName(name) {
    return (accessibleName) => accessibleName.startsWith(name) && accessibleName.includes('View')
  }

  function renderOnShift(jobId = null) {
    markOnShift(jobId)
    return renderScreen()
  }

  function productionPosts() {
    return posts.filter((post) => String(post.url).includes('/production/'))
  }

  function scanCreatePosts() {
    return posts.filter((post) => String(post.url).includes('/jobs/from-scan/'))
  }

  async function openJob(name = 'J-100') {
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: jobCardName(name) }))
    return user
  }

  it('lets a supervisor choose the workstation and an operator use the saved one', async () => {
    localStorage.clear()
    currentUser = SUPERVISOR
    renderScreen()
    expect(await screen.findByRole('heading', { name: 'Choose a production cell' })).toBeInTheDocument()
    await userEvent.setup().click(await screen.findByRole('button', { name: /Bench 1/ }))
    expect(await screen.findByRole('button', { name: jobCardName('J-100') })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Change production cell' })).toBeInTheDocument()
  })

  function setupCellDirectory() {
    world.bench2 = { ...world.station, id: 'st-2', code: 'WS2', name: 'WS2', step_sequence: 2 }
    world.bench3 = { ...world.station, id: 'st-3', code: 'WS3', name: 'WS3', step_sequence: 3 }
    const cell = {
      id: 'flow-1', code: 'C100', name: 'Cell 100', area_id: 'area-1', area_name: 'Assembly A',
      stations: [
        { id: 'st-1', code: 'WS1', name: 'WS1', step_sequence: 1 },
        world.bench2, { ...world.bench3, is_output_station: true },
      ],
    }
    const solo = {
      id: 'solo-1', code: 'C13A', name: 'Cell 13A', area_id: 'area-2', area_name: 'Assembly B',
      stations: [world.station],
    }
    world.cellDirectory = { cells: [cell], standalone_stations: [] }
    world.cellCockpit = {
      cell, shift: { name: 'Morning', starts_at: '2026-12-09T06:00:00Z', ends_at: '2026-12-09T14:00:00Z' },
      stations: cell.stations.map((station, index) => ({
        ...station, status: ['running', 'down', 'idle'][index],
        operators: index === 1 ? ['Sam Lee'] : [],
        job: index === 1 ? { product_code: 'WIDGET-A100', good_quantity: 8, planned_quantity: 10 } : null,
      })),
      wip: [{ from_station_id: 'st-1', to_station_id: 'st-2', available: 3 },
        { from_station_id: 'st-2', to_station_id: 'st-3', available: 0 }],
      timeline: [{ station_id: 'st-2', segments: [{ state: 'running',
        start: '2026-12-09T06:00:00Z', end: '2026-12-09T08:00:00Z' }] }],
      orders: [{ id: 'order-1', product_code: 'WIDGET-A100', planned_quantity: 10, good_quantity: 5, steps: [] }],
      metrics: { oee: 82, good_quantity: 5, planned_quantity: 7, downtime_seconds: 120, scrap_quantity: 1 },
      downtime: [{ reason: 'Waiting for material', seconds: 120, stations: [{ station_id: 'st-2', seconds: 120 }] }],
      scrap: [{ reason: 'Damaged', quantity: 1, unit: 'pcs', stations: [{ station_id: 'st-1', quantity: 1 }] }],
      hourly: [{ starts_at: '2026-12-09T06:00:00Z', ends_at: '2026-12-09T07:00:00Z', good_quantity: 5 }],
      messages: [{ id: 'message-1', station_name: 'WS3', author: 'Sam Lee', body: 'Ready for handover', created_at: '2026-12-09T08:00:00Z' }],
      events: [{ id: 'event-1', station_name: 'WS2', description: 'Downtime started', occurred_at: '2026-12-09T09:00:00Z' }],
    }
    return { cell, solo }
  }

  it('groups single-workstation cells by area and opens the existing direct cockpit', async () => {
    localStorage.clear()
    currentUser = SUPERVISOR
    const { solo } = setupCellDirectory()
    world.cellDirectory.cells = [solo]
    const user = userEvent.setup()
    renderScreen()
    expect(await screen.findByRole('heading', { name: 'Assembly B' })).toBeVisible()
    await user.click(screen.getByRole('button', { name: 'Cell 13A · 1 station' }))
    expect(await screen.findByRole('heading', { name: 'Job Scanner' })).toBeVisible()
    expect(screen.queryByRole('region', { name: 'Cell live cockpit' })).not.toBeInTheDocument()
    expect(screen.queryByRole('navigation', { name: 'Workstation benches' })).not.toBeInTheDocument()
    expect(gets.some(({ pathname }) => pathname.endsWith('/cockpit/'))).toBe(false)
  })

  it('opens the multi-workstation overview with live data and lets operators navigate benches without posting', async () => {
    localStorage.clear()
    currentUser = SUPERVISOR
    setupCellDirectory()
    const user = userEvent.setup()
    renderScreen()
    expect(await screen.findByRole('heading', { name: 'Assembly A' })).toBeVisible()
    await user.click(screen.getByRole('button', { name: 'Cell 100 · 3 stations' }))
    const flow = await screen.findByRole('region', { name: 'Workstation flow' })
    expect(within(flow).getByText('3 WIP')).toBeVisible()
    expect(within(flow).getByText('0 WIP')).toBeVisible()
    expect(within(flow).getByText('Down')).toBeVisible()
    expect(within(flow).getByText('Sam Lee')).toBeVisible()
    expect(screen.getByText('82%')).toBeVisible()
    expect(screen.getByText('WS2: 2 min')).toBeVisible()
    expect(screen.getByText('WS1: 1 pcs')).toBeVisible()
    expect(screen.getByText('Ready for handover')).toBeVisible()
    expect(screen.getByRole('button', { name: 'Chat', exact: true })).toHaveAttribute('aria-pressed', 'true')
    await user.click(screen.getByRole('button', { name: 'Events', exact: true }))
    expect(screen.getByText('Downtime started')).toBeVisible()
    const timeline = screen.getByRole('region', { name: 'Shift timeline' })
    expect(within(timeline).getByLabelText('06:00–08:00 · Running')).toHaveStyle({ width: '25%' })
    await user.click(within(flow).getByRole('button', { name: 'Open WS3 bench' }))
    let nav = await screen.findByRole('navigation', { name: 'Workstation benches' })
    expect(within(nav).getByRole('button', { name: 'WS3' })).toHaveAttribute('aria-current', 'location')
    expect(screen.queryByRole('complementary', { name: 'Location chat and shift events', hidden: true })).not.toBeInTheDocument()
    await user.click(within(nav).getByRole('button', { name: 'WS2' }))
    nav = await screen.findByRole('navigation', { name: 'Workstation benches' })
    expect(within(nav).getByRole('button', { name: 'WS2' })).toHaveAttribute('aria-current', 'location')
    await user.click(within(nav).getByRole('button', { name: /Cell 100 Overview/ }))
    expect(await screen.findByRole('heading', { name: 'Cell 100' })).toBeVisible()
    expect(posts).toHaveLength(0)
  })

  it('posts a cell handover note with a photo without selecting a destination', async () => {
    setupCellDirectory()
    const photo = new File(['image'], 'handover.jpg', { type: 'image/jpeg' })
    vi.spyOn(chatImage, 'resizeImageFile').mockResolvedValue(photo)
    vi.stubGlobal('URL', Object.assign(class extends URL {}, {
      createObjectURL: vi.fn(() => 'blob:handover'),
      revokeObjectURL: vi.fn(),
    }))
    try {
      const user = userEvent.setup()
      renderScreen('/operator?cell=flow-1')
      const message = await screen.findByLabelText('Message')
      expect(screen.queryByRole('combobox', { name: 'Workstation' })).not.toBeInTheDocument()
      await user.upload(screen.getByLabelText('Attach photo'), photo)
      expect(await screen.findByAltText('Photo preview')).toBeVisible()
      await user.type(message, 'Cell handover')
      await user.click(screen.getByRole('button', { name: 'Post note' }))
      expect(await screen.findByAltText('Photo attached to message')).toBeVisible()
      expect(screen.getByText('Cell handover')).toBeVisible()
      expect(posts).toHaveLength(1)
      expect(posts[0].url).toBe('/api/v1/cells/flow-1/chat/')
      expect(posts[0].body.get('image')).toEqual(photo)
      expect(posts[0].body.has('workstation')).toBe(false)
    } finally {
      vi.unstubAllGlobals()
    }
  })

  it('cannot open a station outside the linked cell and respects a browser bench pin on reload', async () => {
    currentUser = SUPERVISOR
    setupCellDirectory()
    const unauthorized = renderScreen('/operator?cell=flow-1&station=other')
    expect(await screen.findByText('This cell or workstation is not available.')).toBeVisible()
    expect(gets.some(({ pathname }) => pathname === '/api/v1/stations/other/')).toBe(false)
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'Choose a production cell' }))
    expect(await screen.findByRole('heading', { name: 'Choose a production cell' })).toBeVisible()
    unauthorized.unmount()
    const pinned = renderScreen('/operator?cell=flow-1&station=st-3')
    await user.click(await screen.findByRole('button', { name: 'Pin this workstation on this screen' }))
    expect(screen.getByRole('button', { name: 'Unpin this workstation' })).toHaveAttribute('aria-pressed', 'true')
    pinned.unmount()
    renderScreen()
    const nav = await screen.findByRole('navigation', { name: 'Workstation benches' })
    expect(within(nav).getByRole('button', { name: 'WS3' })).toHaveAttribute('aria-current', 'location')
  })

  it('lays the home screen out for a scan and active job groups', async () => {
    renderScreen()
    expect(await screen.findByRole('heading', { name: 'Job Scanner' })).toBeInTheDocument()
    expect(screen.getByLabelText('Scan barcode or enter job')).toHaveFocus()
    expect(screen.getByPlaceholderText('Scan barcode or enter job')).toBe(screen.getByLabelText('Scan barcode or enter job'))
    expect(screen.getByText(/Scanning a job selects it. Start begins it/)).toBeInTheDocument()
    expect(screen.getByRole('region', { name: 'Current workstation' })).toHaveTextContent('Bench 1 (ST-01)')
    expect(screen.queryByRole('button', { name: 'Change production cell' })).not.toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Active' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Suspended' })).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Completed' })).not.toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'My schedule' })).toBeInTheDocument()
    expect(await screen.findByText('No jobs on this list yet.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Add to schedule' })).toBeInTheDocument()
    expect(await screen.findByTestId('count-active')).toHaveTextContent('2')
    expect(screen.getByTestId('count-suspended')).toHaveTextContent('0')
    expect(screen.getByText('No suspended jobs')).toBeInTheDocument()
    expect(screen.getByText('Paused jobs will be listed here.')).toBeInTheDocument()
    const listed = screen.getByRole('button', { name: jobCardName('J-100') })
    expect(listed).toHaveTextContent('Widget')
    expect(listed).toHaveTextContent('Assemble')
    expect(listed).toHaveTextContent('Bench 1')
    expect(listed).toHaveTextContent('Planned 40')
    expect(listed).toHaveTextContent('Not started')
  })

  it('hides the events rail on Jobs & Schedule and opens the running job on Live Cockpit', async () => {
    running()
    renderScreen()
    expect(await screen.findByRole('tab', { name: 'Jobs & Schedule' })).toHaveAttribute('aria-selected', 'true')
    expect(screen.getByRole('heading', { name: 'My schedule' })).toBeInTheDocument()
    expect(document.getElementById('operator-rail')).toHaveAttribute('hidden')
    expect(screen.queryByTestId('operator-cockpit')).not.toBeInTheDocument()

    const user = userEvent.setup()
    await user.click(screen.getByRole('tab', { name: 'Live Cockpit' }))
    expect(await screen.findByTestId('operator-cockpit')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'WIDGET-A100 · Widget' })).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: 'Live Cockpit' })).toHaveAttribute('aria-selected', 'true')
    expect(document.getElementById('operator-rail')).not.toHaveAttribute('hidden')

    await user.click(screen.getByRole('button', { name: 'Switch job' }))
    expect(screen.getByRole('tab', { name: 'Jobs & Schedule' })).toHaveAttribute('aria-selected', 'true')
    expect(screen.getByRole('heading', { name: 'My schedule' })).toBeInTheDocument()
    expect(screen.queryByTestId('operator-cockpit')).not.toBeInTheDocument()
    expect(document.getElementById('operator-rail')).toHaveAttribute('hidden')
  })

  it('opens a paused job when Live Cockpit is selected', async () => {
    running({ current_session_status: 'PAUSED' })
    renderScreen()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('tab', { name: 'Live Cockpit' }))
    expect(await screen.findByTestId('operator-cockpit')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Downtime in progress' })).toBeInTheDocument()
  })

  it('leaves Live Cockpit empty when the workstation has no running job', async () => {
    renderScreen()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('tab', { name: 'Live Cockpit' }))
    expect(await screen.findByRole('heading', { name: 'No job open' })).toBeInTheDocument()
    expect(screen.queryByTestId('operator-cockpit')).not.toBeInTheDocument()
  })

  it('slides to the live cockpit when a job opens and renders workstation analytics', async () => {
    running()
    renderScreen()
    expect(await screen.findByRole('tab', { name: 'Jobs & Schedule' })).toHaveAttribute('aria-selected', 'true')
    const user = await openJob()
    expect(await screen.findByTestId('operator-cockpit')).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: 'Live Cockpit' })).toHaveAttribute('aria-selected', 'true')
    expect(screen.queryByRole('heading', { name: 'My schedule' })).not.toBeInTheDocument()

    await user.click(screen.getByRole('tab', { name: 'Workstation Analytics' }))
    const analytics = await screen.findByTestId('workstation-analytics')
    expect(analytics).toBeInTheDocument()
    expect(screen.getByTestId('ws-oee')).toHaveTextContent('80%')
    expect(analytics).not.toHaveTextContent(/scrap cost|downtime cost|gross margin|sales value|£/i)
    expect(fetch.mock.calls.some(([url]) => String(url).includes('/dashboards/'))).toBe(false)
    expect(screen.getByRole('heading', { name: 'Downtime by reason' })).toBeInTheDocument()
    expect(screen.getByTestId('ws-downtime')).toHaveTextContent('Waiting for material')
    expect(screen.getByRole('link', { name: 'Full history' })).toHaveAttribute('href', '/operator/history')
    expect(document.getElementById('operator-rail')).toHaveAttribute('hidden')
  })

  it('gives workstation analytics the full width and Pareto order', async () => {
    currentUser = SUPERVISOR
    running()
    world.overviewWorkstations = [{
      id: 'st-1',
      name: 'Bench 1',
      code: 'ST-01',
      oee: {
        available: false, numerator: null, denominator: null,
        reason: 'no_approved_standard', reason_label: 'No approved standard',
      },
      availability: {
        available: true, numerator: 72, denominator: 90,
        planned_minutes: 90, operating_minutes: 72, verified_loss_minutes: 18,
      },
      performance: {
        available: false, numerator: null, denominator: null,
        reason: 'learning', reason_label: 'Still in learning',
      },
      quality: { available: true, numerator: 9, denominator: 10 },
    }]
    world.interruptionSummary = {
      by_reason: [
        { id: 'u', name: 'Unclassified', seconds: 60, count: 1 },
        { id: 'break', name: 'Short personal break', seconds: 24 * 60, count: 2 },
        { id: 'fault', name: 'Equipment fault', seconds: 6 * 60, count: 2 },
        { id: 'instr', name: 'Waiting for instructions', seconds: 60, count: 3 },
        { id: 'mat', name: 'Waiting for material', seconds: 21 * 60, count: 4 },
        { id: 'qual', name: 'Quality investigation', seconds: 11 * 60, count: 1 },
      ],
    }
    world.qualitySummary = {
      by_reason: [
        { reason: 'r1', name: 'Surface scratch', disposition: 'FIRST_PASS_SCRAP', quantity: 2 },
        { reason: 'r2', name: 'Wrong component', disposition: 'FIRST_PASS_SCRAP', quantity: 9 },
        { reason: 'r3', name: 'Dimensional', disposition: 'REWORK_SCRAP', quantity: 9 },
        { reason: 'r4', name: 'Fit issue', disposition: 'REWORK_REQUIRED', quantity: 1 },
        { reason: 'r5', name: 'Assembly defect', disposition: 'REWORK_REQUIRED', quantity: 4 },
      ],
    }
    // Earlier days recorded their own losses, so a card showing today's would be wrong.
    world.interruptionSummaryByDay = {
      '2026-12-08': {
        by_reason: [
          { id: 'old-mat', name: 'Waiting on the old line', seconds: 12 * 60, count: 1 },
        ],
      },
    }
    world.qualitySummaryByDay = {
      '2026-12-08': {
        by_reason: [
          { reason: 'old-r1', name: 'Old day scratch', disposition: 'FIRST_PASS_SCRAP', quantity: 3 },
          { reason: 'old-r2', name: 'Old day fit', disposition: 'REWORK_REQUIRED', quantity: 1 },
        ],
      },
    }
    // The 9th holds today's job; the 8th holds one from the day before.
    world.dayJobs = {
      '2026-12-09': [
        {
          id: 'job-1', job_number: 'J-100', status: 'IN_PROGRESS',
          current_session_status: 'ACTIVE', operation_name: 'Assemble',
          planned_quantity: 40, current_planned_quantity: 40, processed_total: 12,
        },
        {
          id: 'job-2', job_number: 'J-200', status: 'NOT_STARTED',
          current_session_status: null, operation_name: 'Assemble',
          planned_quantity: 25, current_planned_quantity: 25, processed_total: 0,
        },
      ],
      '2026-12-08': [
        {
          id: 'job-old', job_number: 'J-999', status: 'COMPLETED',
          current_session_status: null, operation_name: 'Assemble',
          planned_quantity: 10, current_planned_quantity: 10, processed_total: 10,
        },
      ],
    }
    world.operatorPanel = {
      shift: {
        hourly: [
          {
            label: '09:00',
            start: '2026-12-09T09:00:00.000Z',
            availability: { operating_minutes: 40, verified_loss_minutes: 20, planned_minutes: 60 },
            oee: { available: true, numerator: 1, denominator: 2 },
          },
          {
            label: '10:00',
            start: '2026-12-09T10:00:00.000Z',
            availability: { operating_minutes: 50, verified_loss_minutes: 10, planned_minutes: 60 },
            oee: { available: true, numerator: 7, denominator: 10 },
          },
        ],
        bars: {
          downtime: { planned_minutes: 120, operating_minutes: 90, verified_loss_minutes: 30 },
        },
      },
    }
    renderScreen()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('tab', { name: 'Workstation Analytics' }))
    expect(await screen.findByTestId('workstation-analytics')).toBeInTheDocument()
    expect(document.getElementById('operator-rail')).toHaveAttribute('hidden')
    expect(screen.queryByRole('button', { name: 'Events' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Hide events' })).not.toBeInTheDocument()

    expect(screen.getByTestId('ws-oee')).toHaveTextContent('Not available')
    expect(screen.getByTestId('ws-oee')).toHaveTextContent('No approved standard')
    expect(screen.getByTestId('ws-performance')).toHaveTextContent('Still in learning')
    expect(screen.getByTestId('ws-availability')).toHaveTextContent('80%')
    expect(screen.getByTestId('ws-availability')).toHaveTextContent('72 of 90 min planned')
    expect(screen.getByTestId('ws-quality')).toHaveTextContent('90%')
    expect(screen.getByTestId('ws-quality')).toHaveTextContent('9 / 10')

    const time = screen.getByTestId('ws-time-split')
    expect(time).toHaveTextContent('72m')
    expect(time).toHaveTextContent('18m')
    expect(time).toHaveTextContent('90m')
    expect(time).toHaveTextContent('Today')

    const hours = screen.getByTestId('ws-shift-hours')
    expect([...hours.querySelectorAll('.ws-hour-label')].map((node) => node.textContent)).toEqual(['09:00', '10:00'])

    const downtime = screen.getByTestId('ws-downtime')
    expect([...downtime.querySelectorAll('.ws-bar-label')].map((node) => node.textContent)).toEqual([
      'Short personal break',
      'Waiting for material',
      'Quality investigation',
      'Equipment fault',
      'Waiting for instructions',
      'Unclassified',
    ])
    const scrap = screen.getByTestId('ws-scrap')
    expect([...scrap.querySelectorAll('.ws-bar-label')].map((node) => node.textContent)).toEqual([
      'Dimensional',
      'Wrong component',
      'Surface scratch',
    ])

    // The loss cards follow the page's date control, so the reads behind them
    // must be limited to the selected day's window.
    for (const endpoint of ['/api/v1/interruptions/summary/', '/api/v1/quality/summary/']) {
      const call = gets.filter((row) => row.pathname === endpoint).at(-1)
      expect(call, endpoint).toBeTruthy()
      const search = new URLSearchParams(call.search)
      expect(new Date(search.get('date_from')).toISOString(), endpoint).toBe('2026-12-09T00:00:00.000Z')
      expect(new Date(search.get('date_to')).toISOString(), endpoint).toBe('2026-12-10T00:00:00.000Z')
    }
    expect(scrap).not.toHaveTextContent('Assembly defect')
    const rework = screen.getByTestId('ws-rework')
    expect([...rework.querySelectorAll('.ws-bar-label')].map((node) => node.textContent)).toEqual([
      'Assembly defect',
      'Fit issue',
    ])

    const jobs = await screen.findByRole('table', { name: 'Jobs on 2026-12-09' })
    expect(within(jobs).getByText('Running')).toBeInTheDocument()
    expect(within(jobs).getByText('J-200')).toBeInTheDocument()
    expect(within(jobs).queryByText('J-999')).not.toBeInTheDocument()
    expect(within(jobs).getByRole('columnheader', { name: 'Planned' })).toBeInTheDocument()
    expect(within(jobs).getByRole('columnheader', { name: 'Processed' })).toBeInTheDocument()

    // The list follows the page's date control, so the previous day shows that day.
    await user.click(screen.getByRole('button', { name: 'Previous day' }))
    const earlier = await screen.findByRole('table', { name: 'Jobs on 2026-12-08' })
    expect(within(earlier).getByText('J-999')).toBeInTheDocument()
    expect(within(earlier).queryByText('J-100')).not.toBeInTheDocument()

    // The loss cards follow the same control, so they show the earlier day's
    // losses instead of today's.
    const earlierDowntime = screen.getByTestId('ws-downtime')
    await waitFor(() => expect(earlierDowntime).toHaveTextContent('Waiting on the old line'))
    expect(earlierDowntime).not.toHaveTextContent('Waiting for material')
    const earlierScrap = screen.getByTestId('ws-scrap')
    await waitFor(() => expect(earlierScrap).toHaveTextContent('Old day scratch'))
    expect(earlierScrap).not.toHaveTextContent('Dimensional')
    const earlierRework = screen.getByTestId('ws-rework')
    expect(earlierRework).toHaveTextContent('Old day fit')
    expect(earlierRework).not.toHaveTextContent('Assembly defect')
    for (const endpoint of ['/api/v1/interruptions/summary/', '/api/v1/quality/summary/']) {
      const call = gets.filter((row) => row.pathname === endpoint).at(-1)
      const search = new URLSearchParams(call.search)
      expect(new Date(search.get('date_from')).toISOString(), endpoint).toBe('2026-12-08T00:00:00.000Z')
      expect(new Date(search.get('date_to')).toISOString(), endpoint).toBe('2026-12-09T00:00:00.000Z')
    }

    await user.click(screen.getByRole('tab', { name: 'Live Cockpit' }))
    expect(await screen.findByTestId('operator-cockpit')).toBeInTheDocument()
    expect(document.getElementById('operator-rail')).not.toHaveAttribute('hidden')
  })

  it('groups running actions above suspend and complete', async () => {
    running()
    world.events = [{
      id: 'ev-qty',
      event_type: 'QUANTITY_RECORDED',
      occurred_at: '2026-12-09T10:15:00.000Z',
      operator_name: 'Op One',
      station_name: 'Bench 1',
      quantity: 10,
      quantity_method: 'CUMULATIVE',
      quantity_entered: 10,
      reason_name: null,
    }]
    renderScreen()
    const user = await openJob()
    expect(await screen.findByTestId('operator-cockpit')).toBeInTheDocument()
    expect(screen.getByTestId('shift-command-pill')).toBeVisible()
    expect(screen.getByRole('button', { name: 'Record output' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Report downtime' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Record scrap' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Record rework' })).toBeInTheDocument()
    const footer = screen.getByRole('group', { name: 'Job actions' })
    expect(footer).toHaveTextContent('Suspend')
    expect(footer).toHaveTextContent('Complete')
    expect(footer).toHaveTextContent('Switch job')
    expect(screen.getByTestId('target-learning-card')).toBeInTheDocument()
    expect(await screen.findByRole('progressbar', { name: 'Target learning progress' })).toHaveAttribute('value', '3')
    expect(screen.getByText(/activates automatically/i)).toBeInTheDocument()
    expect(screen.getByTestId('target-learning-card')).toHaveTextContent('3 / 10')
    const performance = await screen.findByTestId('run-performance-panel')
    expect(performance).toHaveTextContent('—')
    expect(screen.queryByTestId('run-oee')).not.toBeInTheDocument()
    expect(screen.getByTestId('eta-race-track')).toBeInTheDocument()
    expect(screen.getByTestId('downtime-pareto')).toHaveTextContent('0m downtime — Running clean')
    expect(screen.getByText('Running')).toBeInTheDocument()
    expect(screen.getByTestId('cockpit-progress')).toHaveTextContent('Planned')
    expect(screen.getByTestId('cockpit-progress')).toHaveTextContent('Remaining')
    await waitFor(() => {
      expect(screen.getByRole('heading', { name: 'Location Chat' }).closest('section'))
        .toHaveTextContent('Quantity recorded')
    })
  })

  it('marks rework time from the running job', async () => {
    running()
    renderScreen()
    const user = await openJob()
    await user.click(await screen.findByRole('button', { name: 'Start rework time' }))
    await waitFor(() => expect(posts.at(-1).url).toMatch(/\/learning\/rework-time\/start\//))
    expect(posts.at(-1).body.session).toBe('sess-1')
    expect(posts.at(-1).body).not.toHaveProperty('quantity')
  })

  it('asks an operator to get a supervisor when this device has no workstation', async () => {
    localStorage.clear()
    renderScreen()
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent(/Ask a supervisor to choose the workstation/)
    expect(alert.textContent).not.toMatch(/create a job|add a job|cannot add/i)
    expect(screen.queryByRole('button', { name: 'Change production cell' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /create job/i })).not.toBeInTheDocument()
  })

  it('searches open jobs and a scan selects a job without starting it', async () => {
    renderScreen()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Search jobs' }))
    await user.type(await screen.findByLabelText('Search jobs'), 'J-200')
    expect(await screen.findByRole('button', { name: jobCardName('J-200') })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Back to jobs' }))

    await user.type(screen.getByLabelText('Scan barcode or enter job'), 'J-100')
    await user.click(screen.getByRole('button', { name: 'Find job' }))
    expect(await screen.findByTestId('operator-job-reference')).toHaveTextContent('Job J-100')
    expect(posts).toHaveLength(0)
    expect(screen.getByRole('button', { name: 'Start' })).toBeInTheDocument()
  })

  it('shows the latest scan when an earlier lookup returns later', async () => {
    world.holdLookup = { 'J-100': [], MISSING: [] }
    world.lookupFinished = []
    renderScreen()
    const user = userEvent.setup()
    const box = await screen.findByLabelText('Scan barcode or enter job')
    await user.type(box, 'J-100')
    await user.click(screen.getByRole('button', { name: 'Find job' }))
    await waitFor(() => expect(world.holdLookup['J-100']).toHaveLength(1))
    await user.clear(box)
    await user.type(box, 'MISSING')
    await user.click(screen.getByRole('button', { name: 'Find job' }))
    await waitFor(() => expect(world.holdLookup.MISSING).toHaveLength(1))
    world.holdLookup.MISSING[0]()
    expect(await screen.findByText('Nothing matches MISSING. Choose the product from the catalogue.')).toBeInTheDocument()
    world.holdLookup['J-100'][0]()
    await waitFor(() => {
      expect(world.lookupFinished).toContain('J-100')
      expect(screen.getByText('Nothing matches MISSING. Choose the product from the catalogue.')).toBeInTheDocument()
      expect(screen.queryByText('Job J-100', { exact: true, selector: '[data-testid="operator-job-reference"]' })).not.toBeInTheDocument()
    })
    expect(posts).toHaveLength(0)
  })

  it('starts a job with one stored key and time', async () => {
    renderOnShift('job-1')
    const user = await openJob()
    await user.click(screen.getByRole('button', { name: 'Start' }))
    expect(await screen.findByRole('button', { name: 'Report downtime' })).toBeInTheDocument()
    expect(productionPosts()).toHaveLength(1)
    expect(productionPosts()[0].key).toBe('key-1')
    expect(productionPosts()[0].body).toMatchObject({
      station: 'st-1', job: 'job-1', trigger: 'MANUAL', occurred_at: '2026-12-09T10:15:00.000Z',
    })
    expect(screen.getByTestId('progress')).toHaveTextContent('0 pcs of 40 pcs')
    expect(screen.queryByTestId('action-saved')).not.toBeInTheDocument()
  })

  it('pauses, skips the reason, then sets it once and resumes', async () => {
    running()
    renderScreen()
    const user = await openJob()
    await user.click(await screen.findByRole('button', { name: 'Report downtime' }))
    expect(await screen.findByRole('heading', { name: 'Report downtime' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Waiting for material' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Team briefing' })).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Skip for now' }))
    expect(await screen.findByRole('heading', { name: 'Downtime in progress' })).toBeInTheDocument()
    expect(screen.getByText('Reason: none recorded yet')).toBeInTheDocument()
    expect(await screen.findByTestId('current-interruption')).toHaveTextContent(/Current duration: 3 min/)
    await user.click(await screen.findByRole('button', { name: 'Choose a reason' }))
    await user.click(await screen.findByRole('button', { name: 'Waiting for material' }))
    expect(await screen.findByText('Reason: Waiting for material')).toBeInTheDocument()
    expect(posts.some((post) => post.url.endsWith('/pause-reason/') && post.body.reason === 'reason-1')).toBe(true)
    const pause = posts.find((post) => post.url.endsWith('/pause/'))
    expect(pause.body).not.toHaveProperty('reason')
    await user.click(screen.getByRole('button', { name: /End downtime/ }))
    expect(await screen.findByRole('button', { name: 'Report downtime' })).toBeInTheDocument()
    expect(await screen.findByTestId('last-interruption')).toHaveTextContent('Waiting for material')
    expect(screen.getByTestId('last-interruption')).toHaveTextContent('3 min 0 s')
    expect(posts.at(-1).url).toMatch(/\/resume\/$/)
    expect(posts.at(-1).body.occurred_at).toBe(posts.at(-1).body.occurred_at)
    expect(posts.at(-1).key).toBeTruthy()
  })

  it('records an added unit and rejects a cumulative total that is too low', async () => {
    running({ quantity_mode: 'SINGLE_UNIT', planned_quantity: 3, processed_total: 1 })
    renderScreen()
    const user = await openJob()
    await user.click(await screen.findByRole('button', { name: '+1' }))
    await waitFor(() => expect(posts.some((post) => post.body.value === 1 && post.body.method === 'ADDITIONAL')).toBe(true))
    expect(await screen.findByTestId('progress')).toHaveTextContent('2 pcs of 3 pcs')

    await user.click(screen.getByRole('button', { name: 'Record output' }))
    await user.click(await screen.findByRole('tab', { name: 'Total so far' }))
    await user.click(screen.getByRole('button', { name: '2' }))
    await user.click(screen.getByRole('button', { name: 'Save quantity' }))
    expect(await screen.findByText(/higher than 2/)).toBeInTheDocument()
    expect(posts.filter((post) => post.url.endsWith('/quantity/'))).toHaveLength(1)
  })

  it('confirms quantity above the plan and keeps the original time', async () => {
    running({ processed_total: 35 })
    renderScreen()
    const user = await openJob()
    await user.click(await screen.findByRole('button', { name: 'Record output' }))
    await user.click(await screen.findByRole('button', { name: '1' }))
    await user.click(screen.getByRole('button', { name: '0' }))
    expect(screen.getByTestId('expected-total')).toHaveTextContent('45')
    expect(screen.queryByText(/This records \d+ more/)).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Save quantity' }))
    expect(await screen.findByText(/above the plan of 40/)).toBeInTheDocument()
    expect(posts).toHaveLength(0)
    await user.click(screen.getByRole('button', { name: 'Confirm quantity' }))
    await waitFor(() => expect(posts).toHaveLength(1))
    expect(posts[0].body).toMatchObject({
      method: 'ADDITIONAL', value: 10, confirm_over_production: true, occurred_at: '2026-12-09T10:15:00.000Z',
    })
    expect(posts[0].key).toBe('key-1')
  })

  it('confirms that the current job will be suspended before switching', async () => {
    running()
    renderOnShift()
    const user = await openJob('J-100')
    await user.click(await screen.findByRole('button', { name: 'Switch job' }))
    await user.click(await screen.findByRole('button', { name: jobCardName('J-200') }))
    await user.click(screen.getByRole('button', { name: 'Start' }))
    expect(await screen.findByText('J-100 will be suspended. Start J-200?')).toBeInTheDocument()
    expect(productionPosts()).toHaveLength(0)
    await user.click(screen.getByRole('button', { name: 'Start J-200' }))
    await waitFor(() => expect(productionPosts()).toHaveLength(1))
    expect(productionPosts()[0].body.job).toBe('job-2')
  })

  it('asks for a suspend reason and does not send the job without one', async () => {
    running({ processed_total: 7 })
    renderScreen()
    const user = await openJob()
    await user.click(await screen.findByRole('button', { name: 'Suspend job' }))
    const dialog = await screen.findByRole('dialog')
    expect(await screen.findByRole('option', { name: 'Awaiting components' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Suspend job' })).toBeInTheDocument()
    expect(dialog).toHaveTextContent('J-100')
    expect(screen.getByTestId('suspend-processed')).toHaveTextContent('7')
    expect(dialog).toHaveTextContent('This job can be resumed later.')
    expect(screen.queryByRole('option', { name: 'Waiting for material' })).not.toBeInTheDocument()
    expect(screen.queryByRole('option', { name: 'Hidden handover' })).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Confirm suspend' }))
    expect(screen.getByText('Choose a reason.')).toBeInTheDocument()
    expect(posts).toHaveLength(0)
    await user.selectOptions(screen.getByLabelText('Reason'), 'Awaiting components')
    await user.click(screen.getByRole('button', { name: 'Confirm suspend' }))
    await waitFor(() => expect(posts).toHaveLength(1))
    expect(posts[0].url).toMatch(/\/suspend\/$/)
    expect(posts[0].body).toEqual({
      session: 'sess-1', reason: 'suspend-1', occurred_at: '2026-12-09T10:15:00.000Z',
    })
    expect(posts[0].key).toBe('key-1')
  })

  it('keeps the same suspend command when the network fails', async () => {
    running({ processed_total: 7 })
    failNext = 'network'
    renderScreen()
    const user = await openJob()
    await user.click(await screen.findByRole('button', { name: 'Suspend job' }))
    expect(await screen.findByRole('option', { name: 'Awaiting components' })).toBeInTheDocument()
    await user.selectOptions(screen.getByLabelText('Reason'), 'Awaiting components')
    await user.click(screen.getByRole('button', { name: 'Confirm suspend' }))
    expect(await screen.findByText(/Waiting to send 1 action/)).toBeInTheDocument()
    const stored = JSON.parse(localStorage.getItem(QUEUE_KEY))
    expect(stored).toHaveLength(1)
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    await waitFor(() => expect(posts).toHaveLength(2))
    expect(posts[1].key).toBe(posts[0].key)
    expect(posts[1].body).toEqual(posts[0].body)
    expect(posts[1].body).toEqual(stored[0].body)
    expect(posts[0].body.reason).toBe('suspend-1')
    expect(posts[0].body.occurred_at).toBe('2026-12-09T10:15:00.000Z')
  })

  it('allows a free-text suspend reason when none are configured', async () => {
    world.reasons = world.reasons.filter((reason) => reason.kind !== 'SUSPEND')
    running({ processed_total: 7 })
    renderScreen()
    const user = await openJob()
    await user.click(await screen.findByRole('button', { name: 'Suspend job' }))
    expect(await screen.findByText(/Type why this job is stopping/)).toBeInTheDocument()
    await user.type(screen.getByLabelText('Reason'), 'Waiting on parts')
    await user.click(screen.getByRole('button', { name: 'Confirm suspend' }))
    await waitFor(() => expect(posts).toHaveLength(1))
    expect(posts[0].body).toEqual({
      session: 'sess-1', reason_text: 'Waiting on parts', occurred_at: '2026-12-09T10:15:00.000Z',
    })
  })

  function configurePullWorkstation(step = 2) {
    const first = { id: 'st-0', code: 'WS1', name: 'Prep', step_sequence: 1 }
    const second = { id: 'st-1', code: 'WS2', name: 'Bench 1', step_sequence: 2 }
    const third = { id: 'st-2', code: 'WS3', name: 'Pack', step_sequence: 3 }
    if (step === 1) {
      first.id = 'st-1'
      second.id = 'st-0'
    }
    const cell = { id: 'flow-1', code: 'A', name: 'Assembly Cell', flow_mode: 'pull_cell' }
    Object.assign(world.station, { production_cell: cell, step_sequence: step })
    running({ order: 'order-1', step_sequence: step })
    world.pullQueue = {
      production_cell: cell, station: step === 1 ? first : second,
      upstream: step === 1 ? null : first,
      steps: [first, second, third],
      links: [
        { from: first, to: second, available_quantity: 7 },
        { from: second, to: third, available_quantity: 8 },
      ],
      items: [
        { id: 'order-2', job_id: 'job-2', product_code: 'OTHER', available_quantity: 99 },
        { id: 'order-1', job_id: 'job-1', product_code: 'WIDGET-A100', available_quantity: 3 },
      ],
    }
  }

  it('shows the pull workstation identity beside Switch and live WIP only for the running order', async () => {
    currentUser = SUPERVISOR
    configurePullWorkstation()
    renderScreen()
    const badge = await screen.findByTestId('pull-workstation-badge')
    expect(badge).toHaveTextContent('Assembly Cell')
    await waitFor(() => expect(badge).toHaveTextContent('Step 2 of 3'))
    expect(badge).toHaveTextContent('Bench 1')
    expect(screen.getByRole('button', { name: 'Change production cell' })).toBeVisible()
    await userEvent.setup().click(screen.getByRole('tab', { name: 'Live Cockpit' }))
    const flow = await screen.findByRole('region', { name: 'Live cell flow' })
    expect(flow).toHaveTextContent('Available WIP from WS1:')
    expect(within(flow).getByText('3 units')).toBeVisible()
    expect(within(flow).queryByText('99 units')).not.toBeInTheDocument()
    expect(within(flow).getByText('7 units waiting')).toBeVisible()
    expect(within(flow).getByText('8 units waiting')).toBeVisible()
    expect(within(flow).getByText('WS2 (You)')).toHaveAttribute('aria-current', 'step')
  })

  it('shows remaining scheduled units for the entry step', async () => {
    configurePullWorkstation(1)
    renderScreen()
    await screen.findByTestId('pull-workstation-badge')
    await userEvent.setup().click(screen.getByRole('tab', { name: 'Live Cockpit' }))
    const flow = await screen.findByRole('region', { name: 'Live cell flow' })
    expect(flow).toHaveTextContent('Remaining scheduled:')
    expect(within(flow).getByText('3 units')).toBeVisible()
  })

  it('does not represent an unavailable queue as zero live WIP', async () => {
    configurePullWorkstation()
    world.pullQueueResponse = json(503, { error: { message: 'Cell data unavailable' } })
    renderScreen()
    await screen.findByTestId('pull-workstation-badge')
    await userEvent.setup().click(screen.getByRole('tab', { name: 'Live Cockpit' }))
    expect(await screen.findByText('Cell flow is unavailable.')).toBeVisible()
    expect(screen.queryByText(/Available WIP from WS1:/)).not.toBeInTheDocument()
    expect(screen.queryByText('0 units')).not.toBeInTheDocument()
  })

  it('confirms the transferred shift with old and new cell and workstation names', async () => {
    configurePullWorkstation()
    world.transferredFrom = { id: 'elsewhere', name: 'Prep bench', production_cell: { name: 'Prep Cell' } }
    renderScreen()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('tab', { name: 'Live Cockpit' }))
    await screen.findByTestId('operator-cockpit')
    await user.click(screen.getByRole('button', { name: /Start my shift|Start shift \(Days\)/ }))
    expect(await screen.findByText('Moved your shift from Prep Cell · Prep bench to Assembly Cell · Bench 1.')).toBeVisible()
  })

  it('requires a shift before a supervisor can start a job', async () => {
    currentUser = SUPERVISOR
    world.coverage = {
      production_running: false,
      unattended: false,
      session_state: null,
      job: null,
      intervals: [],
      uncertain_intervals: [],
    }
    renderScreen()
    const user = await openJob()
    const start = await screen.findByRole('button', { name: 'Start', exact: true })
    expect(start).toBeDisabled()
    expect(await screen.findByText(/Claim this workstation and start your shift/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Start shift (Days)' }))
    await waitFor(() => expect(posts.some((row) => row.url === '/api/v1/participation/start/')).toBe(true))
    await waitFor(() => expect(start).toBeEnabled())
    await user.click(start)
    await waitFor(() => expect(posts.some((row) => row.url?.includes('/production/start/'))).toBe(true))
    await waitFor(() => expect(posts.some((row) => row.url?.includes('/participation/join/'))).toBe(true))
  })

  it('offers no production actions on a finished job', async () => {
    running({ status: 'COMPLETED', processed_total: 4, current_session: null, current_session_status: null })
    world.station.current_session = null
    renderScreen()
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText('Scan barcode or enter job'), 'J-100')
    await user.click(screen.getByRole('button', { name: 'Find job' }))
    expect(await screen.findByText('This job is finished. It cannot be changed here.')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Record output' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Report downtime' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Record scrap' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Record rework' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Suspend job' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Complete job' })).not.toBeInTheDocument()
  })

  it('records rework from the work screen and does not call processed units good', async () => {
    running({ processed_total: 6, quality_policy: 'GOOD_BY_DEFAULT' })
    world.quality = {
      processed: 6, first_pass_good: 6, rework_required: 0, rework_accepted: 0,
      rework_scrap: 0, first_pass_scrap: 0, scrap: 0, final_good: 6, final_accepted: 6,
      unclassified: 0, allocatable: 6, rework_unresolved: 0, unresolved: 0,
      first_pass_yield: { numerator: 6, denominator: 6 },
      final_yield: { numerator: 6, denominator: 6 },
      scrap_rate: { numerator: 0, denominator: 6 },
      rework_rate: { numerator: 0, denominator: 6 },
      flags: [], quality_definition: 'GOOD_BY_DEFAULT_V1', quality_policy: 'GOOD_BY_DEFAULT',
    }
    world.qualityReasons = [{
      id: 'rework-1', code: 'ASM', name: 'Assembly defect', kind: 'REWORK',
      applies_to: ['REWORK_REQUIRED'],
    }]
    renderScreen()
    const user = await openJob()
    await waitFor(() => expect(screen.getByRole('button', { name: 'Record rework' })).toBeEnabled())
    await user.click(screen.getByRole('button', { name: 'Record rework' }))
    expect(screen.getByRole('heading', { name: 'Record rework' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'First-pass accepted' })).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '2', exact: true }))
    await user.selectOptions(screen.getByLabelText('Reason'), 'Assembly defect')
    await user.click(screen.getByRole('button', { name: 'Save rework' }))
    await waitFor(() => expect(posts.some((post) => post.url.includes('/quality/rework-completed/'))).toBe(true))
    expect(posts[0].body).toMatchObject({
      workstation: 'st-1', job: 'job-1', quantity: 2, reason: 'rework-1',
    })
    expect(posts[0].body).not.toHaveProperty('disposition')
  })

  async function openPullStep(batchComplete, processed) {
    const cell = { id: 'flow-1', name: 'Cell A', flow_mode: 'pull_cell' }
    const first = { id: 'st-0', code: 'WS1', step_sequence: 1 }
    const second = { id: 'st-1', code: 'WS2', step_sequence: 2 }
    Object.assign(world.station, { production_cell: cell, step_sequence: 2 })
    world.batchComplete = batchComplete
    world.pullQueue = {
      production_cell: cell, station: second, upstream: first, steps: [first, second], links: [], items: [],
    }
    running({ processed_total: processed, planned_quantity: 10 })
    renderOnShift('job-1')
    const user = userEvent.setup()
    await user.click(await screen.findByRole('tab', { name: 'Live Cockpit' }))
    await user.click(await screen.findByRole('button', { name: 'Complete job' }))
    return user
  }

  it.each([4, 0])('closes a %i-of-10 pull batch without a short-close reason and returns to the queue', async (processed) => {
    const user = await openPullStep(true, processed)
    expect(screen.getByRole('heading', { name: 'Complete Step 2' })).toBeVisible()
    expect(screen.getByText(/you can pull it again/)).toBeVisible()
    expect(screen.queryByLabelText('Reason for finishing below the plan')).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Complete step' }))
    expect(await screen.findByText(/Batch complete. This workstation session ended/)).toBeVisible()
    expect(screen.getByRole('tab', { name: 'Jobs & Schedule' })).toHaveAttribute('aria-selected', 'true')
    expect(await screen.findByRole('heading', { name: 'Available WIP from WS1' })).toBeVisible()
    expect(posts.filter((row) => row.url.endsWith('/complete/'))).toHaveLength(1)
    const fields = posts.find((row) => row.url.endsWith('/complete/')).body
    expect(fields).not.toHaveProperty('short_close_reason')
    expect(fields).not.toHaveProperty('final_quantity')
  })

  it('keeps the finished cockpit when the server completes a terminal pull step below its original plan', async () => {
    const user = await openPullStep(false, 4)
    await user.click(screen.getByRole('button', { name: 'Complete step' }))
    await waitFor(() => expect(world.jobs['job-1'].status).toBe('COMPLETED'))
    expect(screen.getByRole('tab', { name: 'Live Cockpit' })).toHaveAttribute('aria-selected', 'true')
    expect(screen.queryByText(/Batch complete. This workstation session ended/)).not.toBeInTheDocument()
  })

  it('requires a reason to finish below the plan and completes at the plan', async () => {
    running({ processed_total: 38 })
    renderScreen()
    const user = await openJob()
    await user.click(await screen.findByRole('button', { name: 'Complete job' }))
    expect(screen.getByTestId('complete-additional')).toHaveTextContent('None')
    expect(screen.getByTestId('expected-final')).toHaveTextContent('38')
    await user.click(screen.getAllByRole('button', { name: 'Complete' }).at(-1))
    expect(await screen.findByText(/reason to finish below the plan/)).toBeInTheDocument()
    expect(posts).toHaveLength(0)
    await user.type(screen.getByLabelText('Reason for finishing below the plan'), 'Material shortage')
    await user.click(screen.getAllByRole('button', { name: 'Complete' }).at(-1))
    await waitFor(() => expect(posts).toHaveLength(1))
    expect(posts[0].body.short_close_reason).toBe('Material shortage')
    expect(posts[0].body.confirm_over_production).toBe(false)
    expect(posts[0].body.final_quantity).toBeUndefined()
  })

  it('warns before completing above the plan', async () => {
    running({ processed_total: 40 })
    renderScreen()
    const user = await openJob()
    await user.click(await screen.findByRole('button', { name: 'Complete job' }))
    await user.type(await screen.findByLabelText('Final quantity, if you have one'), '5')
    expect(screen.getByTestId('complete-additional')).toHaveTextContent('5')
    expect(screen.getByTestId('expected-final')).toHaveTextContent('45')
    await user.click(screen.getAllByRole('button', { name: 'Complete' }).at(-1))
    expect(await screen.findByText(/above the plan of 40/)).toBeInTheDocument()
    expect(posts).toHaveLength(0)
    await user.click(screen.getByRole('button', { name: 'Confirm and complete' }))
    await waitFor(() => expect(posts[0].body.confirm_over_production).toBe(true))
    expect(posts[0].body.final_quantity).toEqual({ method: 'ADDITIONAL', value: 5 })
  })

  it('keeps a failed send and retries the same key, body and time', async () => {
    failNext = 'network'
    renderOnShift('job-1')
    const user = await openJob()
    await user.click(screen.getByRole('button', { name: 'Start' }))
    expect(await screen.findByText('Waiting to send 1 action.')).toBeInTheDocument()
    expect(productionPosts()).toHaveLength(1)
    const stored = JSON.parse(localStorage.getItem(QUEUE_KEY))
    expect(stored[0].key).toBe(productionPosts()[0].key)
    expect(stored[0].body).toEqual(productionPosts()[0].body)
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByRole('button', { name: 'Report downtime' })).toBeInTheDocument()
    expect(posts).toHaveLength(2)
    expect(posts[1].key).toBe(posts[0].key)
    expect(posts[1].body).toEqual(posts[0].body)
    expect(localStorage.getItem(QUEUE_KEY)).toBe('[]')
  })

  it('saves a server overload the same way', async () => {
    failNext = { status: 503, code: 'unavailable', message: 'Busy.', details: null }
    renderOnShift('job-1')
    const user = await openJob()
    await user.click(screen.getByRole('button', { name: 'Start' }))
    expect(await screen.findByText(/saved on this device and can be sent again/)).toBeInTheDocument()
    expect(JSON.parse(localStorage.getItem(QUEUE_KEY))).toHaveLength(1)
    expect(screen.queryByText(/idempotency|projection|MQTT|fingerprint/i)).not.toBeInTheDocument()
  })

  it('sends a saved action after the same person signs in again, and drops it for someone else', async () => {
    failNext = { status: 401, code: 'not_authenticated', message: 'Log in.', details: null }
    markOnShift('job-1')
    renderApp('/operator')
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: jobCardName('J-100') }))
    await user.click(screen.getByRole('button', { name: 'Start' }))
    expect(await screen.findByRole('heading', { name: 'Log in' })).toBeInTheDocument()
    const saved = JSON.parse(localStorage.getItem(QUEUE_KEY))
    expect(saved).toHaveLength(1)
    await user.type(screen.getByLabelText('Username'), 'op1')
    await user.type(screen.getByLabelText('Password'), 'right')
    await user.click(screen.getByRole('button', { name: 'Log in' }))
    expect(await screen.findByRole('button', { name: /Running/ })).toBeInTheDocument()
    expect(posts).toHaveLength(2)
    expect(posts[1].key).toBe(saved[0].key)
    expect(posts[1].body).toEqual(saved[0].body)
  })

  it('drops a saved action when a different person signs in', async () => {
    failNext = { status: 401, code: 'not_authenticated', message: 'Log in.', details: null }
    markOnShift('job-1')
    renderApp('/operator')
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: jobCardName('J-100') }))
    await user.click(screen.getByRole('button', { name: 'Start' }))
    expect(await screen.findByRole('heading', { name: 'Log in' })).toBeInTheDocument()
    await user.type(screen.getByLabelText('Username'), 'op2')
    await user.type(screen.getByLabelText('Password'), 'right')
    await user.click(screen.getByRole('button', { name: 'Log in' }))
    expect(await screen.findByText(/Signed in as someone else/)).toBeInTheDocument()
    expect(posts).toHaveLength(1)
    expect(JSON.parse(localStorage.getItem(QUEUE_KEY))).toEqual([])
  })

  it('refreshes when the job changed and does not send that action again', async () => {
    running()
    failNext = { status: 409, code: 'invalid_state', message: 'This job was paused by Alex at 10:02.', details: null }
    renderScreen()
    const user = await openJob()
    await user.click(await screen.findByRole('button', { name: 'Report downtime' }))
    expect(await screen.findByText('This job was paused by Alex at 10:02.')).toBeInTheDocument()
    expect(JSON.parse(localStorage.getItem(QUEUE_KEY))).toEqual([])
    expect(screen.queryByText(/Waiting to send/)).not.toBeInTheDocument()
  })

  it('shows history in plain words', async () => {
    running()
    renderScreen()
    const user = await openJob()
    await user.click(await screen.findByRole('button', { name: 'History' }))
    expect(await screen.findByText(/Started by Sam Lee at Bench 1/)).toBeInTheDocument()
    expect(screen.queryByText(/sam@/i)).not.toBeInTheDocument()
  })

  it('disables the action while it is being sent', async () => {
    failNext = 'hang'
    renderScreen()
    const user = await openJob()
    await user.click(screen.getByRole('button', { name: 'Start' }))
    expect(await screen.findByRole('button', { name: 'Start' })).toBeDisabled()
  })

  it('does not call unclassified units good and confirms scrap before sending it', async () => {
    running({ processed_total: 10, quality_policy: 'EXPLICIT_CONFIRMATION' })
    world.quality = {
      processed: 10, first_pass_good: 0, rework_required: 0, rework_accepted: 0,
      rework_scrap: 0, first_pass_scrap: 0, scrap: 0, final_accepted: 0,
      unclassified: 10, rework_unresolved: 0, unresolved: 10,
      first_pass_yield: { numerator: 0, denominator: 10 },
      final_yield: { numerator: 0, denominator: 10 },
      scrap_rate: { numerator: 0, denominator: 10 },
      rework_rate: { numerator: 0, denominator: 10 },
      flags: [], quality_definition: 'FPY_V1',
    }
    world.qualityReasons = [{
      id: 'scrap-1', code: 'DMG', name: 'Damaged component', kind: 'SCRAP',
      applies_to: ['FIRST_PASS_SCRAP', 'REWORK_SCRAP'],
    }]
    renderScreen()
    const user = await openJob()
    expect(await screen.findByTestId('quality-unclassified')).toHaveTextContent('10')
    expect(screen.getByRole('button', { name: 'First-pass accepted' })).toBeInTheDocument()
    await waitFor(() => expect(screen.getByRole('button', { name: 'Record scrap' })).toBeEnabled())
    await user.click(screen.getByRole('button', { name: 'Record scrap' }))
    await user.click(screen.getByRole('button', { name: '1', exact: true }))
    expect(screen.getByRole('button', { name: 'Confirm scrap' })).toBeDisabled()
    await user.selectOptions(screen.getByLabelText('Reason'), 'Damaged component')
    await user.click(screen.getByRole('button', { name: 'Confirm scrap' }))
    await waitFor(() => expect(posts.some((post) => post.url.includes('/quality/scrap/'))).toBe(true))
    const scrap = posts.find((post) => post.url.includes('/quality/scrap/'))
    expect(scrap.key).toBe('key-1')
    expect(scrap.body).toMatchObject({
      workstation: 'st-1', job: 'job-1', quantity: 1, reason: 'scrap-1',
      occurred_at: '2026-12-09T10:15:00.000Z',
    })
    expect(await screen.findByTestId('quality-unclassified')).toHaveTextContent('9')
  })

  it('keeps the same scrap command when the network fails', async () => {
    running({ processed_total: 4 })
    world.quality = {
      processed: 4, first_pass_good: 0, rework_required: 0, rework_accepted: 0,
      rework_scrap: 0, first_pass_scrap: 0, scrap: 0, final_accepted: 0,
      unclassified: 4, rework_unresolved: 0, unresolved: 4,
      first_pass_yield: null, final_yield: null, scrap_rate: null, rework_rate: null,
      flags: [],
    }
    world.qualityReasons = [{
      id: 'scrap-1', code: 'DMG', name: 'Damaged component', kind: 'SCRAP',
      applies_to: ['FIRST_PASS_SCRAP', 'REWORK_SCRAP'],
    }]
    failNext = 'network'
    renderScreen()
    const user = await openJob()
    await waitFor(() => expect(screen.getByRole('button', { name: 'Record scrap' })).toBeEnabled())
    await user.click(screen.getByRole('button', { name: 'Record scrap' }))
    await user.click(screen.getByRole('button', { name: '2', exact: true }))
    await user.selectOptions(screen.getByLabelText('Reason'), 'Damaged component')
    await user.click(screen.getByRole('button', { name: 'Confirm scrap' }))
    expect(await screen.findByText(/Waiting to send 1 action/)).toBeInTheDocument()
    const stored = JSON.parse(localStorage.getItem(QUEUE_KEY))
    expect(stored).toHaveLength(1)
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    await waitFor(() => expect(posts).toHaveLength(2))
    expect(posts[1].key).toBe(posts[0].key)
    expect(posts[1].body).toEqual(posts[0].body)
    expect(posts[1].body).toEqual(stored[0].body)
  })

  it('refuses a quality quantity above the units that are waiting', async () => {
    running({ processed_total: 2, quality_policy: 'EXPLICIT_CONFIRMATION' })
    world.quality = {
      processed: 2, first_pass_good: 0, rework_required: 0, rework_accepted: 0,
      rework_scrap: 0, first_pass_scrap: 0, scrap: 0, final_accepted: 0,
      unclassified: 2, rework_unresolved: 0, unresolved: 2,
      first_pass_yield: null, final_yield: null, scrap_rate: null, rework_rate: null,
      flags: [],
    }
    renderScreen()
    const user = await openJob()
    await user.click(await screen.findByRole('button', { name: 'First-pass accepted' }))
    await user.click(screen.getByRole('button', { name: '9', exact: true }))
    expect(screen.getByRole('alert')).toHaveTextContent('Enter 2 or fewer')
    expect(screen.getByRole('button', { name: 'Save first-pass accepted' })).toBeDisabled()
    expect(posts).toHaveLength(0)
  })

  it('records rework under Good by Default without a separate good confirmation', async () => {
    running({ processed_total: 4, quality_policy: 'GOOD_BY_DEFAULT' })
    world.quality = {
      processed: 4, first_pass_good: 4, rework_required: 0, rework_accepted: 0,
      successfully_reworked: 0, rework_scrap: 0, first_pass_scrap: 0, scrap: 0,
      final_good: 4, final_accepted: 4, unclassified: 0, allocatable: 4,
      rework_unresolved: 0, unresolved: 0,
      first_pass_yield: { numerator: 4, denominator: 4 },
      final_yield: { numerator: 4, denominator: 4 },
      scrap_rate: { numerator: 0, denominator: 4 },
      rework_rate: { numerator: 0, denominator: 4 },
      flags: [], quality_definition: 'GOOD_BY_DEFAULT_V1', quality_policy: 'GOOD_BY_DEFAULT',
      quality_policy_version: 'GOOD_BY_DEFAULT_V1',
    }
    world.qualityReasons = [{
      id: 'rework-1', code: 'ASM', name: 'Assembly defect', kind: 'REWORK',
      applies_to: ['REWORK_REQUIRED'],
    }]
    renderScreen()
    const user = await openJob()
    expect(screen.getByTestId('quality-policy')).toHaveTextContent('Good by Default (GOOD_BY_DEFAULT_V1)')
    expect(screen.getByTestId('quality-first-pass')).toHaveTextContent('4')
    expect(screen.getByTestId('quality-final')).toHaveTextContent('4')
    expect(screen.queryByRole('button', { name: 'First-pass accepted' })).not.toBeInTheDocument()
    await waitFor(() => expect(screen.getByRole('button', { name: 'Record rework' })).toBeEnabled())
    await user.click(screen.getByRole('button', { name: 'Record rework' }))
    await user.click(screen.getByRole('button', { name: '1', exact: true }))
    await user.selectOptions(screen.getByLabelText('Reason'), 'Assembly defect')
    await user.click(screen.getByRole('button', { name: 'Save rework' }))
    await waitFor(() => expect(posts.some((post) => post.url.includes('/quality/rework-completed/'))).toBe(true))
    const rework = posts.find((post) => post.url.includes('/quality/rework-completed/'))
    expect(rework.body).toMatchObject({
      workstation: 'st-1', job: 'job-1', quantity: 1, reason: 'rework-1',
    })
  })

  it('pages active jobs and keeps suspended jobs in their own group on the home screen', async () => {
    const rows = {}
    for (let index = 1; index <= 51; index += 1) {
      const number = `P-${String(index).padStart(3, '0')}`
      rows[`p-${index}`] = job({
        id: `p-${index}`, job_number: number, planned_quantity: 5, processed_total: 2,
      })
    }
    rows.held = job({
      id: 'held', job_number: 'P-HOLD', status: 'SUSPENDED', planned_quantity: 8, processed_total: 3,
    })
    rows.done = job({
      id: 'done', job_number: 'P-DONE', status: 'COMPLETED', planned_quantity: 8, processed_total: 8,
    })
    world.jobs = rows
    renderScreen()
    const active = await screen.findByRole('button', { name: jobCardName('P-001') })
    expect(active).toHaveTextContent('Widget')
    expect(active).toHaveTextContent('Assemble')
    expect(active).toHaveTextContent('Bench 1')
    expect(active).toHaveTextContent('Planned 5')
    expect(active).toHaveTextContent('Processed 2')
    expect(active).toHaveTextContent('Remaining 3')
    expect(active).toHaveTextContent('Not started')
    expect(screen.queryByRole('button', { name: jobCardName('P-051') })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: jobCardName('P-HOLD') })).toHaveTextContent('Suspended')
    expect(screen.queryByRole('button', { name: jobCardName('P-DONE') })).not.toBeInTheDocument()
    await userEvent.setup().click(screen.getByRole('button', { name: 'Next active' }))
    expect(await screen.findByRole('button', { name: jobCardName('P-051') })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: jobCardName('P-001') })).not.toBeInTheDocument()
  })

  it('resumes a suspended job from its group with the existing start path', async () => {
    world.jobs['job-2'].status = 'SUSPENDED'
    world.jobs['job-2'].processed_total = 3
    renderOnShift()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: jobCardName('J-200') }))
    expect(screen.getByText(/Start this job to resume it/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Resume job' }))
    await waitFor(() => expect(productionPosts()).toHaveLength(1))
    expect(productionPosts()[0].url).toContain('/production/start/')
    expect(productionPosts()[0].body).toMatchObject({ station: 'st-1', job: 'job-2' })
  })

  it('keeps the finished banner after history → work on a job just completed in session', async () => {
    running({ processed_total: 1, planned_quantity: 3, good_total: 1 })
    world.quality = {
      processed: 1, first_pass_good: 1, rework_required: 0, rework_accepted: 0,
      rework_scrap: 0, first_pass_scrap: 0, scrap: 0, final_good: 1, final_accepted: 1,
      unclassified: 0, rework_unresolved: 0, unresolved: 0,
      first_pass_yield: { numerator: 1, denominator: 1 },
      final_yield: { numerator: 1, denominator: 1 },
      scrap_rate: { numerator: 0, denominator: 1 },
      rework_rate: { numerator: 0, denominator: 1 },
      flags: [], quality_definition: 'GOOD_BY_DEFAULT_V1', quality_policy: 'GOOD_BY_DEFAULT',
    }
    renderOnShift()
    const user = await openJob()
    await user.click(await screen.findByRole('button', { name: 'Complete job' }))
    await user.click(screen.getAllByRole('button', { name: 'Complete' }).at(-1))
    expect(await screen.findByText(/reason to finish below the plan/)).toBeInTheDocument()
    await user.type(screen.getByLabelText('Reason for finishing below the plan'), 'Moved on')
    await user.click(screen.getAllByRole('button', { name: 'Complete' }).at(-1))
    await waitFor(() => expect(posts.some((row) => String(row.url).endsWith('/complete/'))).toBe(true))
    expect(await screen.findByTestId('job-finished-banner')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'History' }))
    expect(await screen.findByText(/Completed by/)).toBeInTheDocument()
    expect(screen.getByTestId('job-finished-banner')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Work', exact: true }))
    expect(screen.getByTestId('job-finished-banner')).toBeInTheDocument()
    expect(screen.getByTestId('quality-summary')).toBeInTheDocument()
  })

  it('selects a completed job by search or scan and keeps it read-only', async () => {
    world.jobs.done = job({
      id: 'done', job_number: 'J-DONE', status: 'COMPLETED', processed_total: 4, short_closed: true,
    })
    world.events = [{
      id: 'ev-done', event_type: 'JOB_COMPLETED', occurred_at: '2026-12-09T11:00:00.000Z',
      operator_name: 'Sam Lee', station_name: 'Bench 1', quantity: null,
      quantity_method: null, quantity_entered: null, reason_name: null,
    }]
    world.quality = {
      processed: 4, first_pass_good: 4, rework_required: 0, rework_accepted: 0,
      rework_scrap: 0, first_pass_scrap: 0, scrap: 0, final_good: 4, final_accepted: 4,
      unclassified: 0, rework_unresolved: 0, unresolved: 0,
      first_pass_yield: { numerator: 4, denominator: 4 },
      final_yield: { numerator: 4, denominator: 4 },
      scrap_rate: { numerator: 0, denominator: 4 },
      rework_rate: { numerator: 0, denominator: 4 },
      flags: [], quality_definition: 'GOOD_BY_DEFAULT_V1', quality_policy: 'GOOD_BY_DEFAULT',
    }
    renderScreen()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Search jobs' }))
    await user.type(await screen.findByLabelText('Search jobs'), 'J-DONE')
    const listed = await screen.findByRole('button', { name: jobCardName('J-DONE') })
    expect(listed).toHaveTextContent('Completed short')
    await user.click(listed)
    expect(await screen.findByText('This job is finished. It cannot be changed here.')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Start' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Record output' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Report downtime' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Record scrap' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Record rework' })).not.toBeInTheDocument()
    expect(screen.getByTestId('quality-first-pass')).toHaveTextContent('4')
    await user.click(screen.getByRole('button', { name: 'History' }))
    expect(await screen.findByText(/Completed by Sam Lee/)).toBeInTheDocument()
    expect(screen.getByTestId('job-finished-banner')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'First-pass accepted' })).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Work', exact: true }))
    expect(screen.getByTestId('job-finished-banner')).toBeInTheDocument()
    expect(screen.getByTestId('quality-summary')).toBeInTheDocument()
    expect(posts).toHaveLength(0)
    await user.click(screen.getByRole('button', { name: 'All jobs' }))
    await user.click(screen.getByRole('button', { name: 'Back to jobs' }))
    await user.type(screen.getByLabelText('Scan barcode or enter job'), 'J-DONE')
    await user.click(screen.getByRole('button', { name: 'Find job' }))
    expect(await screen.findByTestId('operator-job-reference')).toHaveTextContent('Job J-DONE')
    expect(posts).toHaveLength(0)
  })

  it('reports a network failure and a signed-out job list without showing jobs', async () => {
    world.listFailure = 'network'
    const { unmount } = renderScreen()
    expect((await screen.findAllByText(/Cannot reach the server/)).length).toBeGreaterThan(0)
    expect(screen.queryByRole('button', { name: jobCardName('J-100') })).not.toBeInTheDocument()
    unmount()
    world.listFailure = 401
    renderScreen()
    expect((await screen.findAllByText('Log in.')).length).toBeGreaterThan(0)
    expect(screen.queryByRole('button', { name: jobCardName('J-100') })).not.toBeInTheDocument()
  })

  it('creates and starts a legacy single-unit item from a scan with planned quantity 1', async () => {
    world.scans = {
      B100: {
        outcome: 'item', message: '', job: null,
        product: {
          id: 'p-b', code: 'WIDGET-B100', name: 'Widget B100',
          barcode: 'B100', quantity_mode: 'SINGLE_UNIT',
        },
        order: null, choices: [],
        operation: { id: 'o', code: 'OP20', name: 'Assemble' },
        operations: [], quantity_mode: 'SINGLE_UNIT', suggested_quantity: 1, can_create: true,
      },
    }
    renderOnShift()
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText('Scan barcode or enter job'), 'B100')
    await user.click(screen.getByRole('button', { name: 'Find job' }))
    expect(await screen.findByRole('heading', { name: 'WIDGET-B100' })).toBeInTheDocument()
    expect(screen.getByText('Widget B100')).toBeInTheDocument()
    expect(screen.getByTestId('planned-quantity')).toHaveValue(1)
    expect(screen.getByRole('group', { name: 'Planned quantity keypad' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Create and start' }))
    expect(await screen.findByRole('button', { name: 'Report downtime' })).toBeInTheDocument()
    expect(scanCreatePosts()).toHaveLength(1)
    expect(scanCreatePosts()[0].body).toMatchObject({
      code: 'B100', station: 'st-1', target: 'item', product: 'p-b', planned_quantity: 1, operation: 'o',
    })
    expect(scanCreatePosts()[0].body).not.toHaveProperty('key')
  })

  it('asks for a batch quantity and does not send a second create', async () => {
    world.scans = {
      A100: {
        outcome: 'item', message: '', job: null,
        product: {
          id: 'p-a', code: 'WIDGET-A100', name: 'Widget A100',
          barcode: 'A100', quantity_mode: 'BATCH',
        },
        order: null, choices: [],
        operation: { id: 'o', code: 'OP20', name: 'Assemble' },
        operations: [], quantity_mode: 'BATCH', suggested_quantity: 1, can_create: true,
      },
    }
    renderOnShift()
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText('Scan barcode or enter job'), 'A100')
    await user.click(screen.getByRole('button', { name: 'Find job' }))
    const create = await screen.findByRole('button', { name: 'Create and start' })
    expect(create).toBeEnabled()
    expect(screen.getByRole('group', { name: 'Planned quantity keypad' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Clear' }))
    await user.click(screen.getByRole('button', { name: '1', exact: true }))
    await user.click(screen.getByRole('button', { name: '2', exact: true }))
    expect(screen.getByTestId('planned-quantity')).toHaveValue(12)
    await user.click(create)
    expect(await screen.findByRole('button', { name: 'Report downtime' })).toBeInTheDocument()
    expect(scanCreatePosts()).toHaveLength(1)
    expect(scanCreatePosts()[0].body.planned_quantity).toBe(12)
    expect(scanCreatePosts()[0].body.target).toBe('item')
  })

  it('selects the open job when the same scan is repeated', async () => {
    world.scans = {
      A100: {
        outcome: 'already_open',
        message: 'This scan already has an open job at this workstation.',
        job: job({ id: 'job-1', job_number: 'A100' }),
        product: null, order: null, choices: [], operation: null, operations: [],
        quantity_mode: 'BATCH', suggested_quantity: null, can_create: false,
      },
    }
    renderScreen()
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText('Scan barcode or enter job'), 'A100')
    await user.click(screen.getByRole('button', { name: 'Find job' }))
    expect(await screen.findByTestId('operator-job-reference')).toHaveTextContent('Job J-100')
    expect(await screen.findByText('This scan already has an open job at this workstation.')).toBeInTheDocument()
    expect(posts).toHaveLength(0)
    expect(screen.getByRole('button', { name: 'Start' })).toBeInTheDocument()
  })

  it('lets the operator type a planned quantity and start a batch item from a scan', async () => {
    world.scans = {
      A100: {
        outcome: 'item', message: '', job: null,
        product: {
          id: 'p-a', code: 'WIDGET-A100', name: 'Widget A100',
          barcode: 'A100', quantity_mode: 'BATCH',
        },
        order: null, choices: [],
        operation: { id: 'o', code: 'OP20', name: 'Assemble' },
        operations: [], quantity_mode: 'BATCH', suggested_quantity: 1, can_create: true,
      },
    }
    renderOnShift()
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText('Scan barcode or enter job'), 'A100')
    await user.click(screen.getByRole('button', { name: 'Find job' }))
    const quantity = await screen.findByTestId('planned-quantity')
    await user.clear(quantity)
    await user.type(quantity, '25')
    expect(quantity).toHaveValue(25)
    await user.click(screen.getByRole('button', { name: 'Create and start' }))
    expect(await screen.findByRole('button', { name: 'Report downtime' })).toBeInTheDocument()
    expect(posts[0].body.planned_quantity).toBe(25)
  })

  it('lets the operator pick a product when the scan matches nothing', async () => {
    world.products = [
      { id: 'p-b', code: 'WIDGET-B100', name: 'Widget B100', quantity_mode: 'BATCH' },
    ]
    renderOnShift()
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText('Scan barcode or enter job'), 'NO-SUCH')
    await user.click(screen.getByRole('button', { name: 'Find job' }))
    expect(await screen.findByText(/Nothing matches NO-SUCH/)).toBeInTheDocument()
    await user.type(screen.getByLabelText('Product'), 'widget')
    await user.click(await screen.findByRole('button', { name: /WIDGET-B100/ }))
    expect(screen.getByTestId('planned-quantity')).toHaveValue(1)
    await user.click(screen.getByRole('button', { name: 'Create and start' }))
    expect(await screen.findByRole('button', { name: 'Report downtime' })).toBeInTheDocument()
    expect(posts[0].body).toMatchObject({
      code: 'NO-SUCH', target: 'item', product: 'p-b', planned_quantity: 1,
    })
    expect(posts.some((post) => String(post.url).includes('/participation/join/'))).toBe(true)
  })

  it('shows the suggested shift and does not invent one when the calendar cannot', async () => {
    const first = renderScreen()
    expect(await screen.findByText('Suggested: Days.')).toBeInTheDocument()
    expect(screen.getByText('Signing in does not start this shift.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Start my shift' })).toBeInTheDocument()
    expect(screen.queryByText(/labour/i)).not.toBeInTheDocument()
    expect(screen.queryByText(/performance/i)).not.toBeInTheDocument()
    first.unmount()

    for (const [status, words] of [
      ['missing', 'This workstation has no shift calendar. A shift was not chosen.'],
      ['conflict', 'The shift calendar is in conflict. No shift was chosen.'],
      ['none', 'No shift is scheduled at this time. A shift was not chosen.'],
    ]) {
      world.suggestion = { status, shift: null, conflicts: status === 'conflict' ? [{ level: 'site' }] : [] }
      const view = renderScreen()
      expect(await screen.findByText(words)).toBeInTheDocument()
      expect(screen.queryByRole('button', { name: 'Start my shift' })).not.toBeInTheDocument()
      view.unmount()
    }

    world.suggestion = { status: 'none', shift: null, conflicts: [], planned_without_shift: true }
    const overtime = renderScreen()
    expect(await screen.findByText('Overtime is planned now but no shift is attached to it. A shift was not chosen.')).toBeInTheDocument()
    overtime.unmount()
  })

  it('starts the shift, joins the selected job, and hands the job over without ending it', async () => {
    world.learning = {
      learning_mode: true, valid_observations: 0, min_observations: 10,
      staffing_arrangement: 'UNSTAFFED', open_rework: false,
    }
    renderScreen()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Start my shift' }))
    expect(await screen.findByText(/On shift: Days/)).toBeInTheDocument()
    expect(posts.at(-1).url).toBe('/api/v1/participation/start/')
    expect(posts.at(-1).body).toEqual({ workstation: 'st-1', shift: 'shift-1' })
    expect(screen.queryByRole('button', { name: 'Join' })).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: jobCardName('J-100') }))
    expect(await screen.findByTestId('operator-job-reference')).toHaveTextContent('Job J-100')
    await waitFor(() => {
      expect(posts.some((post) => post.url === '/api/v1/participation/join/' && post.body.job === 'job-1')).toBe(true)
    })
    expect(await screen.findByText(/Joined J-100/)).toBeInTheDocument()
    expect(screen.queryByText(/Staffing:/)).not.toBeInTheDocument()
    expect(screen.getByText('0 of 10 valid observations')).toBeInTheDocument()
    expect(screen.getByRole('progressbar', { name: 'Target Learning' })).toHaveAttribute('value', '0')
    const oee = screen.getByTestId('run-oee')
    expect(oee).toHaveTextContent('Not available')
    expect(oee).not.toHaveTextContent(/%/)
    expect(screen.getByTestId('run-performance')).toHaveTextContent('Not available')
    expect(screen.getByTestId('run-performance')).toHaveTextContent('No approved standard')
    expect(screen.getByRole('heading', { name: 'ETA at standard' })).toBeInTheDocument()
    expect(screen.getByTestId('eta-standard')).toHaveTextContent('Learning')
    expect(screen.getByRole('heading', { name: 'ETA at current pace' })).toBeInTheDocument()
    expect(screen.queryByText(/labour/i)).not.toBeInTheDocument()
    expect(screen.queryByText(/cost/i)).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Start', exact: true })).toBeInTheDocument()
    expect(posts.filter((post) => String(post.url).includes('/production/'))).toHaveLength(0)

    await user.click(screen.getByRole('button', { name: 'Start', exact: true }))
    await waitFor(() => expect(posts.some((post) => post.url === '/api/v1/production/start/')).toBe(true))
    expect(posts.filter((post) => post.url === '/api/v1/participation/join/')).toHaveLength(1)

    running()
    world.learning = {
      learning_mode: true, valid_observations: 1, min_observations: 10,
      staffing_arrangement: 'ONE', open_rework: false,
    }
    await user.click(screen.getByRole('button', { name: 'Refresh' }))
    expect(await screen.findByTestId('target-learning-card')).toHaveTextContent('1 / 10')
    expect(screen.getByTestId('target-learning-card')).not.toHaveTextContent('Staffing:')
    expect(screen.getByRole('progressbar', { name: 'Target learning progress' })).toHaveAttribute('value', '1')
    world.coverage = {
      ...world.coverage,
      production_running: true,
      unattended: false,
      job: { id: 'job-1', job_number: 'J-100' },
    }
    await user.click(screen.getByRole('button', { name: 'End shift / Handover' }))
    expect(await screen.findByRole('heading', { name: 'End my shift / Handover' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'End my shift', exact: true }))
    await waitFor(() => expect(posts.some((post) => post.url === '/api/v1/participation/end/')).toBe(true))
    expect(await screen.findByText('Handed over. The job stays open.')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'WIDGET-A100 · Widget' })).toBeInTheDocument()
    expect(screen.getByText(/Unattended production/)).toBeInTheDocument()
    expect(screen.queryByTestId('run-oee')).not.toBeInTheDocument()
    expect(screen.getByTestId('run-quality')).toHaveTextContent('—')
    expect(screen.getByTestId('eta-race-track')).toBeInTheDocument()
    expect(posts.some((post) => String(post.url).includes('/production/complete/'))).toBe(false)
    expect(posts.some((post) => String(post.url).includes('/auth/logout/'))).toBe(false)
  })

  it('hides Target Learning when the standard is active and can switch run versus shift KPIs', async () => {
    world.learning = {
      learning_mode: false, valid_observations: 12, min_observations: 10,
      staffing_arrangement: 'ONE', open_rework: false,
    }
    world.runPerformance = {
      ...unavailableRun(),
      calendar_status: 'ok',
      oee: { available: true, numerator: 21, denominator: 50, reason: null },
      availability: {
        available: true, numerator: 3, denominator: 4, reason: null,
        planned_minutes: 40, operating_minutes: 30, verified_loss_minutes: 0,
      },
      performance: {
        available: true, numerator: 4, denominator: 5, reason: null,
        ideal_minutes: 20, operating_minutes: 25,
      },
      quality: { available: true, numerator: 7, denominator: 10, reason: null, definition: 'FPY_V1' },
      progress: { done: 10, planned: 40, remaining: 30 },
    }
    world.operatorPanel = {
      shift: operatorPanelBody('shift', world),
    }
    world.operatorPanel.shift.performance = {
      ...world.runPerformance,
      oee: { available: true, numerator: 1, denominator: 2, reason: null },
      progress: { done: 25, planned: 40, remaining: 15 },
    }
    running()
    renderScreen()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: jobCardName('J-100') }))
    expect(await screen.findByTestId('operator-cockpit')).toBeInTheDocument()
    expect(screen.queryByTestId('target-learning-pill')).not.toBeInTheDocument()
    expect(screen.getByTestId('run-oee')).toHaveTextContent('42%')
    expect(screen.queryByTestId('hourly-oee')).not.toBeInTheDocument()
    expect(screen.getByTestId('cockpit-progress')).toHaveTextContent('10')
  })

  it('leads with the item and hides generated references in the cockpit and both unattended banners', async () => {
    const legacyJob = 'P-2-deadbeefdeadbeefdeadbeefdeadbeef'
    const legacyOrder = 'CELL-deadbeefdeadbeefdead'
    running({ job_number: legacyJob, order_number: legacyOrder, step_sequence: 2 })
    world.coverage = {
      production_running: true,
      unattended: true,
      session_state: 'ACTIVE',
      job: {
        id: 'job-1', job_number: legacyJob, order_number: legacyOrder, step_sequence: 2,
        product_code: 'WIDGET-A100', product_name: 'Widget',
      },
      intervals: [],
    }
    renderScreen()
    expect(await screen.findByText(/No operator has joined WIDGET-A100 · Widget/)).toBeVisible()
    const user = userEvent.setup()
    await user.click(screen.getByRole('tab', { name: 'Live Cockpit' }))
    const bar = await screen.findByTestId('cockpit-command-bar')
    expect(within(bar).getByRole('heading', { name: 'WIDGET-A100 · Widget' })).toBeVisible()
    expect(within(bar).getByTestId('operator-job-reference')).toHaveTextContent('Step 2')
    expect(screen.getByText(/No operator has joined WIDGET-A100 · Widget/)).toBeVisible()
    expect(bar).not.toHaveTextContent(legacyJob)
    expect(bar).not.toHaveTextContent(legacyOrder)
  })

  it('labels unattended production and a period that needs reconciliation', async () => {
    world.learning = {
      learning_mode: true, valid_observations: 0, min_observations: 10,
      staffing_arrangement: 'UNSTAFFED', open_rework: false,
    }
    running()
    world.coverage = {
      production_running: true,
      unattended: true,
      session_state: 'ACTIVE',
      job: { id: 'job-1', job_number: 'J-100' },
      intervals: [],
      uncertain_intervals: [{
        id: 'unc-1',
        reconciliation: 'needs_reconciliation',
        scheduled_shift: { id: 'shift-1', name: 'Days' },
        operator: { id: 1, username: 'op1' },
      }],
    }
    renderScreen()
    await openJob()
    expect(screen.getByText(/Unattended production/)).toHaveTextContent('No operator has joined WIDGET-A100 · Widget.')
    expect(screen.getByTestId('target-learning-card')).toHaveTextContent('not counted yet')
    expect(screen.getByRole('progressbar', { name: 'Target learning progress' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Join shift' })).toBeInTheDocument()
    expect(screen.queryByTestId('run-oee')).not.toBeInTheDocument()
    expect(screen.getByTestId('eta-race-track')).toBeInTheDocument()
    expect(screen.queryByText(/labour/i)).not.toBeInTheDocument()
    expect(screen.queryByText(/cost/i)).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Reconcile' })).not.toBeInTheDocument()
  })

  it('lets a supervisor reconcile an uncertain interval from the banner', async () => {
    currentUser = SUPERVISOR
    running()
    world.coverage = {
      production_running: true,
      unattended: true,
      session_state: 'ACTIVE',
      job: { id: 'job-1', job_number: 'J-100' },
      intervals: [],
      uncertain_intervals: [{
        id: 'unc-1',
        reconciliation: 'needs_reconciliation',
        scheduled_shift: { id: 'shift-1', name: 'Days' },
        operator: { id: 2, username: 'op2', display_name: 'Other Person' },
        started_at: '2026-01-13T13:00:00.000Z',
        suggested_end_at: '2026-01-13T14:00:00.000Z',
      }],
    }
    renderScreen()
    await openJob()
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'Reconcile' }))
    expect(await screen.findByRole('heading', { name: 'Reconcile participation' })).toBeInTheDocument()
    expect(screen.getByLabelText('End time')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Confirm & clear' }))
    await waitFor(() => {
      expect(posts.some((row) => row.url === '/api/v1/participation/reconcile/')).toBe(true)
    })
    const reconcile = posts.find((row) => row.url === '/api/v1/participation/reconcile/')
    expect(reconcile.body.interval_id).toBe('unc-1')
    expect(reconcile.body.ended_at).toBeTruthy()
    await waitFor(() => {
      expect(screen.queryByText(/Needs reconciliation/)).not.toBeInTheDocument()
    })
  })

  it('does not end the shift when the operator logs out', async () => {
    renderApp('/operator')
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Start my shift' }))
    expect(await screen.findByText(/On shift: Days/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Log out' }))
    await waitFor(() => {
      const urls = vi.mocked(fetch).mock.calls.map((call) => String(call[0]))
      expect(urls.some((url) => url.includes('/auth/logout/'))).toBe(true)
    })
    const urls = vi.mocked(fetch).mock.calls.map((call) => String(call[0]))
    expect(urls.some((url) => url.includes('/participation/end/'))).toBe(false)
  })

  it('adds a listed job in one action and can reorder or remove it', async () => {
    renderScreen()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Add J-100 to my schedule' }))
    expect(posts.at(-1).url).toBe('/api/v1/schedules/entries/')
    expect(posts.at(-1).body).toEqual({ workstation: 'st-1', job: 'job-1' })
    expect(posts.at(-1).body).not.toHaveProperty('status')
    expect(screen.getByRole('button', { name: 'Open J-100' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Add J-200 to my schedule' }))
    expect(await screen.findByRole('button', { name: 'Open J-200' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Move down J-100' }))
    expect(posts.at(-1).url).toBe('/api/v1/schedules/reorder/')
    expect(posts.at(-1).body.entries).toEqual(['entry-job-2', 'entry-job-1'])
    await user.click(screen.getByRole('button', { name: 'Remove J-200 from my schedule' }))
    expect(posts.at(-1).url).toBe('/api/v1/schedules/entries/entry-job-2/')
    expect(posts.at(-1).method).toBe('DELETE')
    expect(screen.queryByRole('button', { name: 'Open J-200' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Open J-100' })).toBeInTheDocument()
  })

  it('adds a scanned job without opening it', async () => {
    renderScreen()
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText('Scan barcode or enter job'), 'J-100')
    await user.click(screen.getByRole('button', { name: 'Add to schedule' }))
    expect(screen.queryByText('Job J-100', { exact: true, selector: '[data-testid="operator-job-reference"]' })).not.toBeInTheDocument()
    expect(await screen.findByRole('button', { name: 'Open J-100' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Job Scanner' })).toBeInTheDocument()
    expect(posts.at(-1).body).toEqual({ workstation: 'st-1', job: 'job-1' })
  })

  it('creates a job onto the schedule without starting it', async () => {
    world.scans = {
      B100: {
        outcome: 'item', message: '', job: null,
        product: {
          id: 'p-b', code: 'WIDGET-B100', name: 'Widget B100',
          barcode: 'B100', quantity_mode: 'SINGLE_UNIT',
        },
        order: null, choices: [],
        operation: { id: 'o', code: 'OP20', name: 'Assemble' },
        operations: [], quantity_mode: 'SINGLE_UNIT', suggested_quantity: 1, can_create: true,
      },
    }
    renderScreen()
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText('Scan barcode or enter job'), 'B100')
    await user.click(screen.getByRole('button', { name: 'Find job' }))
    expect(await screen.findByTestId('scan-draft-modal')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Close' }))
    await user.clear(screen.getByLabelText('Scan barcode or enter job'))
    await user.type(screen.getByLabelText('Scan barcode or enter job'), 'B100')
    await user.click(screen.getByRole('button', { name: 'Add to schedule' }))
    expect(await screen.findByTestId('scan-draft-modal')).toBeInTheDocument()
    await user.click(await screen.findByRole('button', { name: 'Create and add' }))
    expect(screen.getByRole('heading', { name: 'Job Scanner' })).toBeInTheDocument()
    await waitFor(() => {
      expect(screen.queryByTestId('scan-draft-modal')).not.toBeInTheDocument()
    })
    expect(screen.queryByRole('button', { name: 'Report downtime' })).not.toBeInTheDocument()
    expect(posts).toHaveLength(1)
    expect(posts[0].url).toContain('/schedules/from-scan/')
    expect(posts[0].url).not.toContain('/jobs/from-scan/')
    expect(posts[0].body).toMatchObject({
      code: 'B100', station: 'st-1', target: 'item', product: 'p-b', planned_quantity: 1,
    })
    expect(screen.getByRole('button', { name: 'Open B100' })).toBeInTheDocument()
  })

  it('opens the next job that is not done and joins the shift', async () => {
    const done = job({ id: 'job-done', job_number: 'J-DONE', status: 'COMPLETED', processed_total: 40 })
    world.jobs['job-done'] = done
    world.schedule = {
      id: 'sched-1',
      workstation: { id: 'st-1', code: 'ST-01', name: 'Bench 1' },
      local_date: '2026-12-11',
      time_zone: 'UTC',
      period: 'shift',
      shift: { id: 'shift-1', name: 'Days' },
      entries: [{ id: 'entry-next', done: false, job: world.jobs['job-2'] }],
      completed_entries: [{ id: 'entry-done', done: true, job: done }],
    }
    world.coverage = {
      production_running: false,
      unattended: false,
      session_state: null,
      job: null,
      intervals: [{
        id: 'int-1',
        operator: { id: 1, username: 'op1' },
        scheduled_shift: { id: 'shift-1', name: 'Days' },
        job: null,
        ended_at: null,
        data_quality: 'CONFIRMED',
      }],
      uncertain_intervals: [],
    }
    renderScreen()
    const user = userEvent.setup()
    expect(await screen.findByText(/Days · 11 Dec/)).toBeInTheDocument()
    await user.click(await screen.findByRole('button', { name: 'Start next J-200' }))
    await waitFor(() => {
      expect(posts.some((post) => post.url === '/api/v1/production/start/' && post.body.job === 'job-2')).toBe(true)
    })
    expect(await screen.findByTestId('operator-job-reference')).toHaveTextContent('Job J-200')
    await waitFor(() => {
      expect(posts.some((post) => post.url === '/api/v1/participation/join/' && post.body.job === 'job-2')).toBe(true)
    })
    expect(screen.queryByRole('heading', { name: 'My schedule' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Add to my schedule/ })).not.toBeInTheDocument()
  })

  it('opens a scheduled job without starting it, and offers add only before the job is running', async () => {
    world.schedule = {
      id: 'sched-1',
      workstation: { id: 'st-1', code: 'ST-01', name: 'Bench 1' },
      local_date: '2026-12-11',
      time_zone: 'UTC',
      period: 'day',
      shift: null,
      entries: [{ id: 'entry-job-1', done: false, job: world.jobs['job-1'] }],
      completed_entries: [],
    }
    world.coverage = {
      production_running: false,
      unattended: false,
      session_state: null,
      job: null,
      intervals: [{
        id: 'int-1',
        operator: { id: 1, username: 'op1' },
        job: null,
        ended_at: null,
        scheduled_shift: { id: 'shift-1', name: 'Days' },
      }],
      uncertain_intervals: [],
    }
    renderScreen()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Open J-100' }))
    expect(await screen.findByTestId('operator-job-reference')).toHaveTextContent('Job J-100')
    expect(screen.getByRole('button', { name: /Add to my schedule/ })).toBeInTheDocument()
    await waitFor(() => {
      expect(posts.some((post) => post.url === '/api/v1/participation/join/' && post.body.job === 'job-1')).toBe(true)
    })
    expect(posts.some((post) => String(post.url).includes('/production/start/'))).toBe(false)
    await user.click(screen.getByRole('button', { name: 'Start' }))
    expect(await screen.findByRole('button', { name: 'Report downtime' })).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'My schedule' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Add to my schedule/ })).not.toBeInTheDocument()
  })

  it('shows the signing operator on the shift bar without a saved banner', async () => {
    world.coverage = {
      production_running: false,
      unattended: false,
      session_state: null,
      job: null,
      intervals: [{
        id: 'int-1',
        operator: { id: 1, username: 'op1', display_name: 'Op One' },
        scheduled_shift: { id: 'shift-1', name: 'Days' },
        job: null,
        ended_at: null,
        data_quality: 'CONFIRMED',
      }],
      uncertain_intervals: [],
    }
    renderScreen()
    expect(await screen.findByText('Op One')).toBeInTheDocument()
    expect(await screen.findByText(/On shift: Days/)).toBeInTheDocument()
    expect(screen.queryByTestId('action-saved')).not.toBeInTheDocument()
  })

  it('lists finished schedule jobs on the history page, not inline on Operator', async () => {
    const done = job({ id: 'job-done', job_number: 'J-DONE', status: 'COMPLETED', processed_total: 40 })
    world.jobs['job-done'] = done
    world.schedule = {
      id: 'sched-1',
      workstation: { id: 'st-1', code: 'ST-01', name: 'Bench 1' },
      local_date: '2026-12-11',
      time_zone: 'UTC',
      period: 'day',
      shift: null,
      entries: [],
      completed_entries: [{ id: 'entry-done', done: true, job: done }],
    }
    const user = userEvent.setup()
    renderApp('/operator')
    expect(screen.queryByRole('heading', { name: 'History' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'View J-DONE' })).not.toBeInTheDocument()
    const historyLink = await screen.findByRole('link', { name: 'History (1)' })
    expect(historyLink).toHaveAttribute('href', '/operator/history')
    await user.click(historyLink)
    expect(await screen.findByRole('heading', { name: 'History' })).toBeInTheDocument()
    expect(screen.getByTestId('screen-fit')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'View J-DONE' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Open J-DONE' })).not.toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Done' })).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'View J-DONE' }))
    expect(await screen.findByTestId('operator-job-reference')).toHaveTextContent('Job J-DONE')
    expect(screen.getByRole('button', { name: 'All jobs' })).toBeInTheDocument()
  })

  it('selects the workstation named in the address', async () => {
    localStorage.setItem('shoestring.workstation', JSON.stringify({
      id: 'st-other', code: 'ST-9', name: 'Other bench', cell: null,
    }))
    renderApp('/operator?workstation=st-1')
    expect(await screen.findByRole('region', { name: 'Current workstation' })).toHaveTextContent('Bench 1 (ST-01)')
    expect(screen.queryByText(/Ask a supervisor/)).not.toBeInTheDocument()
  })

  it('opens the quantity keypad for a new item while a job is still selected', async () => {
    world.scans = {
      B100: {
        outcome: 'item', message: '', job: null,
        product: {
          id: 'p-b', code: 'WIDGET-B100', name: 'Widget B100',
          barcode: 'B100', quantity_mode: 'SINGLE_UNIT',
        },
        order: null, choices: [],
        operation: { id: 'o', code: 'OP20', name: 'Assemble' },
        operations: [], quantity_mode: 'SINGLE_UNIT', suggested_quantity: 1, can_create: true,
      },
    }
    running()
    renderScreen()
    const user = userEvent.setup()
    // Open the running job, then come back to the jobs list without closing it.
    await user.click(await screen.findByRole('button', { name: jobCardName('J-100') }))
    expect(await screen.findByTestId('operator-cockpit')).toBeInTheDocument()
    await user.click(screen.getByRole('tab', { name: 'Jobs & Schedule' }))
    expect(await screen.findByLabelText('Scan barcode or enter job')).toBeInTheDocument()

    await user.type(screen.getByLabelText('Scan barcode or enter job'), 'B100')
    await user.click(screen.getByRole('button', { name: 'Find job' }))
    expect(await screen.findByTestId('scan-draft-modal')).toBeInTheDocument()
    expect(screen.getByRole('group', { name: 'Planned quantity keypad' })).toBeInTheDocument()
  })

  it('shows a visible error when the scan lookup fails', async () => {
    world.scanLookupFailure = {
      status: 500, code: 'server_error', message: 'The scanner could not read that code.', details: null,
    }
    renderScreen()
    const user = userEvent.setup()
    const box = await screen.findByLabelText('Scan barcode or enter job')
    await user.type(box, 'B100')
    await user.click(screen.getByRole('button', { name: 'Find job' }))
    expect(await screen.findByText('The scanner could not read that code.')).toBeInTheDocument()
    expect(box).toHaveValue('B100')
  })

  it('says so when Find job is pressed with nothing scanned', async () => {
    renderScreen()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Find job' }))
    expect(await screen.findByText('Scan or type a job number first.')).toBeInTheDocument()
  })

  it('opens scan quantity entry in a centered modal', async () => {
    world.scans = {
      B100: {
        outcome: 'item', message: '', job: null,
        product: {
          id: 'p-b', code: 'WIDGET-B100', name: 'Widget B100',
          barcode: 'B100', quantity_mode: 'SINGLE_UNIT',
        },
        order: null, choices: [],
        operation: { id: 'o', code: 'OP20', name: 'Assemble' },
        operations: [], quantity_mode: 'SINGLE_UNIT', suggested_quantity: 1, can_create: true,
      },
    }
    renderScreen()
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText('Scan barcode or enter job'), 'B100')
    await user.click(screen.getByRole('button', { name: 'Find job' }))
    expect(await screen.findByTestId('scan-draft-modal')).toBeInTheDocument()
    expect(screen.getByTestId('planned-quantity')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Close' }))
    expect(screen.queryByTestId('scan-draft-modal')).not.toBeInTheDocument()
  })
})
