import { readFileSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { django, manage } from './stack.js'

function adminPassword() {
  const value = process.env.E2E_PASSWORD
  if (!value) throw new Error('E2E_PASSWORD is not set')
  return value
}

const script = readFileSync(
  resolve(dirname(fileURLToPath(import.meta.url)), '../ensure_shift_calendar.py'),
  'utf8',
)

function parseJsonLine(output) {
  const line = output.trim().split('\n').filter((item) => item.startsWith('{')).pop()
  if (!line) throw new Error(`No JSON from shift calendar ensure:\n${output}`)
  return JSON.parse(line)
}

/** Idempotent: one always-on shift so suggested-shift is ``ok`` at any CI clock. */
export function ensureE2eShiftCalendar() {
  try {
    const output = django(script)
    return parseJsonLine(output)
  } catch (error) {
    if (!process.env.CI) throw error
    const output = manage(['shell', '-c', script])
    return parseJsonLine(output)
  }
}

async function csrfHeaders(api, origin) {
  await api.get('/api/v1/auth/csrf/')
  const cookies = await api.storageState()
  const csrf = cookies.cookies.find((cookie) => cookie.name === 'csrftoken')?.value
  return {
    'X-CSRFToken': csrf || '',
    Origin: origin,
  }
}

async function adminApi(baseURL) {
  const { request } = await import('@playwright/test')
  const api = await request.newContext({ baseURL })
  const origin = baseURL.replace(/\/$/, '')
  const headers = await csrfHeaders(api, origin)
  const login = await api.post('/api/v1/auth/login/', {
    data: { username: 'e2e-admin', password: adminPassword() },
    headers,
  })
  if (!login.ok()) {
    throw new Error(`e2e-admin login failed: ${login.status()} ${await login.text()}`)
  }
  return { api, origin }
}

async function suggestedStatus(api, workstationId) {
  const response = await api.get(
    `/api/v1/participation/suggested-shift/?workstation=${workstationId}`,
  )
  if (!response.ok()) return 'unavailable'
  const body = await response.json()
  return body.status
}

/**
 * Administrator REST fallback when Django shell is unavailable; mirrors ensure_shift_calendar.py.
 */
export async function ensureE2eShiftCalendarViaApi(page) {
  const baseURL = process.env.E2E_BASE_URL || 'http://127.0.0.1:18080'
  const stations = await page.request.get('/api/v1/stations/?page_size=100')
  if (!stations.ok()) throw new Error(`stations list failed: ${stations.status()}`)
  const list = (await stations.json()).results || []
  if (list.length === 0) return { action: 'error', detail: 'no_stations' }

  const momentCheck = await Promise.all(list.map(async (station) => {
    const response = await page.request.get(
      `/api/v1/participation/suggested-shift/?workstation=${station.id}`,
    )
    if (!response.ok()) return false
    return (await response.json()).status === 'ok'
  }))
  if (momentCheck.every(Boolean)) return { action: 'none', status: 'ok' }

  const { api, origin } = await adminApi(baseURL)
  const headers = await csrfHeaders(api, origin)

  const shifts = await api.get('/api/v1/calendar/shifts/')
  if (!shifts.ok()) throw new Error(`calendar shifts list failed: ${shifts.status()}`)
  let shift = (await shifts.json()).results?.find((row) => row.name === 'E2E 24/7')
  const siteId = list[0].site
  const shiftBody = {
    site: siteId,
    name: 'E2E 24/7',
    local_start: '00:00:00',
    local_end: '00:00:00',
    effective_from: '2020-01-01',
    working_days: [1, 2, 3, 4, 5, 6, 7],
  }

  if (!shift) {
    const created = await api.post('/api/v1/calendar/shifts/', { data: shiftBody, headers })
    if (!created.ok()) throw new Error(`create shift failed: ${created.status()} ${await created.text()}`)
    shift = await created.json()
  } else {
    const patched = await api.patch(`/api/v1/calendar/shifts/${shift.id}/`, {
      data: shiftBody,
      headers,
    })
    if (!patched.ok()) throw new Error(`patch shift failed: ${patched.status()} ${await patched.text()}`)
    shift = await patched.json()
    for (const row of (await shifts.json()).results || []) {
      if (row.id !== shift.id) {
        await api.delete(`/api/v1/calendar/shifts/${row.id}/`, { headers })
      }
    }
  }

  const assignments = await api.get('/api/v1/calendar/assignments/')
  const existing = assignments.ok()
    ? (await assignments.json()).results?.find(
      (row) => String(row.shift) === String(shift.id) && row.level === 'site',
    )
    : null
  if (!existing) {
    const assign = await api.post('/api/v1/calendar/assignments/', {
      data: { site: siteId, name: 'E2E 24/7', shift: shift.id, effective_from: '2020-01-01' },
      headers,
    })
    if (!assign.ok()) {
      throw new Error(`create assignment failed: ${assign.status()} ${await assign.text()}`)
    }
  }

  await api.dispose()

  const ok = await Promise.all(list.map(async (station) => (
    (await suggestedStatus(page.request, station.id)) === 'ok'
  )))
  return { action: 'ensured', status: ok.every(Boolean) ? 'ok' : 'still_blocked', shift_id: shift.id }
}