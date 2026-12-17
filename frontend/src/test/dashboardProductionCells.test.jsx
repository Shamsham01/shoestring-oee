import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { expect, it } from 'vitest'
import WorkstationStrip from '../dashboard/WorkstationStrip'
import SiteBoard from '../home/SiteBoard'

const stations = [{ id: 'step', name: 'Bench 1', state: 'running' },
  { id: 'extra', name: 'Standalone', state: 'idle' }]
const cell = {
  id: 'cell', name: 'Cell 100', code: 'C100', station_ids: ['step'],
  counts: { good: 4, good_unit_of_measure: 'pcs' },
  oee: { available: true, numerator: 80, denominator: 100 },
}

it('shows finished production and keeps benches behind the cell drilldown', async () => {
  render(<MemoryRouter><WorkstationStrip stations={stations} cells={[cell]} /></MemoryRouter>)
  const cards = within(screen.getByTestId('production-cell-grid'))
  expect(cards.getByText('4 pcs finished')).toBeVisible()
  expect(cards.getByRole('link', { name: 'Open cell' })).toHaveAttribute('href', '/operator?cell=cell')
  expect(screen.getByText('Standalone')).toBeVisible()
  expect(cards.getByText("Workstations (1)").closest("details")).not.toHaveAttribute("open")
  await userEvent.click(cards.getByText('Workstations (1)'))
  expect(cards.getByRole('link', { name: 'Open workstation Bench 1' }))
    .toHaveAttribute('href', '/operator?cell=cell&station=step')
})

it('links to the cell from Site Board without requiring the bench detail', async () => {
  const root = {
    id: 'site', name: 'Site', kind: 'site', children: [{
      ...cell, kind: 'cell', children: [{ ...stations[0], kind: 'workstation', workstation: {} }],
    }],
  }
  render(<MemoryRouter><SiteBoard body={{ hierarchy: root }} measure="percent" /></MemoryRouter>)
  expect(screen.getByRole('link', { name: 'Cell 100' })).toHaveAttribute('href', '/operator?cell=cell')
  expect(screen.queryByRole('link', { name: 'Bench 1' })).not.toBeInTheDocument()
  await userEvent.click(screen.getByRole('button', { name: 'Workstations in Cell 100' }))
  expect(screen.getByRole('link', { name: 'Bench 1' }))
    .toHaveAttribute('href', '/operator?station=step')
})
