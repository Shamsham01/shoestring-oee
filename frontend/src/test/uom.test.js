import { describe, expect, it } from 'vitest'
import {
  countWithUnit,
  formatByUnit,
  quantityWithUnit,
  runRateText,
} from '../lib/uom'

describe('unit of measure formatting', () => {
  it('formats a quantity with its unit', () => {
    expect(quantityWithUnit(12, 'pcs')).toBe('12 pcs')
    expect(quantityWithUnit(3, 'm')).toBe('3 m')
  })

  it('formats mixed rollups without summing unlike units', () => {
    expect(formatByUnit([{ unit: 'pcs', quantity: 120 }, { unit: 'm', quantity: 45 }]))
      .toBe('120 pcs · 45 m')
  })

  it('uses homogeneous units for simple counts', () => {
    const figure = countWithUnit({
      output: 10,
      unit_of_measure: 'pcs',
      output_mixed_units: false,
      output_by_unit: [{ unit: 'pcs', quantity: 10 }],
      reason: null,
    }, 'output')
    expect(figure.primary).toBe('10 pcs')
  })

  it('shows mixed-unit detail instead of a single total', () => {
    const figure = countWithUnit({
      output: null,
      output_mixed_units: true,
      output_by_unit: [{ unit: 'kg', quantity: 4 }, { unit: 'm', quantity: 6 }],
      reason: null,
    }, 'output')
    expect(figure.primary).toBe('4 kg · 6 m')
    expect(figure.detail).toBe('Mixed units')
  })

  it('derives run rate with the product unit', () => {
    expect(runRateText({ done: 10, operatingMinutes: 60, unit: 'pcs' })).toBe('10 pcs/hr')
  })
})