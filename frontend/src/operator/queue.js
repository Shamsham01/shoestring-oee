import { ApiError } from '../api/client'
import { clock } from './clock'

export const QUEUE_KEY = 'shoestring.commandQueue'
export const STATION_KEY = 'shoestring.workstation'

const inflight = new Map()

export function resetInflight() {
  inflight.clear()
}

export function loadJson(storage, key, fallback) {
  try {
    const raw = storage.getItem(key)
    if (!raw) return fallback
    return JSON.parse(raw)
  } catch {
    return fallback
  }
}

export function loadQueue(storage) {
  const parsed = loadJson(storage, QUEUE_KEY, [])
  return Array.isArray(parsed) ? parsed : []
}

export function saveQueue(storage, items) {
  storage.setItem(QUEUE_KEY, JSON.stringify(items))
}

export function loadStation(storage) {
  const parsed = loadJson(storage, STATION_KEY, null)
  if (!parsed || typeof parsed.id !== 'string') return null
  return parsed
}

export function saveStation(storage, station) {
  storage.setItem(STATION_KEY, JSON.stringify({
    id: station.id,
    code: station.code,
    name: station.name,
    cell: station.cell ?? null,
  }))
}

/**
 * One user action. Retries must reuse the returned key, body and occurred_at.
 * A confirmation that changes the body is a new key and may reuse occurredAt.
 */
export function createCommand({ username, path, fields, occurredAt, now = clock.now, newKey = clock.key }) {
  const occurred_at = occurredAt ?? now().toISOString()
  return {
    key: newKey(),
    username,
    path,
    occurred_at,
    body: { ...fields, occurred_at },
  }
}

/** How the screen should treat a failed command. Retry keeps the stored action. */
export function failureKind(error) {
  if (!error || error.name === 'AbortError' || error.status === 0 || error.code === 'network_error') {
    return 'retry'
  }
  if (error.status === 401 || error.code === 'not_authenticated') return 'session'
  if (error.status === 429 || error.code === 'throttled') return 'retry'
  if (error.status === 503 || error.status >= 500) return 'retry'
  if (error.code === 'over_production_unconfirmed') return 'confirm'
  if (error.code === 'short_close_reason_required') return 'short_close'
  if (error.code === 'idempotency_conflict') return 'conflict'
  if (error.status === 409) return 'refresh'
  return 'reject'
}

export function operatorMessage(error) {
  const kind = failureKind(error)
  if (kind === 'retry') {
    if (error?.status === 429) {
      return 'Too many actions were sent just now. This action is saved on this device and can be sent again.'
    }
    if (error?.status >= 500) {
      return 'The server could not save this action. It is saved on this device and can be sent again.'
    }
    return 'Cannot reach the server. This action is saved on this device and can be sent again.'
  }
  if (kind === 'session') return 'Your session has ended. Sign in again to send this action.'
  if (kind === 'conflict') {
    return 'This action no longer matches the first attempt. Refresh the job and record it again if it is still needed.'
  }
  return error?.message || 'The action was not saved.'
}

export function reconcileQueue(items, username) {
  if (!username) return { keep: items, discarded: [] }
  return {
    keep: items.filter((item) => item.username === username),
    discarded: items.filter((item) => item.username !== username),
  }
}

export function dropCommand(storage, key) {
  saveQueue(storage, loadQueue(storage).filter((item) => item.key !== key))
}

export function rememberCommand(storage, command) {
  const rest = loadQueue(storage).filter((item) => item.key !== command.key)
  saveQueue(storage, [...rest, command])
}

/**
 * Send a stored command. A retry passes the same object and does not mint a new key or time.
 * Returns the in-flight promise when the same key is already being sent.
 */
export function sendCommand(command, request) {
  const existing = inflight.get(command.key)
  if (existing) return existing
  const run = Promise.resolve().then(() => request(command)).finally(() => {
    if (inflight.get(command.key) === run) inflight.delete(command.key)
  })
  inflight.set(command.key, run)
  return run
}

export function waitingError() {
  return new ApiError(0, 'waiting', 'Send the waiting action before starting another.')
}
