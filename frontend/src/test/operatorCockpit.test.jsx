import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import OperatorCockpit from '../operator/OperatorCockpit'
import { qualityUnitCaption } from '../operator/words'
import { computeRaceMetrics } from '../operator/runPerformanceRace'

const noop = () => {}

beforeEach(() => {
  vi.stubGlobal('fetch', vi.fn(async (url) => {
    if (String(url).includes('/workstations/') && String(url).includes('/chat/')) {
      return {
        ok: true,
        json: async () => ({ messages: [] }),
      }
    }
    return { ok: false, json: async () => null }
  }))
})

afterEach(() => {
  vi.unstubAllGlobals()
})

function baseJob(overrides = {}) {
  return {
    id: 'job-1',
    job_number: 'J-100',
    product_name: 'Widget',
    operation_name: 'Assemble',
    product_unit_of_measure: 'pcs',
    planned_quantity: 150,
    processed_total: 100,
    quantity_mode: 'BATCH',
    status: 'IN_PROGRESS',
    current_session_status: 'ACTIVE',
    open_pause: null,
    ...overrides,
  }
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
      quality: { available: true, numerator: 1, denominator: 1, reason: null },
      progress: { done: 100, planned: 150, remaining: 50 },
      eta_at_standard: {
        available: false, reason: 'learning', finish_at: null, remaining_productive_seconds: null,
      },
      eta_at_current_pace: {
        available: true, reason: null, finish_at: '2026-12-11T14:00:00.000Z',
        remaining_productive_seconds: 3600,
      },
    },
    bars: {
      quality: { processed: 100, good: 100, rework: 0, scrap: 0 },
      pareto: {
        downtime_by_reason: [],
        downtime_totals: { minutes: 0, stops: 0 },
        active_stop: null,
        scrap_by_reason: [],
        scrap_totals: { quantity: 0, percent_of_processed: 0 },
        rework_quantity: 0,
      },
    },
  }
}

function renderCockpit(overrides = {}) {
  const panel = performancePanel()
  const props = {
    job: baseJob(),
    mode: 'active',
    blocked: false,
    canConfigure: true,
    stationName: 'Bench 1',
    stationCode: 'ST-01',
    onChangeStation: noop,
    tab: 'work',
    onTab: noop,
    now: Date.parse('2026-12-11T12:00:00.000Z'),
    account: null,
    accountFetchedAt: Date.parse('2026-12-11T12:00:00.000Z'),
    interruptions: [],
    interruptionsFetchedAt: Date.parse('2026-12-11T12:00:00.000Z'),
    onBack: noop,
    notice: '',
    onPause: noop,
    onResume: noop,
    onQuantity: noop,
    onPlus: noop,
    onComplete: noop,
    onSuspend: noop,
    onScrap: noop,
    onRework: noop,
    onReworkAccepted: noop,
    onReworkScrap: noop,
    onFirstPassAccepted: noop,
    onSwitch: noop,
    onReason: noop,
    onRefresh: noop,
    canCorrectLossReasons: false,
    onCodeDowntime: noop,
    onCorrectDowntime: noop,
    onCorrectScrap: noop,
    history: [{
      id: 'ev-1',
      event_type: 'QUANTITY_RECORDED',
      occurred_at: '2026-12-11T11:00:00.000Z',
      operator_name: 'Sam',
      quantity: 100,
      quantity_method: 'CUMULATIVE',
      quantity_entered: 100,
    }],
    historyError: null,
    historyLoading: false,
    quality: {
      first_pass_good: 100, first_pass_scrap: 0, rework_required: 0, rework_scrap: 0,
      processed: 100, quality_definition: 'GOOD_BY_DEFAULT_V1',
    },
    qualityReady: true,
    qualityEvents: [],
    qualityEventsError: null,
    qualityEventsLoading: false,
    learning: { learning_mode: true, valid_observations: 2, min_observations: 10, open_rework: false },
    onReworkTime: noop,
    performancePanel: panel,
    performanceFailed: false,
    performanceLiveRefreshing: false,
    shiftProps: {},
    historyCount: 1,
    workstationId: 'ws-1',
    ...overrides,
  }
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <OperatorCockpit {...props} />
    </QueryClientProvider>,
  )
}

describe('qualityUnitCaption', () => {
  it('prefers quality account first-pass yield over reduced OEE fractions', () => {
    const factor = { available: true, numerator: 1, denominator: 1 }
    const bars = { good: 2, processed: 100 }
    const account = { processed: 100, first_pass_good: 100 }
    expect(qualityUnitCaption(factor, bars, 'pcs', account)).toBe('100 of 100 pcs')
  })

  it('falls back to bar counts when no quality account', () => {
    const factor = { available: true, numerator: 7, denominator: 10 }
    const bars = { good: 7, processed: 10 }
    expect(qualityUnitCaption(factor, bars, 'pcs')).toBe('7 of 10 pcs')
  })
})

describe('OperatorCockpit', () => {
  it('shows quality and location chat with real unit counts', () => {
    renderCockpit()
    expect(screen.getByTestId('run-quality')).toHaveTextContent('100 of 100 pcs')
    expect(screen.getByRole('heading', { name: 'Location Chat' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Job progress' })).toBeInTheDocument()
  })

  it('codes uncoded downtime from the pareto card', () => {
    const onCodeDowntime = vi.fn()
    const panel = performancePanel()
    panel.bars.pareto.downtime_by_reason = [{
      id: null, code: '', name: 'Uncoded', minutes: 5, count: 1, uncoded: true,
    }]
    panel.bars.pareto.uncoded_pauses = [{
      pause_event_id: 'pause-1',
      session_id: 'session-1',
      started_at: '2026-12-11T10:00:00.000Z',
      ended_at: '2026-12-11T10:05:00.000Z',
      seconds: 300,
      minutes: 5,
      uncoded: true,
      open: false,
    }]
    panel.bars.pareto.downtime_stops = panel.bars.pareto.uncoded_pauses
    renderCockpit({ performancePanel: panel, onCodeDowntime })
    fireEvent.click(screen.getByText('Code'))
    expect(onCodeDowntime).toHaveBeenCalledWith(panel.bars.pareto.uncoded_pauses)
  })

  it('shows the target learning card instead of the OEE grid while learning', () => {
    renderCockpit()
    expect(screen.getByTestId('target-learning-card')).toHaveTextContent('Target Learning in Progress')
    expect(screen.getByTestId('target-learning-card')).toHaveTextContent('2 / 10')
    expect(screen.queryByTestId('run-oee')).not.toBeInTheDocument()
    expect(screen.getByTestId('run-quality')).toBeInTheDocument()
    expect(screen.queryByTestId('target-learning-pill')).not.toBeInTheDocument()
  })

  it('explains a missing standard pace instead of leaving the Std lane blank', () => {
    renderCockpit()
    expect(screen.getByTestId('std-lane-note')).toHaveTextContent('No approved standard')
    const panel = performancePanel()
    panel.performance.eta_at_standard = {
      available: false,
      reason: 'no_planned_production_time',
      finish_at: null,
    }
    renderCockpit({ performancePanel: panel })
    expect(screen.getAllByTestId('std-lane-note').at(-1)).toHaveTextContent('No shift calendar')
  })

  it('shows the frozen-time notice and an All jobs control when a job is suspended', async () => {
    const onBack = vi.fn()
    renderCockpit({ mode: 'suspended', onBack })
    expect(screen.getByTestId('suspended-status')).toHaveTextContent(
      'This job is suspended. Recorded time stays as it was until the job is started again.',
    )
    expect(screen.getByText(/Start this job to resume it/)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'All jobs' }))
    expect(onBack).toHaveBeenCalled()
  })

  it('puts pace rates and inline ETA on the race track', () => {
    const panel = performancePanel()
    panel.performance.performance.operating_minutes = 50
    panel.performance.eta_at_standard = {
      available: true,
      reason: null,
      finish_at: '2026-12-12T07:43:00.000Z',
      remaining_productive_seconds: 1800,
    }
    renderCockpit({
      learning: { learning_mode: false, valid_observations: 12, min_observations: 10 },
      performancePanel: panel,
    })
    const track = screen.getByTestId('eta-race-track')
    expect(track.querySelector('.op-cockpit-eta-inline-eta')).toBeTruthy()
    expect(screen.getByTestId('pace-rate-act')).toHaveTextContent('pcs/hr')
    expect(screen.queryByTestId('cockpit-command-bar')).not.toHaveTextContent('Shoestring')
  })

  it('puts the hour-by-hour board in the action pad', () => {
    const panel = performancePanel()
    panel.hour_by_hour = [{
      hour_start: '2026-12-11T12:00:00.000Z',
      hour_end: '2026-12-11T13:00:00.000Z',
      label: '12:00',
      good_qty: 24,
      scrap_qty: 0,
      downtime_minutes: 0,
      target_qty: 25,
      is_current: true,
    }]
    renderCockpit({ performancePanel: panel, hideChat: true })
    const pad = screen.getByRole('complementary', { name: 'Shop floor actions' })
    const board = within(pad).getByTestId('hour-by-hour')
    expect(board).toHaveTextContent(/hour-by-hour/i)
    expect(board).toHaveTextContent('24 / 25')
    expect(within(pad).queryByRole('heading', { name: 'Location Chat' })).not.toBeInTheDocument()
  })

  it('renders each system event once in location chat', async () => {
    renderCockpit()
    const feed = await screen.findByTestId('location-chat-feed')
    const matches = feed.textContent?.match(/Quantity recorded/g) || []
    expect(matches).toHaveLength(1)
  })
})

describe('computeRaceMetrics', () => {
  it('job progress uses good parts only when scrap is present', () => {
    const panel = performancePanel()
    panel.performance.progress = { done: 125, planned: 125, remaining: 0 }
    panel.bars.quality = {
      processed: 127,
      good: 125,
      scrap: 2,
      rework: 0,
    }
    renderCockpit({
      performancePanel: panel,
      job: baseJob({
        planned_quantity: 125,
        current_planned_quantity: 125,
        processed_total: 127,
        good_total: 125,
      }),
    })
    const card = screen.getByTestId('cockpit-progress')
    expect(card).toHaveTextContent('125')
    expect(card).toHaveTextContent('100%')
    expect(card).toHaveTextContent('Remaining 0')
    expect(card).toHaveTextContent('125 good')
    expect(card).toHaveTextContent('2 scrap')
  })

  // Owner report, 16 Dec 2026: the Job progress card said 33 good while the
  // audit line beside Suspend/Complete said 28 good, and the gap equalled the
  // rework count. Both were right about different things: the card counts parts
  // accepted toward the plan (rework-accepted parts included), the audit line is
  // the quality ledger (first-pass good). The ledger line now says so.
  it('distinguishes plan progress good from the ledger first-pass good', () => {
    const panel = performancePanel()
    panel.performance.progress = { done: 33, planned: 55, remaining: 22 }
    panel.bars.quality = { processed: 36, good: 33, rework: 5, scrap: 3 }
    renderCockpit({
      performancePanel: panel,
      job: baseJob({
        planned_quantity: 55,
        current_planned_quantity: 55,
        processed_total: 36,
        good_total: 33,
      }),
      quality: {
        processed: 36,
        first_pass_good: 28,
        first_pass_scrap: 3,
        rework_required: 5,
        rework_scrap: 0,
        rework_accepted: 5,
        scrap: 3,
        quality_definition: 'GOOD_BY_DEFAULT_V1',
      },
    })
    const card = screen.getByTestId('cockpit-progress')
    expect(card).toHaveTextContent('33 pcs / 55 pcs')
    expect(card).toHaveTextContent('60%')
    expect(card).toHaveTextContent('33 good')
    expect(card).toHaveTextContent('3 scrap')
    expect(card).toHaveTextContent('5 rework')

    const audit = screen.getByText(/^Logged:/)
    expect(audit).toHaveTextContent(
      'Logged: 28 first-pass good · 3 scrap · 5 rework · 0m run',
    )
    // The ledger reconciles with processed; the card's good count does not,
    // because the reworked parts are inside it.
    expect(28 + 3 + 5).toBe(36)
    expect(audit).not.toHaveTextContent('33 good')
  })

  it('computes actual progress percentage from job output', () => {
    const race = computeRaceMetrics({
      progress: { done: 100, planned: 150, remaining: 50 },
      performance: { available: true, operating_minutes: 10 },
      eta_at_standard: { available: false, reason: 'learning' },
      eta_at_current_pace: { available: false, reason: 'no_output' },
    })
    expect(race.actualPct).toBeCloseTo(66.7, 1)
  })
})