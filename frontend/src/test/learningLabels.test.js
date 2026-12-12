import { describe, expect, it } from 'vitest'
import { exclusionSummaryText } from '../operator/learningLabels'

describe('exclusionSummaryText', () => {
  it('formats excluded observations with human-readable flags', () => {
    const text = exclusionSummaryText({
      excluded_observations: 4,
      latest_exclusion_flags: ['staffing_unknown', 'no_productive_time'],
    })
    expect(text).toContain('4 observations excluded')
    expect(text).toContain('no operator joined')
  })
})