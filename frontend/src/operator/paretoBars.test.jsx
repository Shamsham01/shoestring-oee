import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import OperatorCockpit from './OperatorCockpit'

const cockpitCss = readFileSync(
  join(dirname(fileURLToPath(import.meta.url)), 'operator-cockpit.css'),
  'utf8',
)

const noop = () => {}

beforeEach(() => {
  installCockpitCss()
  vi.stubGlobal('fetch', vi.fn(async (url) => {
    if (String(url).includes('/workstations/') && String(url).includes('/chat/')) {
      return { ok: true, json: async () => ({ messages: [] }) }
    }
    return { ok: false, json: async () => null }
  }))
})

afterEach(() => {
  vi.unstubAllGlobals()
  delete document.documentElement.dataset.theme
  document.querySelectorAll('style[data-testid="cockpit-css"]').forEach((node) => node.remove())
})

function cssBlock(selector) {
  const marker = `${selector} {`
  const start = cockpitCss.indexOf(marker)
  if (start < 0) return ''
  const end = cockpitCss.indexOf('}', start)
  return cockpitCss.slice(start, end)
}

function installCockpitCss() {
  const style = document.createElement('style')
  style.setAttribute('data-testid', 'cockpit-css')
  style.textContent = cockpitCss
  document.head.appendChild(style)
}

function percentWidth(fill) {
  expect(fill).toBeTruthy()
  const width = fill.style.width
  expect(width.endsWith('%')).toBe(true)
  const value = Number.parseFloat(width)
  expect(value).toBeGreaterThan(0)
  return value
}

function barsIn(root) {
  const wrap = root.querySelector('.op-cockpit-pareto-bar-wrap')
  const fill = root.querySelector('.op-cockpit-pareto-bar')
  expect(wrap).toBeTruthy()
  expect(fill).toBeTruthy()
  expect(wrap.contains(fill)).toBe(true)
  return { wrap, fill, width: percentWidth(fill) }
}

function performancePanel() {
  return {
    performance: {
      oee: { available: true, numerator: 1, denominator: 2, reason: null },
      availability: {
        available: true, numerator: 3, denominator: 4, reason: null,
        planned_minutes: 40, operating_minutes: 30,
      },
      performance: {
        available: true, numerator: 4, denominator: 5, reason: null,
        ideal_minutes: 20, operating_minutes: 25,
      },
      quality: { available: true, numerator: 106, denominator: 109, reason: null },
      progress: { done: 109, planned: 150, remaining: 41 },
      eta_at_standard: {
        available: false, reason: 'learning', finish_at: null, remaining_productive_seconds: null,
      },
      eta_at_current_pace: {
        available: false, reason: 'no_output', finish_at: null, remaining_productive_seconds: null,
      },
    },
    bars: {
      quality: { processed: 109, good: 106, rework: 2, scrap: 1 },
      pareto: {
        downtime_by_reason: [
          { id: null, code: '', name: 'Uncoded', minutes: 1, count: 1, uncoded: true },
          { id: 'dt-setup', code: 'SET', name: 'Setup', minutes: 100, count: 2, uncoded: false },
        ],
        downtime_totals: { minutes: 101, stops: 3 },
        active_stop: null,
        uncoded_pauses: [{
          pause_event_id: 'pause-1',
          session_id: 'session-1',
          uncoded: true,
          minutes: 1,
        }],
        downtime_stops: [
          {
            pause_event_id: 'pause-1',
            session_id: 'session-1',
            uncoded: true,
            minutes: 1,
            reason: null,
          },
          {
            pause_event_id: 'pause-2',
            session_id: 'session-1',
            uncoded: false,
            minutes: 100,
            reason: { id: 'dt-setup', code: 'SET', name: 'Setup' },
          },
        ],
        scrap_by_reason: [
          {
            id: 'scrap-chip', code: 'CHP', name: 'Chip', quantity: 1,
            percent_of_processed: 0.9, uncoded: false,
          },
          {
            id: 'scrap-crack', code: 'CRK', name: 'Crack', quantity: 100,
            percent_of_processed: 90, uncoded: false,
          },
          {
            id: null, code: '', name: 'Uncoded', quantity: 2,
            percent_of_processed: 1.8, uncoded: true,
          },
        ],
        scrap_events: [
          {
            event_id: 'scrap-1', quantity: 1, uncoded: false,
            reason: { id: 'scrap-chip', code: 'CHP', name: 'Chip' },
          },
          {
            event_id: 'scrap-2', quantity: 100, uncoded: false,
            reason: { id: 'scrap-crack', code: 'CRK', name: 'Crack' },
          },
        ],
        scrap_totals: { quantity: 103, percent_of_processed: 94.5 },
        rework_quantity: 2,
      },
    },
  }
}

function renderCockpit(theme) {
  if (theme) document.documentElement.dataset.theme = theme
  else delete document.documentElement.dataset.theme
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <OperatorCockpit
        job={{
          id: 'job-1',
          job_number: 'J-100',
          product_name: 'Widget',
          operation_name: 'Assemble',
          product_unit_of_measure: 'pcs',
          planned_quantity: 150,
          processed_total: 109,
          quantity_mode: 'BATCH',
          status: 'IN_PROGRESS',
          current_session_status: 'ACTIVE',
          open_pause: null,
        }}
        mode="active"
        blocked={false}
        canConfigure={true}
        stationName="Bench 1"
        stationCode="ST-01"
        onChangeStation={noop}
        tab="work"
        onTab={noop}
        now={Date.parse('2026-12-11T12:00:00.000Z')}
        account={null}
        accountFetchedAt={Date.parse('2026-12-11T12:00:00.000Z')}
        interruptions={[]}
        interruptionsFetchedAt={Date.parse('2026-12-11T12:00:00.000Z')}
        onBack={noop}
        notice=""
        onPause={noop}
        onResume={noop}
        onQuantity={noop}
        onPlus={noop}
        onComplete={noop}
        onSuspend={noop}
        onScrap={noop}
        onRework={noop}
        onReworkAccepted={noop}
        onReworkScrap={noop}
        onFirstPassAccepted={noop}
        onSwitch={noop}
        onReason={noop}
        onRefresh={noop}
        canCorrectLossReasons
        onCodeDowntime={noop}
        onCorrectDowntime={noop}
        onCorrectScrap={noop}
        history={[]}
        historyError={null}
        historyLoading={false}
        quality={{
          first_pass_good: 106, first_pass_scrap: 1, rework_required: 2, rework_scrap: 0,
          rework_unresolved: 2, processed: 109, quality_definition: 'GOOD_BY_DEFAULT_V1',
        }}
        qualityReady
        qualityEvents={[]}
        qualityEventsError={null}
        qualityEventsLoading={false}
        learning={{ learning_mode: false, valid_observations: 12, min_observations: 10, open_rework: false }}
        onReworkTime={noop}
        performancePanel={performancePanel()}
        performanceFailed={false}
        performanceLiveRefreshing={false}
        shiftProps={{}}
        historyCount={0}
        workstationId="ws-1"
      />
    </QueryClientProvider>,
  )
}

function clickableRows(card) {
  return [...card.querySelectorAll('button.op-cockpit-pareto-row-clickable')]
}

describe('Pareto bar charts on clickable rows', () => {
  it('gives clickable rows the same three-column grid as plain rows', () => {
    const plain = cssBlock('.op-cockpit-pareto-row')
    const clickable = cssBlock('.op-cockpit-pareto-row-clickable')
    const columns = 'grid-template-columns: minmax(72px, 1fr) minmax(0, 2fr) auto;'
    expect(plain).toContain('display: grid;')
    expect(plain).toContain(columns)
    expect(clickable).toContain('display: grid;')
    expect(clickable).toContain(columns)
    expect(clickable).toContain('align-items: center;')
    expect(clickable).toContain('gap: 8px;')
    expect(clickable).toContain('width: 100%;')
    expect(clickable).toContain('grid-column: 1 / -1;')

    const track = cssBlock('.op-cockpit-pareto-bar-wrap')
    const fill = cssBlock('.op-cockpit-pareto-bar')
    expect(track).toContain('display: block;')
    expect(track).toContain('width: 100%;')
    expect(track).toContain('height: 12px;')
    expect(fill).toContain('display: block;')
    expect(fill).toContain('height: 100%;')
    expect(fill).toContain('min-width: 4px;')

    const darkAt = cockpitCss.indexOf(":root[data-theme='dark']")
    const paretoAt = cockpitCss.indexOf('.op-cockpit-pareto-row-clickable {')
    expect(darkAt).toBeGreaterThan(-1)
    expect(paretoAt).toBeGreaterThan(darkAt)
    expect(cockpitCss.slice(darkAt, paretoAt)).toContain('--op-subtle:')
    expect(cockpitCss.slice(darkAt, paretoAt)).toContain('--op-warn:')
    expect(cockpitCss.slice(darkAt, paretoAt)).toContain('--op-scrap:')
  })

  it.each(['light', 'dark'])('renders non-zero bars inside clickable downtime and scrap rows (%s)', (theme) => {
    renderCockpit(theme === 'dark' ? 'dark' : undefined)
    const downtime = screen.getByTestId('downtime-pareto')
    const scrap = screen.getByTestId('scrap-pareto')

    const downtimeButtons = clickableRows(downtime)
    expect(downtimeButtons.length).toBe(2)
    const oneMinute = downtimeButtons.find((row) => row.textContent.includes('1m'))
    const setup = downtimeButtons.find((row) => row.textContent.includes('Setup'))
    expect(oneMinute).toHaveTextContent('Code')
    expect(setup).toHaveTextContent('Edit')
    expect(barsIn(oneMinute).width).toBe(4)
    expect(barsIn(setup).width).toBe(100)
    expect(getComputedStyle(oneMinute).display).toBe('grid')
    expect(getComputedStyle(oneMinute.querySelector('.op-cockpit-pareto-bar-wrap')).height).toBe('12px')
    expect(getComputedStyle(oneMinute.querySelector('.op-cockpit-pareto-bar')).minWidth).toBe('4px')

    const scrapButtons = clickableRows(scrap)
    expect(scrapButtons.length).toBe(2)
    const chip = scrapButtons.find((row) => row.textContent.includes('Chip'))
    const crack = scrapButtons.find((row) => row.textContent.includes('Crack'))
    expect(chip).toHaveTextContent('0.9%')
    expect(chip).toHaveTextContent('Edit')
    expect(crack).toHaveTextContent('Edit')
    expect(barsIn(chip).width).toBe(4)
    expect(barsIn(crack).width).toBe(100)
    expect(getComputedStyle(chip).display).toBe('grid')
    expect(getComputedStyle(chip.querySelector('.op-cockpit-pareto-bar-wrap')).display).toBe('block')
    expect(getComputedStyle(chip.querySelector('.op-cockpit-pareto-bar')).display).toBe('block')

    const uncodedScrap = [...scrap.querySelectorAll('li.op-cockpit-pareto-row')]
      .find((row) => row.textContent.includes('Uncoded') && !row.querySelector('button'))
    expect(uncodedScrap).toBeTruthy()
    expect(barsIn(uncodedScrap).width).toBeGreaterThan(0)
  })
})
