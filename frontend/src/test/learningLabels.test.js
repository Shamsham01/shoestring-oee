import { describe, expect, it } from 'vitest'
import { exclusionSummaryText, learningStaffingText } from '../operator/learningLabels'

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
describe('learningStaffingText', () => {
  it.each(['ONE', 'TWO_OR_MORE'])('does not show a separate %s learning stream', (label) => {
    expect(learningStaffingText(label)).toBe('')
  })

  it('keeps the join guidance when nobody has joined the job', () => {
    expect(learningStaffingText('UNSTAFFED')).toContain('Join the shift')
  })
})
