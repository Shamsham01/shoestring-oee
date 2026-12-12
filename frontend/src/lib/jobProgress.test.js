import { describe, expect, it } from 'vitest'
import {
  jobOrderGood,
  jobPlannedQuantity,
  jobProgressPercent,
  remainingGoodParts,
} from './jobProgress'

const job = {
  planned_quantity: 125,
  current_planned_quantity: 125,
  processed_total: 127,
  good_total: 125,
}

describe('jobProgress', () => {
  it('shows 100% when 125 good of 125 planned with scrap recorded separately', () => {
    expect(jobOrderGood(job)).toBe(125)
    expect(jobPlannedQuantity(job)).toBe(125)
    expect(jobProgressPercent(125, 125)).toBe(100)
    expect(remainingGoodParts(job)).toBe(0)
  })

  it('shows 98.4% when 123 good of 125 planned with 2 scrap', () => {
    const partial = { ...job, processed_total: 125, good_total: 123 }
    expect(jobOrderGood(partial)).toBe(123)
    expect(jobProgressPercent(123, 125)).toBe(98.4)
    expect(remainingGoodParts(partial)).toBe(2)
  })

  it('uses operator panel progress when present', () => {
    const progress = { done: 123, planned: 125, remaining: 2 }
    const row = {
      planned_quantity: 125,
      current_planned_quantity: 125,
      processed_total: 125,
      good_total: 123,
    }
    expect(remainingGoodParts(row, null, null, progress)).toBe(2)
    expect(jobPlannedQuantity(row, progress)).toBe(125)
  })

  it('derives good from quality bars', () => {
    const bars = { quality: { good: 40, scrap: 2, processed: 42 } }
    expect(jobOrderGood({ processed_total: 42 }, null, bars)).toBe(40)
    expect(remainingGoodParts({ planned_quantity: 50 }, null, bars)).toBe(10)
  })
})