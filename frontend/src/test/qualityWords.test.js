import { describe, expect, it } from 'vitest'
import { qualityProblem, ratioLabel } from '../operator/words'

describe('quality figures', () => {
  it('rejects a quantity that is not a waiting unit', () => {
    expect(qualityProblem({ value: 0, available: 4 })).toBe('Enter at least 1.')
    expect(qualityProblem({ value: 1.5, available: 4 })).toBe('Enter at least 1.')
    expect(qualityProblem({ value: 5, available: 4 })).toMatch(/4 or fewer/)
    expect(qualityProblem({ value: 1000001, available: 1000001 })).toMatch(/1,000,000/)
    expect(qualityProblem({ value: 3, available: 4 })).toBe('')
  })

  it('prints a ratio only when the server returned one', () => {
    expect(ratioLabel(null)).toBe('Not available')
    expect(ratioLabel({ numerator: 7, denominator: 10 })).toBe('7 of 10')
  })
})
