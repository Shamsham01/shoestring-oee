import { describe, expect, it } from 'vitest'
import {
  downtimeRows,
  factorContext,
  percentText,
  qualityLossRows,
  shiftHourChart,
  shiftTimeBreakdown,
  timeBreakdown,
} from '../components/operator/workstationAnalyticsModel'

describe('workstation analytics figures', () => {
  it('sorts downtime by displayed minutes, then count, then name', () => {
    const rows = downtimeRows([
      { id: 'u', name: 'Unclassified', seconds: 60, count: 1 },
      { id: 'break', name: 'Short personal break', seconds: 24 * 60, count: 2 },
      { id: 'fault', name: 'Equipment fault', seconds: 6 * 60, count: 2 },
      { id: 'instr', name: 'Waiting for instructions', seconds: 70, count: 3 },
      { id: 'mat', name: 'Waiting for material', seconds: 21 * 60, count: 4 },
      { id: 'qual', name: 'Quality investigation', seconds: 11 * 60, count: 1 },
      { id: 'zero', name: 'Ignored', seconds: 0, count: 0 },
    ])
    expect(rows.map((row) => row.name)).toEqual([
      'Short personal break',
      'Waiting for material',
      'Quality investigation',
      'Equipment fault',
      'Waiting for instructions',
      'Unclassified',
    ])
    expect(rows[0].caption).toBe('24m (2)')
    expect(rows[0].minutes).toBe(24)
    expect(rows.at(-1).cumulative).toBe(1)
    expect(rows[4].minutes).toBe(rows[5].minutes)
    expect(rows[4].count).toBeGreaterThan(rows[5].count)
  })

  it('breaks equal downtime minutes and counts by name', () => {
    const rows = downtimeRows([
      { id: 'b', name: 'Waiting for instructions', seconds: 60, count: 1 },
      { id: 'a', name: 'Unclassified', seconds: 60, count: 1 },
    ])
    expect(rows.map((row) => row.name)).toEqual(['Unclassified', 'Waiting for instructions'])
  })

  it('sorts scrap and rework by quantity, then name, and keeps rework apart', () => {
    const losses = qualityLossRows({
      by_reason: [
        { reason: 'r1', name: 'Surface scratch', disposition: 'FIRST_PASS_SCRAP', quantity: 2 },
        { reason: 'r2', name: 'Wrong component', disposition: 'FIRST_PASS_SCRAP', quantity: 9 },
        { reason: 'r3', name: 'Dimensional', disposition: 'REWORK_SCRAP', quantity: 9 },
        { reason: 'r4', name: 'Fit issue', disposition: 'REWORK_REQUIRED', quantity: 1 },
        { reason: 'r5', name: 'Assembly defect', disposition: 'REWORK_REQUIRED', quantity: 4 },
        { reason: 'r6', name: 'Accepted touch-up', disposition: 'REWORK_ACCEPTED', quantity: 3 },
        { reason: 'r7', name: 'Good', disposition: 'FIRST_PASS_GOOD', quantity: 8 },
      ],
    })
    expect(losses.scrap.map((row) => row.name)).toEqual([
      'Dimensional',
      'Wrong component',
      'Surface scratch',
    ])
    expect(losses.rework.map((row) => [row.name, row.quantity])).toEqual([
      ['Assembly defect', 4],
      ['Fit issue', 1],
    ])
    expect(losses.scrap.at(-1).cumulative).toBe(1)
    expect(percentText(losses.scrap[0].share)).toBe('45%')
  })

  it('reads rework reasons from a mixed quality policy payload', () => {
    const losses = qualityLossRows({
      mixed_policies: true,
      policies: [
        { by_reason: [{ reason: 'a', name: 'Burr', disposition: 'REWORK_REQUIRED', quantity: 1 }] },
        { by_reason: [{ reason: 'a', name: 'Burr', disposition: 'REWORK_REQUIRED', quantity: 2 }] },
      ],
    })
    expect(losses.scrap).toEqual([])
    expect(losses.rework).toEqual([
      expect.objectContaining({ name: 'Burr', quantity: 3, cumulative: 1 }),
    ])
  })

  it('treats a reason without a disposition as scrap', () => {
    const losses = qualityLossRows({
      by_reason: [{ name: 'No reason', quantity: 4 }],
    })
    expect(losses.scrap.map((row) => row.name)).toEqual(['No reason'])
    expect(losses.rework).toEqual([])
  })

  it('builds a planned-time split only from real minute fields', () => {
    expect(timeBreakdown({ available: false, planned_minutes: 10, operating_minutes: 8, verified_loss_minutes: 2 })).toBeNull()
    expect(timeBreakdown({ available: true, numerator: 8, denominator: 10 })).toBeNull()
    const split = timeBreakdown({
      available: true,
      planned_minutes: 90,
      operating_minutes: 72,
      verified_loss_minutes: 18,
    })
    expect(split).toMatchObject({
      label: 'Today',
      planned: 90,
      running: 72,
      downtime: 18,
    })
    expect(split.runningShare).toBeCloseTo(0.8)
    expect(shiftTimeBreakdown({
      downtime: { planned_minutes: null, operating_minutes: null, verified_loss_minutes: 0 },
    })).toBeNull()
  })

  it('charts shift hours from minutes, and from OEE when minutes are absent', () => {
    const minutes = shiftHourChart([
      {
        label: '10:00',
        start: 't2',
        availability: { operating_minutes: 50, verified_loss_minutes: 10 },
      },
      {
        label: '09:00',
        start: 't1',
        availability: { operating_minutes: 40, verified_loss_minutes: 20 },
      },
    ])
    expect(minutes.mode).toBe('minutes')
    expect(minutes.points.map((point) => point.label)).toEqual(['10:00', '09:00'])
    expect(minutes.points[0].runningHeight).toBeCloseTo((50 / 60) * 100)
    expect(minutes.points[0].downtimeHeight).toBeCloseTo((10 / 60) * 100)
    expect(minutes.points[1].runningHeight).toBeCloseTo((40 / 60) * 100)

    const oee = shiftHourChart([
      { label: '11:00', start: 't3', oee: { available: true, numerator: 1, denominator: 2 } },
      { label: '12:00', start: 't4', oee: { available: false, numerator: null, denominator: null, reason: 'learning' } },
    ])
    expect(oee.mode).toBe('oee')
    expect(oee.points.map((point) => point.label)).toEqual(['11:00'])
    expect(shiftHourChart([])).toBeNull()
  })

  it('explains a missing factor from the API label, then a standard reason', () => {
    expect(factorContext('oee', null)).toBe('')
    expect(factorContext('oee', {
      available: false, reason: 'no_approved_standard', reason_label: 'No approved standard',
    })).toBe('No approved standard')
    expect(factorContext('performance', { available: false })).toBe(
      'Awaiting an approved cycle time or target learning.',
    )
    expect(factorContext('availability', {
      available: true,
      numerator: 72,
      denominator: 90,
      operating_minutes: 72,
      planned_minutes: 90,
    })).toBe('72 of 90 min planned')
    expect(factorContext('quality', { available: true, numerator: 9, denominator: 10 })).toBe('9 / 10')
    const detail = 'Job J1: 10 processed, 12 first-pass good, 0 first-pass scrap, 0 rework required (0 rework accepted, 0 rework scrap). Those quality records do not add up. Fix the quality records on job J1.'
    expect(factorContext('quality', {
      available: false,
      reason: 'quality_invalid',
      reason_label: 'Quality records do not add up.',
      detail,
    })).toBe(detail)
    expect(factorContext('oee', {
      available: false,
      reason: 'quality_invalid',
      reason_label: detail,
    })).toBe(detail)
  })
})
