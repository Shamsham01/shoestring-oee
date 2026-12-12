import { describe, expect, it } from 'vitest'
import { ApiError } from '../api/client'
import { clock } from '../operator/clock'
import {
  createCommand,
  failureKind,
  operatorMessage,
  reconcileQueue,
} from '../operator/queue'
import {
  completionPreview,
  describeEvent,
  compactDurationLabel,
  durationLabel,
  liveAccount,
  panelMode,
  quantityProblem,
} from '../operator/words'

describe('command identity', () => {
  it('stores one key, body and time, and a retry reuses them', () => {
    const now = () => new Date('2026-12-09T10:15:00.000Z')
    const command = createCommand({
      username: 'op1',
      path: '/production/start/',
      fields: { station: 'st-1', job: 'job-1', trigger: 'MANUAL' },
      now,
      newKey: () => 'key-1',
    })
    const retry = { ...command }
    expect(retry).toEqual(command)
    expect(retry.key).toBe('key-1')
    expect(retry.occurred_at).toBe('2026-12-09T10:15:00.000Z')
    expect(retry.body.occurred_at).toBe(retry.occurred_at)
    expect(createCommand({
      username: 'op1',
      path: '/production/quantity/',
      fields: { session: 'sess-1', method: 'ADDITIONAL', value: 1, confirm_over_production: true },
      occurredAt: command.occurred_at,
      now: () => new Date('2026-12-09T11:00:00.000Z'),
      newKey: () => 'key-2',
    }).body.occurred_at).toBe('2026-12-09T10:15:00.000Z')
  })

  it('classifies timeout, disconnect, throttling and server overload as the same saved action', () => {
    expect(failureKind(new ApiError(0, 'network_error', 'down'))).toBe('retry')
    expect(failureKind({ name: 'AbortError' })).toBe('retry')
    expect(failureKind(new ApiError(429, 'throttled', 'slow'))).toBe('retry')
    expect(failureKind(new ApiError(503, 'unavailable', 'busy'))).toBe('retry')
    expect(failureKind(new ApiError(500, 'server_error', 'failed'))).toBe('retry')
    expect(failureKind(new ApiError(401, 'not_authenticated', 'Log in.'))).toBe('session')
    expect(failureKind(new ApiError(409, 'over_production_unconfirmed', 'Confirm.'))).toBe('confirm')
    expect(failureKind(new ApiError(409, 'short_close_reason_required', 'Reason.'))).toBe('short_close')
    expect(failureKind(new ApiError(409, 'idempotency_conflict', 'Mismatch.'))).toBe('conflict')
    expect(failureKind(new ApiError(409, 'invalid_state', 'Changed.'))).toBe('refresh')
    expect(failureKind(new ApiError(403, 'reason_not_permitted', 'No.'))).toBe('reject')
    expect(operatorMessage(new ApiError(429, 'throttled', 'slow'))).not.toMatch(/idempotency|projection|MQTT|fingerprint/i)
    expect(operatorMessage(new ApiError(409, 'idempotency_conflict', 'Mismatch.'))).not.toMatch(/idempotency/)
  })

  it('keeps another person from sending a saved action', () => {
    const items = [{ key: 'key-1', username: 'op1' }]
    expect(reconcileQueue(items, 'op1').discarded).toEqual([])
    expect(reconcileQueue(items, 'op2').keep).toEqual([])
    expect(reconcileQueue(items, 'op2').discarded).toEqual(items)
  })
})

describe('quantity and history words', () => {
  it('rejects a cumulative total that is not higher than the recorded quantity', () => {
    expect(quantityProblem({ method: 'CUMULATIVE', value: 12, processed: 12 })).toMatch(/higher than 12/)
    expect(quantityProblem({ method: 'CUMULATIVE', value: 13, processed: 12 })).toBe('')
    expect(quantityProblem({ method: 'ADDITIONAL', value: 0, processed: 12 })).toMatch(/at least 1/)
  })

  it('describes history in plain words without an email address', () => {
    const text = describeEvent({
      event_type: 'JOB_STARTED',
      occurred_at: '2026-12-09T10:15:00.000Z',
      operator_name: 'Sam Lee',
      station_name: 'Bench 1',
    })
    expect(text).toMatch(/Started by Sam Lee at Bench 1/)
    expect(text).not.toMatch(/@/)
    expect(describeEvent({
      event_type: 'QUANTITY_RECORDED',
      occurred_at: '2026-12-09T10:20:00.000Z',
      operator_name: 'Sam Lee',
      quantity_method: 'CUMULATIVE',
      quantity_entered: 12,
      quantity: 7,
    })).toMatch(/total so far 12/)
    expect(describeEvent({
      event_type: 'SESSION_SUSPENDED',
      occurred_at: '2026-12-09T10:25:00.000Z',
      operator_name: 'Sam Lee',
      station_name: 'Bench 1',
    })).toMatch(/Suspended by Sam Lee at Bench 1/)
    expect(describeEvent({
      event_type: 'SESSION_SUSPENDED',
      occurred_at: '2026-12-09T10:25:00.000Z',
      operator_name: 'Sam Lee',
      station_name: 'Bench 1',
      reason_name: 'Awaiting components',
    })).toMatch(/Suspended: Awaiting components by Sam Lee at Bench 1/)
  })

  it('asks for a short-close reason below plan and a warning above plan', () => {
    expect(completionPreview({ processed: 38, planned: 40, finalMethod: 'ADDITIONAL', finalValue: '' }).short).toBe(true)
    expect(completionPreview({ processed: 40, planned: 40, finalMethod: 'ADDITIONAL', finalValue: '5' }).over).toBe(true)
    expect(completionPreview({ processed: 0, planned: 40, finalMethod: 'ADDITIONAL', finalValue: '' }).empty).toBe(true)
  })

  it('offers start, pause and resume from the server state', () => {
    const job = { id: 'job-1', status: 'NOT_STARTED', current_session_status: null }
    const station = { current_session: null }
    expect(panelMode(job, station)).toBe('start')
    expect(panelMode(
      { ...job, status: 'IN_PROGRESS', current_session_status: 'ACTIVE' },
      { current_session: { job: 'job-1', state: 'ACTIVE' } },
    )).toBe('active')
    expect(panelMode(
      { ...job, current_session_status: 'PAUSED' },
      { current_session: { job: 'job-1', state: 'PAUSED' } },
    )).toBe('paused')
    expect(panelMode(
      { ...job, current_session_status: 'ACTIVE' },
      { current_session: { job: 'job-2', state: 'ACTIVE' } },
    )).toBe('elsewhere')
    expect(clock.now()).toBeInstanceOf(Date)
  })

  it('keeps net time still while paused and does not grow a closed session', () => {
    expect(durationLabel(180)).toBe('3 min 0 s')
    expect(durationLabel(3661)).toBe('1 h 1 min 1 s')
    expect(compactDurationLabel(9)).toBe('9s')
    expect(compactDurationLabel(125)).toBe('2m 5s')
    const account = {
      production_elapsed_seconds: 100,
      recorded_interruption_seconds: 40,
      net_productive_seconds: 60,
    }
    expect(liveAccount(account, {
      now: 10_000, fetchedAt: 0, sessionOpen: false, paused: false,
    })).toEqual({ elapsed: 100, interruption: 40, net: 60 })
    expect(liveAccount(account, {
      now: 5000, fetchedAt: 0, sessionOpen: true, paused: true,
    })).toEqual({ elapsed: 105, interruption: 45, net: 60 })
    expect(liveAccount(account, {
      now: 5000, fetchedAt: 0, sessionOpen: true, paused: false,
    })).toEqual({ elapsed: 105, interruption: 40, net: 65 })
  })
})
