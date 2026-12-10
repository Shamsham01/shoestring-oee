import { describe, expect, it } from 'vitest'
import { completionPreview, outputPreview, qualityProblem, ratioLabel } from '../operator/words'

describe('quality figures', () => {
  it('rejects a quantity that is not a waiting unit', () => {
    expect(qualityProblem({ value: 0, available: 4 })).toBe('Enter at least 1.')
    expect(qualityProblem({ value: 1.5, available: 4 })).toBe('Enter at least 1.')
    expect(qualityProblem({ value: 5, available: 4 })).toMatch(/4 or fewer/)
    expect(qualityProblem({ value: 1000001, available: 1000001 })).toMatch(/1,000,000/)
    expect(qualityProblem({ value: 3, available: 4 })).toBe('')
  })

  it('shows the total an output entry would store', () => {
    expect(outputPreview({ method: 'ADDITIONAL', digits: '3', processed: 4, planned: 10 })).toMatchObject({
      recorded: 4, entered: 3, expected: 7, added: 3,
    })
    expect(outputPreview({ method: 'CUMULATIVE', digits: '7', processed: 4, planned: 10 })).toMatchObject({
      expected: 7, added: 3,
    })
    expect(outputPreview({ method: 'CUMULATIVE', digits: '4', processed: 4, planned: 10 }).expected).toBeNull()
    expect(outputPreview({ method: 'ADDITIONAL', digits: '', processed: 4, planned: 10 }).expected).toBeNull()
  })

  it('keeps a blank completion on the quantity already recorded', () => {
    expect(completionPreview({
      processed: 7, planned: 10, finalMethod: 'ADDITIONAL', finalValue: '',
    })).toMatchObject({ total: 7, short: true, over: false })
    expect(completionPreview({
      processed: 7, planned: 10, finalMethod: 'ADDITIONAL', finalValue: '4',
    })).toMatchObject({ total: 11, over: true })
  })

  it('prints a ratio only when the server returned one', () => {
    expect(ratioLabel(null)).toBe('Not available')
    expect(ratioLabel({ numerator: 7, denominator: 10 })).toBe('7 of 10')
  })
})
