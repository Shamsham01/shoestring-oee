import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import LearningStatus from '../operator/LearningStatus'

describe('LearningStatus', () => {
  it.each(['ONE', 'TWO_OR_MORE'])('shows the same count for %s', (label) => {
    render(<LearningStatus learning={{
      learning_mode: true, valid_observations: 2, min_observations: 10, staffing_arrangement: label,
    }} />)
    expect(screen.getByRole('heading', { name: 'Target Learning' })).toBeInTheDocument()
    expect(screen.getByRole('progressbar', { name: 'Target Learning' })).toBeInTheDocument()
    expect(screen.getByText('2 of 10 valid observations')).toBeInTheDocument()
    expect(screen.queryByText(/Staffing:/)).not.toBeInTheDocument()
  })

  it('shows the same progress when unstaffed, with a join hint', () => {
    render(<LearningStatus learning={{
      learning_mode: true, valid_observations: 2, min_observations: 10, staffing_arrangement: 'UNSTAFFED',
    }} />)
    expect(screen.getByText('2 of 10 valid observations')).toBeInTheDocument()
    expect(screen.getByText(/No operator is on this job/)).toBeInTheDocument()
  })

  it('hides the card once a standard is active', () => {
    const { container } = render(<LearningStatus learning={{
      learning_mode: false, valid_observations: 12, min_observations: 10, staffing_arrangement: 'ONE',
    }} />)
    expect(container).toBeEmptyDOMElement()
  })
})
