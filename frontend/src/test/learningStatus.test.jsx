import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import LearningStatus from '../operator/LearningStatus'

describe('LearningStatus', () => {
  it('shows the timeline while the article is still learning', () => {
    render(<LearningStatus learning={{
      learning_mode: true, valid_observations: 2, min_observations: 10, staffing_arrangement: 'ONE',
    }} />)
    expect(screen.getByRole('heading', { name: 'Target Learning' })).toBeInTheDocument()
    expect(screen.getByRole('progressbar', { name: 'Target Learning' })).toBeInTheDocument()
  })

  it('hides the card once a standard is active', () => {
    const { container } = render(<LearningStatus learning={{
      learning_mode: false, valid_observations: 12, min_observations: 10, staffing_arrangement: 'ONE',
    }} />)
    expect(container).toBeEmptyDOMElement()
  })
})