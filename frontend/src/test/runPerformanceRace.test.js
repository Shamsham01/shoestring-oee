import { describe, expect, it } from 'vitest'
import { computeRaceMetrics, formatEtaFinish } from '../operator/runPerformanceRace'

describe('computeRaceMetrics pace delta', () => {
  it('uses productive remaining seconds, not wall-clock finish times', () => {
    const result = {
      progress: { done: 10, planned: 20, remaining: 10 },
      performance: { available: true, operating_minutes: 25, ideal_minutes: 20 },
      eta_at_standard: {
        available: true,
        finish_at: '2026-01-19T06:30:00+00:00',
        remaining_productive_seconds: 60 * 60,
      },
      eta_at_current_pace: {
        available: true,
        finish_at: '2026-01-16T23:26:00+00:00',
        remaining_productive_seconds: 56 * 60,
      },
    }
    const race = computeRaceMetrics(result)
    expect(race.deltaMinutes).toBe(4)
    expect(race.deltaLabel).toBe('Ahead by 4 min')
  })

  it('reports behind when pace remaining exceeds standard remaining', () => {
    const result = {
      progress: { done: 10, planned: 20, remaining: 10 },
      performance: { available: true, operating_minutes: 25, ideal_minutes: 20 },
      eta_at_standard: {
        available: true,
        finish_at: '2026-06-02T10:45:00+00:00',
        remaining_productive_seconds: 20 * 60,
      },
      eta_at_current_pace: {
        available: true,
        finish_at: '2026-06-02T10:50:00+00:00',
        remaining_productive_seconds: 50 * 60,
      },
    }
    const race = computeRaceMetrics(result)
    expect(race.deltaMinutes).toBe(-30)
    expect(race.deltaLabel).toBe('Behind by 30 min')
  })

  it('reports on pace when productive remainings match', () => {
    const result = {
      progress: { done: 15, planned: 20, remaining: 5 },
      performance: { available: true, operating_minutes: 25, ideal_minutes: 30 },
      eta_at_standard: {
        available: true,
        finish_at: '2026-06-02T10:30:00+00:00',
        remaining_productive_seconds: 5 * 60,
      },
      eta_at_current_pace: {
        available: true,
        finish_at: '2026-06-02T10:25:00+00:00',
        remaining_productive_seconds: 5 * 60,
      },
    }
    const race = computeRaceMetrics(result)
    expect(race.deltaLabel).toBe('On pace')
  })
})

describe('formatEtaFinish', () => {
  it('shows clock only for today', () => {
    const now = new Date('2026-06-02T08:00:00+00:00')
    const formatted = formatEtaFinish('2026-06-02T10:45:00+00:00', now)
    expect(formatted).toMatch(/10:45/)
    expect(formatted).not.toMatch(/Mon|Tue|Wed|Thu|Fri|Sat|Sun/)
  })

  it('includes weekday when the ETA is on another day', () => {
    const now = new Date('2026-06-02T08:00:00+00:00')
    const formatted = formatEtaFinish('2026-06-08T07:43:00+00:00', now)
    expect(formatted).toMatch(/Mon/)
    expect(formatted).toMatch(/07:43/)
  })
})